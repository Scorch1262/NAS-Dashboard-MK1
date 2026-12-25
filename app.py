"""NAS-Dashboard-MK1 - Programmstart."""

import argparse
import contextlib
import os
import socket
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path

from nas import APP_NAME, APP_VERSION
from nas.fehler import NasFehler
from nas.kern import Nas
from nas.mdns import Bonjour
from nas.system import Nachbildung, Windows
from nas.web import TYPEN, Server, lan_ip

PORT = 8120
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
    nas.system.sitzungen = [{"benutzer": "anna", "rechner": "192.168.200.23", "dateien": 3}]
    nas.admin_setzen("demo-kennwort")


def selbsttest():
    """Prueft die fertige exe: Weboberflaeche, Symbole, Schnittstelle und Bonjour."""
    import json
    import urllib.request
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as ordner:
        nas = Nas(Nachbildung(ordner), ordner, os.path.join(ordner, "programm"))
        demo_fuellen(nas)
        server = Server(("127.0.0.1", 0), nas, ressource("web"))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        basis = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            for pfad in (*TYPEN, "/api/sitzung"):
                with urllib.request.urlopen(basis + pfad, timeout=10) as r:
                    assert r.status == 200, pfad
            anfrage = urllib.request.Request(
                basis + "/api/anmelden", json.dumps({"kennwort": "demo-kennwort"}).encode(),
                {"X-NAS-Dashboard": "1"})
            with urllib.request.urlopen(anfrage, timeout=10) as r:
                cookie = r.headers["Set-Cookie"].split(";")[0]
            with urllib.request.urlopen(urllib.request.Request(
                    basis + "/api/daten", headers={"Cookie": cookie}), timeout=10) as r:
                assert len(json.load(r)["freigaben"]) == 3
        finally:
            server.shutdown()
            server.server_close()
    Bonjour("NAS-Selbsttest", "127.0.0.1", ["127.0.0.1"]).ende()
    print(f"Selbsttest bestanden: {APP_NAME} v{APP_VERSION}")
    return 0


def windows_test():
    """Echter SMB-Test auf dem Build-Server: Konten, Freigabe, Rechte, Aufraeumen."""
    import secrets
    import shutil
    import subprocess
    if not os.environ.get("CI"):
        print("Nur fuer den Build-Server gedacht.")
        return 1
    system = Windows()
    system.vorbereiten()
    kennwort = "Nt!7" + secrets.token_urlsafe(12)
    schreiber, leser, freigabe = "nastest_s", "nastest_l", "Nas Test"
    unc = rf"\\127.0.0.1\{freigabe}"

    def net(*a):
        return subprocess.run(["net", *a], capture_output=True).returncode

    def anmelden(name):
        return net("use", unc, kennwort, f"/user:{os.environ['COMPUTERNAME']}\\{name}")

    with tempfile.TemporaryDirectory() as daten:
        platte = next(p for p in system.laufwerke() if p["system"])
        nas = Nas(system, daten, programmordner())
        ordner = f"NAS-Test/{secrets.token_hex(4)}"
        try:
            nas.benutzer_neu(schreiber, kennwort)
            nas.benutzer_neu(leser, kennwort)
            nas.freigabe_speichern(freigabe, platte["id"], ordner,
                                   {schreiber: "schreiben", leser: "lesen"}, neu=True)
            stand = nas.uebersicht()
            assert stand["freigaben"][0]["aktiv"], stand["freigaben"]
            ist = next(f for f in system.status()["freigaben"] if f["name"] == freigabe)
            assert ist["rechte"] == {schreiber: "schreiben", leser: "lesen"}, ist
            nas.abgleich()
            assert not nas.meldungen, nas.meldungen
            print("Konten und Freigabe angelegt")

            assert anmelden(schreiber) == 0, "Anmeldung Schreiber"
            Path(unc, "probe.txt").write_text("ok", encoding="ascii")
            net("use", unc, "/delete", "/y")
            print("Schreiben ueber SMB: ok")

            assert anmelden(leser) == 0, "Anmeldung Leser"
            assert Path(unc, "probe.txt").read_text(encoding="ascii") == "ok"
            try:
                Path(unc, "verboten.txt").write_text("x", encoding="ascii")
            except OSError:
                print("Nur-Lesen wird durchgesetzt: ok")
            else:
                raise AssertionError("Leser durfte schreiben")
            net("use", unc, "/delete", "/y")

            nas.benutzer_aktiv(leser, False)
            assert anmelden(leser) != 0, "gesperrter Benutzer konnte sich anmelden"
            print("Gesperrter Benutzer wird abgewiesen: ok")
        finally:
            net("use", unc, "/delete", "/y")
            for schritt in (lambda: nas.freigabe_weg(freigabe), lambda: nas.benutzer_weg(schreiber),
                            lambda: nas.benutzer_weg(leser)):
                with contextlib.suppress(NasFehler):
                    schritt()
            shutil.rmtree(os.path.join(platte["wurzel"], "NAS-Test"), ignore_errors=True)
    assert not {schreiber, leser} & {b["name"] for b in system.status()["benutzer"]}
    print("Windows-Test bestanden.")
    return 0


def main():
    p = argparse.ArgumentParser(description=f"{APP_NAME} v{APP_VERSION}")
    p.add_argument("--port", type=int, default=PORT, help=f"Webport (Standard {PORT})")
    p.add_argument("--host", default="0.0.0.0", help="127.0.0.1 = nur auf diesem PC erreichbar")
    p.add_argument("--daten", help="Ordner fuer die Konfiguration (Standard: daten neben dem Programm)")
    p.add_argument("--demo", action="store_true", help="Beispieldaten, aendert nichts am PC")
    p.add_argument("--kein-browser", action="store_true")
    p.add_argument("--selbsttest", action="store_true")
    p.add_argument("--windows-test", action="store_true", help=argparse.SUPPRESS)
    args = p.parse_args()
    for strom in (sys.stdout, sys.stderr):
        if hasattr(strom, "reconfigure"):
            strom.reconfigure(errors="replace")
    if args.selbsttest:
        return selbsttest()
    if args.windows_test:
        return windows_test()

    temp = None
    try:
        if args.demo:
            temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
            nas = Nas(Nachbildung(temp.name), temp.name, os.path.join(temp.name, "programm"))
            demo_fuellen(nas)
        else:
            if os.name != "nt":
                raise NasFehler("Echtbetrieb nur unter Windows. Zum Ansehen: --demo")
            import ctypes
            if not ctypes.windll.shell32.IsUserAnAdmin():
                raise NasFehler("Bitte als Administrator starten.")
            ordner = Path(args.daten) if args.daten else programmordner() / "daten"
            ordner.mkdir(parents=True, exist_ok=True)
            system = Windows()
            system.schuetzen(ordner)
            system.vorbereiten()
            system.alten_autostart_entfernen()
            nas = Nas(system, ordner, programmordner())
        try:
            server = Server((args.host, args.port), nas, ressource("web"))
        except OSError:
            raise NasFehler(f"Port {args.port} ist belegt. Läuft das Programm schon? "
                            f"Anderer Port: --port {args.port + 1}") from None
    except (NasFehler, OSError) as exc:
        print(f"\n[FEHLER] {exc}\n")
        if getattr(sys, "frozen", False):
            with contextlib.suppress(EOFError, KeyboardInterrupt):
                input("Eingabetaste zum Schließen …")
        return 1

    ende = threading.Event()

    def waechter():
        laufwerke, zuletzt, bonjour = None, 0, None
        while True:
            try:
                jetzt = [(p["wurzel"], p["id"]) for p in nas.system.laufwerke()]
                # Sofort bei an-/abgesteckten Laufwerken, sonst einmal pro Minute
                if jetzt != laufwerke or time.monotonic() - zuletzt > 60:
                    laufwerke, zuletzt = jetzt, time.monotonic()
                    nas.abgleich()
            except (NasFehler, OSError) as exc:
                print(f"[Abgleich] {exc}")
            if not args.demo:
                try:
                    ip = lan_ip()
                    if ip != "127.0.0.1" and (bonjour is None or bonjour.ip != ip):
                        if bonjour:
                            bonjour.ende()
                        bonjour = Bonjour(socket.gethostname(), ip)
                except Exception as exc:  # Bonjour ist nur Komfort, SMB laeuft auch ohne
                    print(f"[Bonjour] {exc}")
            if ende.wait(TAKT):
                if bonjour:
                    bonjour.ende()
                return

    faden = threading.Thread(target=waechter, daemon=True)
    faden.start()
    adresse = f"http://127.0.0.1:{args.port}"
    print(f"\n  {APP_NAME} v{APP_VERSION}{'  (DEMO)' if args.demo else ''}\n  Auf diesem PC:  {adresse}")
    if args.host == "0.0.0.0":
        print(f"  Im Netzwerk:    http://{lan_ip()}:{args.port}")
    if args.demo:
        print("  Demo-Kennwort:  demo-kennwort")
    print("  Beenden mit Strg+C (Freigaben bleiben bestehen)\n")
    if not args.kein_browser:
        threading.Timer(0.8, webbrowser.open, (adresse,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        ende.set()
        faden.join(5)
        server.server_close()
        if temp:
            temp.cleanup()
    return 0


if __name__ == "__main__":
    sys.exit(main())
