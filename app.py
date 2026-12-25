#!/usr/bin/env python3
"""NAS-Dashboard-MK1 - Programmstart."""

import argparse
import contextlib
import getpass
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from nas import APP_NAME, APP_VERSION
from nas.fehler import NasFehler
from nas.kern import Nas
from nas.system import Linux, Nachbildung
from nas.web import TYPEN, Server, lan_ip

PORT = 8120
TAKT = 5  # Sekunden zwischen zwei Abgleichen (An-/Abstecken von Laufwerken)


PROGRAMM = Path(__file__).resolve().parent
DATEN = "/etc/nas-dashboard"


def demo_fuellen(nas):
    for name in ("anna", "ben", "medien"):
        nas.benutzer_neu(name, "demo-kennwort")
    nas.benutzer_aktiv("ben", False)
    nas.freigabe_speichern("Familie", "5e6f-daten", "Familie",
                           {"anna": "schreiben", "ben": "schreiben", "medien": "lesen"}, neu=True)
    nas.freigabe_speichern("Filme", "5e6f-daten", "Medien/Filme",
                           {"anna": "schreiben", "medien": "lesen"}, neu=True)
    nas.freigabe_speichern("Archiv", "92a3-archiv", "Archiv", {"anna": "lesen"}, neu=True)
    nas.system.sitzungen = [{"benutzer": "anna", "rechner": "192.168.200.23", "dateien": 3}]
    nas.admin_setzen("demo-kennwort")


def selbsttest():
    """Prueft Weboberflaeche, Symbole und Schnittstelle, ohne etwas am System zu aendern."""
    import json
    import urllib.request
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as ordner:
        nas = Nas(Nachbildung(ordner), ordner, os.path.join(ordner, "programm"))
        demo_fuellen(nas)
        server = Server(("127.0.0.1", 0), nas, PROGRAMM / "web")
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
    print(f"Selbsttest bestanden: {APP_NAME} v{APP_VERSION}")
    return 0


def nas_oeffnen(ordner):
    if os.geteuid() != 0:
        raise NasFehler("Bitte mit sudo starten (oder zum Ansehen: --demo).")
    ordner = Path(ordner)
    ordner.mkdir(parents=True, exist_ok=True)
    ordner.chmod(0o700)
    system = Linux(ordner)
    system.vorbereiten()
    return Nas(system, ordner, PROGRAMM)


def kennwort_setzen(ordner):
    nas = nas_oeffnen(ordner)
    kennwort = getpass.getpass("Neues Verwaltungskennwort (mind. 8 Zeichen): ")
    if kennwort != getpass.getpass("Wiederholen: "):
        raise NasFehler("Die Kennwörter sind verschieden.")
    nas.admin_setzen(kennwort)
    with contextlib.suppress(OSError):  # laufender Dienst muss das neue Kennwort laden
        subprocess.run(["systemctl", "try-restart", "nas-dashboard"], check=False)
    print("Gespeichert.")


def samba_test():
    """Echter SMB-Test mit laufendem smbd: Konten, Freigabe, Rechte, Aufraeumen."""
    import secrets
    import shutil
    kennwort = "Nt-" + secrets.token_urlsafe(12)
    schreiber, leser, freigabe = "nastest_s", "nastest_l", "Nas Test"
    basis = Path("/srv") / f"nas-test-{secrets.token_hex(4)}"

    def smb(name, befehl):
        p = subprocess.run(["smbclient", f"//127.0.0.1/{freigabe}", "-U", f"{name}%{kennwort}",
                            "-c", befehl], capture_output=True, text=True, cwd=basis)
        return p.returncode == 0 and "NT_STATUS" not in p.stdout

    with tempfile.TemporaryDirectory() as daten:
        nas = nas_oeffnen(daten)
        system = nas.system
        platte = {"wurzel": str(basis), "kurz": str(basis), "name": "Test", "id": "test",
                  "dateisystem": "ext4", "art": "Festplatte", "gesamt": 1, "frei": 1, "system": False}
        system.laufwerke, system.unbenutzt = lambda: [platte], lambda: []
        basis.mkdir()
        basis.chmod(0o755)
        (basis / "quelle.txt").write_text("ok")
        try:
            nas.benutzer_neu(schreiber, kennwort)
            nas.benutzer_neu(leser, kennwort)
            nas.freigabe_speichern(freigabe, "test", "daten",
                                   {schreiber: "schreiben", leser: "lesen"}, neu=True)
            nas.abgleich()
            assert not nas.meldungen, nas.meldungen
            assert nas.uebersicht()["freigaben"][0]["aktiv"]
            assert smb(schreiber, "put quelle.txt probe.txt"), "Schreiben ging nicht"
            print("Schreiben ueber SMB: ok")
            assert smb(leser, "get probe.txt gelesen.txt"), "Lesen ging nicht"
            assert not smb(leser, "put quelle.txt verboten.txt"), "Leser durfte schreiben"
            assert not (basis / "daten" / "verboten.txt").exists()
            print("Nur-Lesen wird durchgesetzt: ok")
            nas.freigabe_speichern(freigabe, "test", "daten", {schreiber: "schreiben"})
            assert not smb(leser, "ls"), "Benutzer ohne Recht kam hinein"
            print("Ohne Recht kein Zugriff: ok")
            nas.freigabe_speichern(freigabe, "test", "daten", {})
            assert not smb(schreiber, "ls"), "Freigabe ohne Rechte war offen"
            nas.freigabe_speichern(freigabe, "test", "daten", {schreiber: "schreiben"})
            nas.benutzer_aktiv(schreiber, False)
            assert not smb(schreiber, "ls"), "gesperrter Benutzer kam hinein"
            print("Gesperrter Benutzer wird abgewiesen: ok")
        finally:
            for schritt in (lambda: nas.freigabe_weg(freigabe), lambda: nas.benutzer_weg(schreiber),
                            lambda: nas.benutzer_weg(leser)):
                with contextlib.suppress(NasFehler):
                    schritt()
            shutil.rmtree(basis, ignore_errors=True)
        assert not {schreiber, leser} & set(system._konten())
    print("Samba-Test bestanden.")
    return 0


def main():
    p = argparse.ArgumentParser(description=f"{APP_NAME} v{APP_VERSION}")
    p.add_argument("--port", type=int, default=PORT, help=f"Webport (Standard {PORT})")
    p.add_argument("--host", default="0.0.0.0", help="127.0.0.1 = nur auf diesem Rechner erreichbar")
    p.add_argument("--daten", default=DATEN, help=f"Ordner fuer die Konfiguration (Standard {DATEN})")
    p.add_argument("--demo", action="store_true", help="Beispieldaten, aendert nichts am System")
    p.add_argument("--kennwort", action="store_true", help="Verwaltungskennwort setzen")
    p.add_argument("--selbsttest", action="store_true")
    p.add_argument("--samba-test", action="store_true", help="echter SMB-Test (sudo, smbd muss laufen)")
    args = p.parse_args()
    for strom in (sys.stdout, sys.stderr):
        if hasattr(strom, "reconfigure"):
            strom.reconfigure(errors="replace", line_buffering=True)
    temp = None
    try:
        if args.selbsttest:
            return selbsttest()
        if args.samba_test:
            return samba_test()
        if args.kennwort:
            kennwort_setzen(args.daten)
            return 0
        if args.demo:
            temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
            nas = Nas(Nachbildung(temp.name), temp.name, os.path.join(temp.name, "programm"))
            demo_fuellen(nas)
        else:
            nas = nas_oeffnen(args.daten)
        try:
            server = Server((args.host, args.port), nas, PROGRAMM / "web")
        except OSError:
            raise NasFehler(f"Port {args.port} ist belegt. Läuft das Programm schon? "
                            f"Anderer Port: --port {args.port + 1}") from None
    except (NasFehler, OSError) as exc:
        print(f"\n[FEHLER] {exc}\n")
        return 1

    ende = threading.Event()

    def waechter():
        laufwerke, zuletzt = None, 0
        while True:
            try:
                jetzt = [(p["wurzel"], p["id"]) for p in nas.system.laufwerke()] \
                    + [g["id"] for g in nas.system.unbenutzt()]
                # Sofort bei an-/abgesteckten Laufwerken, sonst einmal pro Minute
                if jetzt != laufwerke or time.monotonic() - zuletzt > 60:
                    laufwerke, zuletzt = jetzt, time.monotonic()
                    nas.abgleich()
            except (NasFehler, OSError) as exc:
                print(f"[Abgleich] {exc}")
            if ende.wait(TAKT):
                return

    faden = threading.Thread(target=waechter, daemon=True)
    faden.start()
    adresse = f"http://127.0.0.1:{args.port}"
    print(f"\n  {APP_NAME} v{APP_VERSION}{'  (DEMO)' if args.demo else ''}\n  Auf diesem Rechner:  {adresse}")
    if args.host == "0.0.0.0":
        print(f"  Im Netzwerk:    http://{lan_ip()}:{args.port}")
    if args.demo:
        print("  Demo-Kennwort:  demo-kennwort")
    print("  Beenden mit Strg+C (Freigaben bleiben bestehen)\n")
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
