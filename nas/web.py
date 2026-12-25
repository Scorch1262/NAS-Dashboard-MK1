"""Verwaltungsoberflaeche und JSON-Schnittstelle (nur Standardbibliothek)."""

import json
import os
import secrets
import socket
import threading
import time
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import APP_NAME, APP_VERSION
from .fehler import NasFehler
from .kern import kennwort_passt

TYPEN = {"/": ("index.html", "text/html; charset=utf-8"),
         "/style.css": ("style.css", "text/css; charset=utf-8"),
         "/app.js": ("app.js", "application/javascript; charset=utf-8"),
         "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
         "/logo.svg": ("logo.svg", "image/svg+xml"),
         "/icon-192.png": ("icon-192.png", "image/png"),
         "/icon-512.png": ("icon-512.png", "image/png"),
         "/apple-touch-icon.png": ("apple-touch-icon.png", "image/png"),
         "/apple-touch-icon-precomposed.png": ("apple-touch-icon.png", "image/png")}
KOPF = "X-NAS-Dashboard"  # eigener Kopf gegen Anfragen fremder Webseiten
SITZUNGSDAUER = 8 * 3600
MAX_FEHLVERSUCHE, SPERRZEIT = 5, 60


def lan_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))  # sendet nichts
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # Unter Windows wuerde SO_REUSEADDR einen belegten Port still mitbenutzen.
    allow_reuse_address = os.name != "nt"

    def __init__(self, adresse, nas, web_ordner):
        self.nas, self.web = nas, Path(web_ordner)
        self.sitzungen, self.fehlversuche = {}, {}
        self.erstkennwort = None  # Datei mit dem Erstkennwort
        self.sperre = threading.Lock()
        super().__init__(adresse, Handler)


class Handler(BaseHTTPRequestHandler):
    server_version = "NAS-Dashboard"
    sys_version = ""
    timeout = 30

    def log_message(self, *args):
        pass

    def antwort(self, code, inhalt, typ="application/json", cookie=None):
        if not isinstance(inhalt, bytes):
            inhalt = json.dumps(inhalt).encode()
        self.send_response(code)
        self.send_header("Content-Type", typ)
        self.send_header("Content-Length", str(len(inhalt)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:")
        if cookie is not None:
            alter = SITZUNGSDAUER if cookie else 0
            self.send_header("Set-Cookie", f"nas={cookie}; HttpOnly; SameSite=Strict; Path=/; Max-Age={alter}")
        self.end_headers()
        self.wfile.write(inhalt)

    def token(self):
        try:
            c = SimpleCookie(self.headers.get("Cookie", ""))
        except CookieError:
            return ""
        return c["nas"].value if "nas" in c else ""

    def angemeldet(self):
        return self.server.sitzungen.get(self.token(), 0) > time.time()

    def lokal(self):
        host = self.headers.get("Host", "").rsplit(":", 1)[0]
        return self.client_address[0] in ("127.0.0.1", "::1") and host in ("127.0.0.1", "localhost")

    def neue_sitzung(self):
        token = secrets.token_urlsafe(32)
        self.server.sitzungen[token] = time.time() + SITZUNGSDAUER
        return token

    def do_GET(self):
        pfad = self.path.split("?")[0]
        if pfad in TYPEN:
            datei, typ = TYPEN[pfad]
            return self.antwort(200, (self.server.web / datei).read_bytes(), typ)
        nas = self.server.nas
        if pfad == "/api/sitzung":
            return self.antwort(200, {
                "app": APP_NAME, "version": APP_VERSION, "demo": nas.system.demo, "windows": nas.windows,
                "eingerichtet": bool(nas.konfig["admin"]), "angemeldet": self.angemeldet(),
                "lokal": self.lokal()})
        if pfad == "/api/daten":
            if not self.angemeldet():
                return self.antwort(401, {"fehler": "Bitte anmelden."})
            try:
                daten = nas.uebersicht()
                demo = nas.system.demo
                daten.update(rechner="NAS-PC" if demo else socket.gethostname(),
                             ip="192.168.200.10" if demo else lan_ip(),
                             system="windows" if nas.windows else "linux",
                             autostart=nas.windows and nas.system.autostart())
                return self.antwort(200, daten)
            except (NasFehler, OSError) as exc:
                return self.antwort(500, {"fehler": str(exc)})
        if pfad == "/api/ordner":
            if not self.angemeldet():
                return self.antwort(401, {"fehler": "Bitte anmelden."})
            q = parse_qs(urlsplit(self.path).query)
            try:
                return self.antwort(200, nas.unterordner(q.get("laufwerk", [""])[0], q.get("pfad", [""])[0]))
            except (NasFehler, OSError) as exc:
                return self.antwort(400, {"fehler": str(exc)})
        self.antwort(404, {"fehler": "Nicht gefunden."})

    def do_POST(self):
        if self.headers.get(KOPF) != "1":
            return self.antwort(403, {"fehler": "Anfrage abgelehnt."})
        try:
            laenge = int(self.headers.get("Content-Length", 0))
            if not 0 <= laenge <= 65536:
                raise ValueError
            d = json.loads(self.rfile.read(laenge) or b"{}")
            if not isinstance(d, dict):
                raise ValueError
        except ValueError:
            return self.antwort(400, {"fehler": "Ungültige Anfrage."})
        try:
            self.verarbeiten(self.path, d)
        except (NasFehler, OSError) as exc:
            self.antwort(400, {"fehler": str(exc)})
        except KeyError as exc:
            self.antwort(400, {"fehler": f"Angabe fehlt: {exc}"})

    def verarbeiten(self, pfad, d):
        server, nas = self.server, self.server.nas
        if pfad == "/api/einrichten":
            with server.sperre:
                if nas.konfig["admin"] or not self.lokal():
                    return self.antwort(403, {"fehler": "Einrichtung nur einmalig direkt am NAS-Rechner."})
                nas.admin_setzen(d["kennwort"])
                return self.antwort(200, {"ok": True}, cookie=self.neue_sitzung())
        if pfad == "/api/anmelden":
            ip = self.client_address[0]
            with server.sperre:
                anzahl, bis = server.fehlversuche.get(ip, (0, 0))
                if bis > time.time():
                    return self.antwort(429, {"fehler": "Zu viele Fehlversuche. Bitte eine Minute warten."})
                # Schon vor der Pruefung zaehlen, damit parallele Versuche nichts umgehen.
                anzahl += 1
                server.fehlversuche[ip] = (0, time.time() + SPERRZEIT) if anzahl >= MAX_FEHLVERSUCHE \
                    else (anzahl, 0)
            if not kennwort_passt(str(d.get("kennwort", "")), nas.konfig["admin"]):
                return self.antwort(403, {"fehler": "Kennwort falsch."})
            server.fehlversuche.pop(ip, None)
            return self.antwort(200, {"ok": True}, cookie=self.neue_sitzung())
        if not self.angemeldet():
            return self.antwort(401, {"fehler": "Bitte anmelden."})
        if pfad == "/api/abmelden":
            server.sitzungen.pop(self.token(), None)
            return self.antwort(200, {"ok": True}, cookie="")
        if pfad == "/api/admin":
            if not kennwort_passt(str(d.get("alt", "")), nas.konfig["admin"]):
                raise NasFehler("Das bisherige Kennwort ist falsch.")
            nas.admin_setzen(d["neu"])
            if server.erstkennwort:  # Zettel mit dem alten Kennwort entfernen
                Path(server.erstkennwort).unlink(missing_ok=True)
            server.sitzungen.clear()
            return self.antwort(200, {"ok": True}, cookie=self.neue_sitzung())
        aktionen = {
            "/api/benutzer/neu": lambda: nas.benutzer_neu(d["name"], d["kennwort"]),
            "/api/benutzer/kennwort": lambda: nas.benutzer_kennwort(d["name"], d["kennwort"]),
            "/api/benutzer/aktiv": lambda: nas.benutzer_aktiv(d["name"], d["aktiv"]),
            "/api/benutzer/weg": lambda: nas.benutzer_weg(d["name"]),
            "/api/freigabe/neu": lambda: nas.freigabe_speichern(
                d["name"], d["laufwerk"], d["ordner"], d["rechte"], neu=True),
            "/api/freigabe/rechte": lambda: nas.freigabe_speichern(
                d["name"], d["laufwerk"], d["ordner"], d["rechte"]),
            "/api/freigabe/weg": lambda: nas.freigabe_weg(d["name"]),
            "/api/laufwerk/einbinden": lambda: nas.einbinden(d["id"]),
        }
        if nas.windows:
            aktionen |= {
                "/api/netzwerk": lambda: nas.system.netzwerk(server.server_address[1]),
                "/api/autostart": lambda: nas.system.autostart(bool(d["an"])),
        }
        if pfad not in aktionen:
            return self.antwort(404, {"fehler": "Nicht gefunden."})
        aktionen[pfad]()
        self.antwort(200, {"ok": True})
