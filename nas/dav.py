"""Eigener Dateiserver (WebDAV) mit den Benutzern dieses Programms."""

import logging
import re
import threading
import time
from urllib.parse import unquote, urlsplit

from cheroot import wsgi
from wsgidav.dav_provider import DAVCollection, DAVProvider
from wsgidav.dc.base_dc import BaseDomainController
from wsgidav.error_printer import ErrorPrinter
from wsgidav.fs_dav_provider import FilesystemProvider
from wsgidav.http_authenticator import HTTPAuthenticator
from wsgidav.lock_man.lock_storage import LockStorageDict
from wsgidav.mw.base_mw import BaseMiddleware
from wsgidav.request_resolver import RequestResolver
from wsgidav.wsgidav_app import WsgiDAVApp

from .kern import REALM

NUR_LESEN = {"OPTIONS", "GET", "HEAD", "PROPFIND"}
BENUTZER = re.compile(r'username="([^"]*)"')
MAX_FEHLVERSUCHE, SPERRZEIT = 10, 60


def abweisen(start_response, status):
    start_response(status, [("Content-Length", "0"), ("Connection", "close")])
    return [b""]


class Ordner(FilesystemProvider):
    """Ein freigegebener Ordner."""

    def ref_url_to_path(self, ref_url):
        # WsgiDAV scheitert hier sonst an Leerzeichen und Umlauten im Freigabenamen.
        return "/" + unquote(ref_url)[len(self.share_path):].lstrip("/")


class Wurzel(DAVCollection):
    """Oberste Ebene: zeigt jedem Benutzer nur seine Freigaben."""

    def __init__(self, environ, nas):
        super().__init__("/", environ)
        self.nas = nas

    def _sichtbar(self):
        user = self.environ.get("wsgidav.auth.user_name", "")
        return [n for n in list(self.nas.aktiv) if self.nas.recht(user, n)]

    def get_member_names(self):
        return self._sichtbar()

    def get_member(self, name):
        if name not in self._sichtbar():
            return None
        return Eintrag(f"/{name}", self.environ)


class Eintrag(DAVCollection):
    def get_member_names(self):
        return []

    def get_member(self, name):
        return None


class WurzelProvider(DAVProvider):
    def __init__(self, nas):
        super().__init__()
        self.nas = nas

    def is_readonly(self):
        return True

    def get_resource_inst(self, path, environ):
        return Wurzel(environ, self.nas) if path.strip("/") == "" else None


class Schloesser(LockStorageDict):
    """Dateisperren ueberleben den Neuaufbau nach Aenderungen an Freigaben."""

    def open(self):
        if self._dict is None:
            super().open()

    def close(self):
        pass  # sonst schliesst die abgeloeste Instanz den gemeinsamen Speicher


class App(WsgiDAVApp):
    """WsgiDAV findet Freigaben mit Grossbuchstaben sonst nicht.

    Zurueckgegeben wird die Schreibweise aus der Anfrage, damit die
    Digest-Pruefung (Vergleich mit der angefragten Adresse) passt.
    """

    def resolve_provider(self, path):
        erster = path.strip("/").split("/")[0].lower()
        for name, provider in self.provider_map.items():
            if erster and name.strip("/").lower() == erster:
                return path[:len(name)], provider
        return "/", self.provider_map.get("/")


def bausteine(nas):
    class Konten(BaseDomainController):
        def get_domain_realm(self, path_info, environ):
            return REALM

        def require_authentication(self, realm, environ):
            return True

        def basic_auth_user(self, realm, user_name, password, environ):
            return False  # Kennwoerter nie im Klartext annehmen

        def supports_http_digest_auth(self):
            return True

        def digest_auth_user(self, realm, user_name, environ):
            return nas.digest(user_name) or False

    class Rechte(BaseMiddleware):
        def __call__(self, environ, start_response):
            user = environ.get("wsgidav.auth.user_name", "")
            methode = environ["REQUEST_METHOD"]
            freigabe = environ.get("SCRIPT_NAME", "").strip("/")
            rest = environ.get("PATH_INFO", "").strip("/")
            nas.sitzungen[(user, environ.get("REMOTE_ADDR", ""))] = time.time()

            if not freigabe:  # oberste Ebene (oder unbekannter Name)
                if methode not in NUR_LESEN:
                    return abweisen(start_response, "403 Forbidden")
                return self.next_app(environ, start_response)

            echt = next((n for n in list(nas.aktiv) if n.lower() == freigabe.lower()), None)
            recht = nas.recht(user, echt) if echt else None
            if recht is None or (recht != "schreiben" and methode not in NUR_LESEN):
                return abweisen(start_response, "403 Forbidden")
            _, wurzel, kennung = nas.aktiv.get(echt, (None, None, None))
            if wurzel is None or nas.system.kennung(wurzel) != kennung:
                return abweisen(start_response, "503 Service Unavailable")

            # Der freigegebene Ordner selbst darf nie geloescht oder ersetzt werden.
            if not rest and methode in ("DELETE", "MOVE"):
                return abweisen(start_response, "403 Forbidden")
            if methode in ("COPY", "MOVE"):
                ziel = unquote(urlsplit(environ.get("HTTP_DESTINATION", "")).path)
                teile = [t for t in ziel.encode("latin-1", "ignore").decode("latin-1").split("/") if t]
                if len(teile) < 2 or teile[0].lower() != freigabe.lower() or ".." in teile or "." in teile:
                    return abweisen(start_response, "403 Forbidden")
            return self.next_app(environ, start_response)

    return Konten, Rechte


class Bremse:
    """Sperrt Adresse+Name kurz nach vielen falschen Kennwoertern."""

    def __init__(self, app):
        self.app, self.stand, self.sperre = app, {}, threading.Lock()

    def __call__(self, environ, start_response):
        kopf = environ.get("HTTP_AUTHORIZATION", "")
        treffer = BENUTZER.search(kopf)
        schluessel = (environ.get("REMOTE_ADDR", ""), treffer.group(1) if treffer else "")
        with self.sperre:
            anzahl, bis = self.stand.get(schluessel, (0, 0))
        if bis > time.time():
            return abweisen(start_response, "429 Too Many Requests")

        def melden(status, kopfzeilen, exc_info=None):
            if kopf:
                with self.sperre:
                    if status.startswith("401"):
                        n = self.stand.get(schluessel, (0, 0))[0] + 1
                        self.stand[schluessel] = ((0, time.time() + SPERRZEIT)
                                                  if n >= MAX_FEHLVERSUCHE else (n, 0))
                    else:
                        self.stand.pop(schluessel, None)
            return start_response(status, kopfzeilen, exc_info)

        return self.app(environ, melden)


class Dateiserver:
    def __init__(self, nas, host, port):
        logging.getLogger("wsgidav").setLevel(logging.CRITICAL)
        self.nas = nas
        self.schloesser = Schloesser()
        self.teile = bausteine(nas)
        self.app = None
        nas.geaendert = self.neu_aufbauen
        self.neu_aufbauen()
        self.bremse = Bremse(lambda e, s: self.app(e, s))
        self.server = wsgi.Server((host, port), self.bremse, numthreads=16, server_name="NAS-Dashboard")

    def neu_aufbauen(self):
        konten, rechte = self.teile
        freigaben = {"/": WurzelProvider(self.nas)}
        for name, (pfad, _, _) in list(self.nas.aktiv.items()):
            freigaben[f"/{name}"] = Ordner(pfad, fs_opts={"follow_symlinks": False})
        self.app = App({
            "provider_mapping": freigaben,
            "http_authenticator": {"domain_controller": konten, "accept_basic": False,
                                   "accept_digest": True, "default_to_digest": True},
            "middleware_stack": [ErrorPrinter, HTTPAuthenticator, rechte, RequestResolver],
            "lock_storage": self.schloesser,
            "property_manager": True,
            "logging": {"enable": False},
            "verbose": 1,
        })

    def starten(self):
        self.server.prepare()  # meldet belegten Port sofort
        self.port = self.server.bind_addr[1]
        threading.Thread(target=self.server.serve, daemon=True).start()

    def stoppen(self):
        self.server.stop()
