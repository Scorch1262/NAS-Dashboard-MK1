#!/usr/bin/env python3
"""NAS-Dashboard-MK1 - Programmstart."""

import argparse
import contextlib
import getpass
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path

from nas import APP_NAME, APP_VERSION
from nas.fehler import NasFehler
from nas.kern import Nas
from nas.linux import Linux
from nas.nachbildung import Nachbildung
from nas.openwrt import VORLAGE, OpenWrt, openwrt
from nas.web import TYPEN, Server, lan_ip
from nas.windows_system import Windows

PORT = 8120
TAKT = 5  # Sekunden zwischen zwei Abgleichen (An-/Abstecken von Laufwerken)


DATEN = "/etc/nas-dashboard"  # Linux; unter Windows: Ordner "daten" neben der exe
# Mitgelieferte Dateien (in der exe entpackt) und Ordner, in dem das Programm liegt
PROGRAMM = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
PROGRAMMORDNER = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent


def temp_ordner():
    # Windows sperrt Dateien manchmal noch beim Aufraeumen; die Option gibt es ab Python 3.10
    extra = {"ignore_cleanup_errors": True} if sys.version_info >= (3, 10) else {}
    return tempfile.TemporaryDirectory(**extra)


def demo_fuellen(nas):
    for name in ("anna", "ben", "medien"):
        nas.benutzer_neu(name, "demo-kennwort")
    nas.benutzer_aktiv("ben", False)
    daten, archiv = ("5E6F7081", "92A3B4C5") if nas.windows else ("5e6f-daten", "92a3-archiv")
    nas.freigabe_speichern("Familie", daten, "Familie",
                           {"anna": "schreiben", "ben": "schreiben", "medien": "lesen"}, neu=True)
    nas.freigabe_speichern("Filme", daten, "Medien/Filme",
                           {"anna": "schreiben", "medien": "lesen"}, neu=True)
    nas.freigabe_speichern("Archiv", archiv, "Archiv", {"anna": "lesen"}, neu=True)
    nas.system.sitzungen = [{"benutzer": "anna", "rechner": "192.168.200.23", "dateien": 3}]
    nas.admin_setzen("demo-kennwort")


def selbsttest():
    """Prueft Weboberflaeche, Symbole und Schnittstelle, ohne etwas am System zu aendern."""
    import json
    import urllib.request
    with temp_ordner() as ordner:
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
    if os.name == "nt":
        from nas.mdns import Bonjour
        Bonjour("NAS-Selbsttest", "127.0.0.1", ["127.0.0.1"]).ende()
    print(f"Selbsttest bestanden: {APP_NAME} v{APP_VERSION}")
    return 0


def nas_oeffnen(ordner):
    if os.geteuid() != 0:
        raise NasFehler("Bitte mit sudo starten (oder zum Ansehen: --demo).")
    ordner = Path(ordner)
    ordner.mkdir(parents=True, exist_ok=True)
    ordner.chmod(0o700)
    system = OpenWrt(ordner) if openwrt() else Linux(ordner)
    system.vorbereiten()
    return Nas(system, ordner, PROGRAMMORDNER)


def abschalten(ordner):
    system = OpenWrt(ordner) if openwrt() else Linux(ordner)
    system.abschalten(VORLAGE if openwrt() and os.path.isfile(VORLAGE) else None)
    if openwrt():
        subprocess.run(["/etc/init.d/samba4", "restart"], check=False)
    print("Freigaben abgeschaltet.")


def erstkennwort(nas, datei):
    """Fuer Rechner ohne Bildschirm: Zufallskennwort erzeugen und in eine Datei legen."""
    if nas.konfig["admin"]:
        return
    kennwort = secrets.token_urlsafe(12)
    fd = os.open(datei, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(kennwort + "\n")
    nas.admin_setzen(kennwort)
    print(f"Erstkennwort fuer die Verwaltung steht in {datei}")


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


def windows_test():
    """Echter SMB-Test auf dem Build-Server: Konten, Freigabe, Rechte, Aufraeumen."""
    import secrets
    import shutil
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
        nas = Nas(system, daten, PROGRAMMORDNER)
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


def windows_oeffnen(ordner):
    import ctypes
    if not ctypes.windll.shell32.IsUserAnAdmin():
        raise NasFehler("Bitte als Administrator starten.")
    ordner = Path(ordner) if ordner else PROGRAMMORDNER / "daten"
    ordner.mkdir(parents=True, exist_ok=True)
    system = Windows()
    system.schuetzen(ordner)
    system.vorbereiten()
    system.alten_autostart_entfernen()
    return Nas(system, ordner, PROGRAMMORDNER)


def main():
    p = argparse.ArgumentParser(description=f"{APP_NAME} v{APP_VERSION}")
    p.add_argument("--port", type=int, default=PORT, help=f"Webport (Standard {PORT})")
    p.add_argument("--host", default="0.0.0.0", help="127.0.0.1 = nur auf diesem Rechner erreichbar")
    p.add_argument("--daten", help=f"Ordner fuer die Konfiguration (Linux: {DATEN}, Windows: daten neben der exe)")
    p.add_argument("--demo", action="store_true", help="Beispieldaten, aendert nichts am System")
    p.add_argument("--kennwort", action="store_true", help="Linux: Verwaltungskennwort setzen")
    p.add_argument("--kein-browser", action="store_true", help="Windows: Browser nicht oeffnen")
    p.add_argument("--erstkennwort", metavar="DATEI", help="Linux: Zufallskennwort anlegen, falls keines gesetzt")
    p.add_argument("--abschalten", action="store_true", help="Linux: alle Freigaben aus Samba nehmen")
    p.add_argument("--windows-test", action="store_true", help=argparse.SUPPRESS)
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
        if args.windows_test:
            return windows_test()
        if args.abschalten:
            abschalten(args.daten or DATEN)
            return 0
        if args.samba_test:
            return samba_test()
        if args.kennwort:
            kennwort_setzen(args.daten or DATEN)
            return 0
        if args.demo:
            temp = temp_ordner()
            nas = Nas(Nachbildung(temp.name), temp.name, os.path.join(temp.name, "programm"))
            demo_fuellen(nas)
        elif os.name == "nt":
            nas = windows_oeffnen(args.daten)
        else:
            nas = nas_oeffnen(args.daten or DATEN)
            if args.erstkennwort:
                erstkennwort(nas, args.erstkennwort)
        try:
            server = Server((args.host, args.port), nas, PROGRAMM / "web")
            server.erstkennwort = args.erstkennwort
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
                jetzt = [(p["wurzel"], p["id"]) for p in nas.system.laufwerke()] \
                    + [g["id"] for g in nas.system.unbenutzt()]
                # Sofort bei an-/abgesteckten Laufwerken, sonst einmal pro Minute
                if jetzt != laufwerke or time.monotonic() - zuletzt > 60:
                    laufwerke, zuletzt = jetzt, time.monotonic()
                    nas.abgleich()
            except (NasFehler, OSError) as exc:
                print(f"[Abgleich] {exc}")
            if os.name == "nt" and not args.demo:  # Linux: Anzeige uebernimmt Avahi
                try:
                    from nas.mdns import Bonjour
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
    print(f"\n  {APP_NAME} v{APP_VERSION}{'  (DEMO)' if args.demo else ''}\n  Auf diesem Rechner:  {adresse}")
    if args.host == "0.0.0.0":
        print(f"  Im Netzwerk:    http://{lan_ip()}:{args.port}")
    if args.demo:
        print("  Demo-Kennwort:  demo-kennwort")
    print("  Beenden mit Strg+C (Freigaben bleiben bestehen)\n")
    if os.name == "nt" and not args.kein_browser:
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
