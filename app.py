"""NAS-Dashboard-MK1 - Programmstart."""

import argparse
import contextlib
import os
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path

from nas import APP_NAME, APP_VERSION
from nas.dav import Dateiserver
from nas.fehler import NasFehler
from nas.kern import Nas
from nas.system import Nachbildung, Windows
from nas.web import Server, lan_ip

PORT = 8120
DAV_PORT = 8121
TAKT = 5  # Sekunden zwischen zwei Abgleichen (An-/Abstecken von Laufwerken)


def ressource(name):
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / name


def programmordner():
    basis = sys.executable if getattr(sys, "frozen", False) else __file__
    return Path(basis).resolve().parent


def demo_fuellen(nas):
    for name in ("anna", "ben", "medien"):
        nas.benutzer_neu(name, "demo-kennwort")
    nas.benutzer_aktiv("ben", False)
    nas.freigabe_speichern("Familie", "5E6F7081", "Familie",
                           {"anna": "schreiben", "ben": "schreiben", "medien": "lesen"}, neu=True)
    nas.freigabe_speichern("Filme", "5E6F7081", "Medien/Filme",
                           {"anna": "schreiben", "medien": "lesen"}, neu=True)
    nas.freigabe_speichern("Archiv", "92A3B4C5", "Archiv", {"anna": "lesen"}, neu=True)
    nas.sitzungen[("anna", "192.168.200.23")] = time.time()
    nas.admin_setzen("demo-kennwort")


def selbsttest():
    """Prueft die fertige exe mit echtem Dateizugriff ueber HTTP."""
    import urllib.error
    import urllib.request
    from nas.kern import REALM
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as ordner:
        nas = Nas(Nachbildung(ordner), ordner, os.path.join(ordner, "programm"))
        demo_fuellen(nas)
        web = Server(("127.0.0.1", 0), nas, ressource("web"))
        threading.Thread(target=web.serve_forever, daemon=True).start()
        dav = Dateiserver(nas, "127.0.0.1", 0)
        dav.starten()
        basis = f"http://127.0.0.1:{dav.port}"

        def ruf(user, methode, pfad, daten=None, kopf=None, kennwort="demo-kennwort"):
            konten = urllib.request.HTTPPasswordMgrWithDefaultRealm()
            konten.add_password(None, basis, user, kennwort)
            oeffner = urllib.request.build_opener(urllib.request.HTTPDigestAuthHandler(konten))
            anfrage = urllib.request.Request(basis + pfad, daten, kopf or {}, method=methode)
            try:
                with oeffner.open(anfrage, timeout=20) as r:
                    return r.status, r.read()
            except urllib.error.HTTPError as e:
                return e.code, b""
            except ValueError:  # urllib bricht nach mehrfach 401 so ab
                return 401, b""

        try:
            for pfad in ("/", "/style.css", "/app.js", "/api/sitzung"):
                with urllib.request.urlopen(f"http://127.0.0.1:{web.server_address[1]}{pfad}", timeout=10) as r:
                    assert r.status == 200, pfad
            assert REALM
            assert ruf("anna", "PUT", "/Familie/probe.txt", b"hallo")[0] == 201
            assert ruf("medien", "GET", "/Familie/probe.txt") == (200, b"hallo")
            assert ruf("medien", "PUT", "/Familie/nein.txt", b"x")[0] == 403
            assert ruf("medien", "DELETE", "/Familie/probe.txt")[0] == 403
            assert ruf("medien", "GET", "/Archiv/")[0] == 403
            assert ruf("ben", "GET", "/Familie/probe.txt")[0] == 401, "gesperrter Benutzer"
            assert ruf("anna", "GET", "/Familie/probe.txt", kennwort="falsch-falsch")[0] == 401
            assert ruf("anna", "DELETE", "/Familie/")[0] == 403, "Freigabeordner geschuetzt"
            assert ruf("anna", "MKCOL", "/Familie/neu")[0] == 201
            ziel = {"Destination": basis + "/Familie/neu/probe.txt"}
            assert ruf("anna", "MOVE", "/Familie/probe.txt", kopf=ziel)[0] == 201
            fremd = {"Destination": basis + "/Filme/probe.txt"}
            assert ruf("anna", "COPY", "/Familie/neu/probe.txt", kopf=fremd)[0] == 403
            nas.freigabe_speichern("Neu Ö", "5E6F7081", "Neu", {"anna": "schreiben"}, neu=True)
            assert ruf("anna", "PUT", "/Neu%20%C3%96/a.txt", b"x")[0] == 201, "neue Freigabe im Betrieb"
            sperre = (b'<?xml version="1.0"?><D:lockinfo xmlns:D="DAV:"><D:lockscope><D:exclusive/></D:lockscope>'
                      b'<D:locktype><D:write/></D:locktype></D:lockinfo>')
            assert ruf("anna", "LOCK", "/Neu%20%C3%96/b.txt", sperre,
                       {"Content-Type": "text/xml"})[0] in (200, 201), "Dateisperre"
            nas.freigabe_weg("Neu Ö")
            assert ruf("anna", "GET", "/Neu%20%C3%96/a.txt")[0] in (403, 404)
            assert ruf("anna", "LOCK", "/Familie/gesperrt.txt", sperre,
                       {"Content-Type": "text/xml"})[0] in (200, 201), "Dateisperre nach Umbau"
            status, liste = ruf("medien", "PROPFIND", "/", kopf={"Depth": "1"})
            assert status == 207 and b"Familie" in liste and b"Archiv" not in liste
        finally:
            dav.stoppen()
            web.shutdown()
            web.server_close()
    print(f"Selbsttest bestanden: {APP_NAME} v{APP_VERSION}")
    return 0


def main():
    p = argparse.ArgumentParser(description=f"{APP_NAME} v{APP_VERSION}")
    p.add_argument("--port", type=int, default=PORT, help=f"Webport (Standard {PORT})")
    p.add_argument("--dateiport", type=int, default=DAV_PORT, help=f"Port fuer die Dateien (Standard {DAV_PORT})")
    p.add_argument("--host", default="0.0.0.0", help="127.0.0.1 = nur auf diesem PC erreichbar")
    p.add_argument("--daten", help="Ordner fuer die Konfiguration (Standard: daten neben dem Programm)")
    p.add_argument("--demo", action="store_true", help="Beispieldaten, aendert nichts am PC")
    p.add_argument("--kein-browser", action="store_true")
    p.add_argument("--selbsttest", action="store_true")
    args = p.parse_args()
    for strom in (sys.stdout, sys.stderr):
        if hasattr(strom, "reconfigure"):
            strom.reconfigure(errors="replace")
    if args.selbsttest:
        return selbsttest()

    temp = None
    try:
        if args.demo:
            temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
            nas = Nas(Nachbildung(temp.name), temp.name, os.path.join(temp.name, "programm"))
            demo_fuellen(nas)
        else:
            if os.name != "nt":
                raise NasFehler("Echtbetrieb nur unter Windows. Zum Ansehen: --demo")
            ordner = Path(args.daten) if args.daten else programmordner() / "daten"
            ordner.mkdir(parents=True, exist_ok=True)
            nas = Nas(Windows(), ordner, programmordner())
        try:
            server = Server((args.host, args.port), nas, ressource("web"), args.dateiport)
            dav = Dateiserver(nas, args.host, args.dateiport)
            dav.starten()
        except OSError:
            raise NasFehler(f"Port {args.port} oder {args.dateiport} ist belegt. Läuft das Programm schon? "
                            "Andere Ports: --port und --dateiport") from None
    except (NasFehler, OSError) as exc:
        print(f"\n[FEHLER] {exc}\n")
        if getattr(sys, "frozen", False):
            with contextlib.suppress(EOFError, KeyboardInterrupt):
                input("Eingabetaste zum Schließen …")
        return 1

    ende = threading.Event()

    def waechter():
        while True:
            try:
                nas.abgleich()
            except (NasFehler, OSError) as exc:
                print(f"[Abgleich] {exc}")
            if ende.wait(TAKT):
                return

    threading.Thread(target=waechter, daemon=True).start()
    adresse = f"http://127.0.0.1:{args.port}"
    print(f"\n  {APP_NAME} v{APP_VERSION}{'  (DEMO)' if args.demo else ''}\n  Auf diesem PC:  {adresse}")
    if args.host == "0.0.0.0":
        print(f"  Im Netzwerk:    http://{lan_ip()}:{args.port}")
        print(f"  Dateien:        http://{lan_ip()}:{args.dateiport}")
    if args.demo:
        print("  Demo-Kennwort:  demo-kennwort")
    print("  Beenden mit Strg+C (danach ist das NAS nicht erreichbar)\n")
    if not args.kein_browser:
        threading.Timer(0.8, webbrowser.open, (adresse,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        ende.set()
        dav.stoppen()
        server.server_close()
        if temp:
            temp.cleanup()
    return 0


if __name__ == "__main__":
    sys.exit(main())
