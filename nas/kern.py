"""Regeln des NAS: eigene Benutzer, Ordner-Freigaben, Konfiguration."""

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

from .fehler import NasFehler

NAME_BENUTZER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,19}")
NAME_FREIGABE = re.compile(r"[A-Za-z0-9ÄÖÜäöüß][A-Za-z0-9ÄÖÜäöüß _-]{0,39}")
RECHTE = ("lesen", "schreiben")
REALM = "NAS-Dashboard"
RUNDEN = 300_000
# Auf dem Windows-Laufwerk gesperrt (klein geschrieben)
GESPERRT = {"windows", "program files", "program files (x86)", "programdata", "recovery", "boot"}
IMMER_GESPERRT = {"$recycle.bin", "system volume information"}


def kennwort_hash(kennwort, salz=None):
    salz = salz or secrets.token_bytes(16)
    wert = hashlib.pbkdf2_hmac("sha256", kennwort.encode(), salz, RUNDEN)
    return f"{salz.hex()}:{wert.hex()}"


def kennwort_passt(kennwort, gespeichert):
    try:
        salz = bytes.fromhex(gespeichert.split(":")[0])
    except ValueError:
        return False
    return hmac.compare_digest(kennwort_hash(kennwort, salz), gespeichert)


def digest_hash(name, kennwort):
    """Von der HTTP-Digest-Anmeldung vorgegeben (MD5) - Windows kann nichts anderes."""
    return hashlib.md5(f"{name}:{REALM}:{kennwort}".encode()).hexdigest()


def text(wert, feld, maximal=260):
    if not isinstance(wert, str) or len(wert) > maximal or any(ord(z) < 32 for z in wert):
        raise NasFehler(f"Ungültige Angabe: {feld}")
    return wert


def liegt_in(pfad, ordner):
    """Liegt pfad in ordner (oder ist er es)? Gross/Klein egal wie unter Windows."""
    a = os.path.normpath(pfad).lower().rstrip(os.sep) + os.sep
    b = os.path.normpath(ordner).lower().rstrip(os.sep) + os.sep
    return a.startswith(b)


def ordner_teile(ordner):
    teile = [t for t in text(ordner, "Ordner").replace("\\", "/").strip().split("/") if t]
    for t in teile:
        if t in (".", "..") or any(z in t for z in ':*?"<>|') or t != t.rstrip(" ."):
            raise NasFehler("Der Ordner enthält ungültige Zeichen.")
    return teile


def pruefe_ort(platte, teile):
    """Nur einzelne Ordner: nie ein ganzes Laufwerk, keine Systemordner."""
    klein = [t.lower() for t in teile]
    if not klein:
        raise NasFehler("Ganze Laufwerke können nicht freigegeben werden. Bitte einen Ordner wählen.")
    if klein[0] in IMMER_GESPERRT:
        raise NasFehler("Dieser Systemordner kann nicht freigegeben werden.")
    if platte["system"]:
        if klein[0] in GESPERRT or "appdata" in klein or (klein[0] == "users" and len(klein) < 3):
            raise NasFehler("Windows-, Programm- und ganze Benutzerordner sind gesperrt.")


class Nas:
    def __init__(self, system, ordner, programmordner):
        self.system = system
        self.programmordner = os.path.realpath(programmordner)
        self.datei = Path(ordner) / "config.json"
        self.sperre = threading.RLock()
        self.konfig = {"version": 2, "admin": "", "benutzer": {}, "freigaben": {}}
        self.aktiv = {}       # Freigabe -> (Pfad, Laufwerkswurzel, Kennung)
        self.meldungen = {}   # Freigabe -> Grund, warum sie nicht aktiv ist
        self.sitzungen = {}   # (Benutzer, Adresse) -> letzter Zugriff
        self.geaendert = lambda: None  # setzt der Dateiserver
        if self.datei.is_file():
            try:
                alt = json.loads(self.datei.read_text(encoding="utf-8"))
                if alt.get("version") != 2:
                    alt = self._aus_version_1(alt)
                self.konfig.update(alt)
            except (ValueError, OSError, AttributeError, KeyError) as exc:
                raise NasFehler(f"{self.datei} ist nicht lesbar: {exc}") from None
        self.abgleich()

    @staticmethod
    def _aus_version_1(alt):
        """v1 nutzte Windows-Konten: nur Kennwort und Ordner-Freigaben bleiben."""
        freigaben = {
            n: {"laufwerk": f["laufwerk"], "ordner": f["ordner"].replace("\\", "/"), "rechte": {}}
            for n, f in alt.get("freigaben", {}).items() if f["ordner"]}
        return {"version": 2, "admin": alt.get("admin", ""), "benutzer": {}, "freigaben": freigaben}

    def speichern(self):
        neu = self.datei.with_suffix(".neu")
        neu.write_text(json.dumps(self.konfig, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(neu, self.datei)

    # ----- Verwaltungskennwort -----
    def admin_setzen(self, kennwort):
        kennwort = text(kennwort, "Kennwort", 128)
        if len(kennwort) < 8:
            raise NasFehler("Das Kennwort braucht mindestens 8 Zeichen.")
        with self.sperre:
            self.konfig["admin"] = kennwort_hash(kennwort)
            self.speichern()

    # ----- Benutzer (nur in diesem Programm) -----
    @staticmethod
    def _kennwort(kennwort):
        kennwort = text(kennwort, "Kennwort", 127)
        if len(kennwort) < 8 or not kennwort.isascii():
            raise NasFehler("Kennwort: mindestens 8 Zeichen, ohne Umlaute und Sonderbuchstaben.")
        return kennwort

    def _finde(self, name):
        if name not in self.konfig["benutzer"]:
            raise NasFehler("Benutzer unbekannt.")
        return self.konfig["benutzer"][name]

    def benutzer_neu(self, name, kennwort):
        name = text(name, "Benutzername", 20)
        if not NAME_BENUTZER.fullmatch(name):
            raise NasFehler("Benutzername: 1–20 Zeichen (A–Z, 0–9, Punkt, Minus, Unterstrich).")
        kennwort = self._kennwort(kennwort)
        with self.sperre:
            if name.lower() in (n.lower() for n in self.konfig["benutzer"]):
                raise NasFehler("Diesen Benutzer gibt es bereits.")
            self.konfig["benutzer"][name] = {"digest": digest_hash(name, kennwort), "aktiv": True}
            self.speichern()

    def benutzer_kennwort(self, name, kennwort):
        kennwort = self._kennwort(kennwort)
        with self.sperre:
            self._finde(name)["digest"] = digest_hash(name, kennwort)
            self.speichern()

    def benutzer_aktiv(self, name, aktiv):
        with self.sperre:
            self._finde(name)["aktiv"] = bool(aktiv)
            self.speichern()

    def benutzer_weg(self, name):
        with self.sperre:
            self._finde(name)
            del self.konfig["benutzer"][name]
            for f in self.konfig["freigaben"].values():
                f["rechte"].pop(name, None)
            self.speichern()

    def digest(self, name):
        b = self.konfig["benutzer"].get(name)
        return b["digest"] if b and b["aktiv"] else None

    def recht(self, name, freigabe):
        """'lesen', 'schreiben' oder None - wird bei jeder Anfrage neu gefragt."""
        if self.digest(name) is None:
            return None
        f = self.konfig["freigaben"].get(freigabe)
        return f["rechte"].get(name) if f else None

    # ----- Freigaben -----
    def _laufwerk(self, kennung):
        for platte in self.system.laufwerke():
            if platte["id"] == kennung:
                return platte
        raise NasFehler("Laufwerk nicht gefunden. Ist es angeschlossen?")

    def _pfad(self, platte, teile):
        """Echter Pfad, erneut geprueft (Verknuepfungen koennten woanders hinzeigen)."""
        pruefe_ort(platte, teile)
        wurzel = os.path.realpath(platte["wurzel"])
        echt = os.path.realpath(os.path.join(platte["wurzel"], *teile))
        if not liegt_in(echt, wurzel):
            raise NasFehler("Der Ordner verweist auf ein anderes Laufwerk.")
        pruefe_ort(platte, ordner_teile(os.path.relpath(echt, wurzel).replace(os.sep, "/"))
                   if os.path.normcase(echt) != os.path.normcase(wurzel) else [])
        if liegt_in(echt, self.programmordner) or liegt_in(self.programmordner, echt):
            raise NasFehler("Der Ordner überschneidet sich mit dem Programmordner des NAS.")
        return echt

    def unterordner(self, kennung, ordner):
        """Fuer die Ordnerauswahl auf der Verwaltungsseite."""
        platte = self._laufwerk(text(kennung, "Laufwerk", 16))
        teile = ordner_teile(ordner)
        basis = os.path.join(platte["wurzel"], *teile)
        namen = []
        try:
            with os.scandir(basis) as eintraege:
                for e in eintraege:
                    if e.name.startswith(("$", ".")) or not e.is_dir(follow_symlinks=False):
                        continue
                    if e.name.lower() in IMMER_GESPERRT:
                        continue
                    if platte["system"] and not teile and e.name.lower() in GESPERRT:
                        continue
                    namen.append(e.name)
        except OSError:
            raise NasFehler("Ordner kann nicht gelesen werden.") from None
        return {"pfad": "/".join(teile), "ordner": sorted(namen, key=str.lower)[:500]}

    def freigabe_speichern(self, name, kennung, ordner, rechte, neu=False):
        name = text(name, "Name", 40).strip()
        if not NAME_FREIGABE.fullmatch(name):
            raise NasFehler("Name: 1–40 Zeichen (Buchstaben, Ziffern, Leerzeichen, Minus, Unterstrich).")
        if not isinstance(rechte, dict):
            raise NasFehler("Ungültige Rechte.")
        with self.sperre:
            alle = self.konfig["freigaben"]
            sauber = {n: r for n, r in rechte.items() if n in self.konfig["benutzer"] and r in RECHTE}
            if not neu:
                if name not in alle:
                    raise NasFehler("Freigabe unbekannt.")
                alle[name]["rechte"] = sauber
            else:
                if name.lower() in (n.lower() for n in alle):
                    raise NasFehler("Diese Freigabe gibt es bereits.")
                platte = self._laufwerk(text(kennung, "Laufwerk", 16))
                teile = ordner_teile(ordner)
                pruefe_ort(platte, teile)
                pfad = os.path.join(platte["wurzel"], *teile)
                for anderer, f in alle.items():
                    if f["laufwerk"] != platte["id"]:
                        continue
                    anderer_pfad = os.path.join(platte["wurzel"], *f["ordner"].split("/"))
                    if liegt_in(pfad, anderer_pfad) or liegt_in(anderer_pfad, pfad):
                        raise NasFehler(f"Der Ordner überschneidet sich mit der Freigabe „{anderer}“.")
                self._pfad(platte, teile)  # vor dem Anlegen pruefen
                os.makedirs(pfad, exist_ok=True)
                alle[name] = {"laufwerk": platte["id"], "ordner": "/".join(teile), "rechte": sauber}
            self.speichern()
            self.abgleich()

    def freigabe_weg(self, name):
        with self.sperre:
            if self.konfig["freigaben"].pop(text(name, "Name", 40), None) is None:
                raise NasFehler("Freigabe unbekannt.")
            self.speichern()
            self.abgleich()

    def abgleich(self):
        """Welche Freigaben sind gerade erreichbar? Laufwerke zaehlen nach Kennung."""
        with self.sperre:
            platten = {p["id"]: p for p in self.system.laufwerke()}
            aktiv, meldungen = {}, {}
            for name, f in self.konfig["freigaben"].items():
                platte = platten.get(f["laufwerk"])
                if platte is None:
                    meldungen[name] = "Laufwerk fehlt"
                    continue
                try:
                    pfad = self._pfad(platte, ordner_teile(f["ordner"]))
                    if not os.path.isdir(pfad):
                        raise NasFehler("Ordner fehlt")
                    aktiv[name] = (pfad, platte["wurzel"], platte["id"])
                except (NasFehler, OSError) as exc:
                    meldungen[name] = str(exc)
            neu = aktiv != self.aktiv
            self.aktiv, self.meldungen = aktiv, meldungen
        if neu:
            self.geaendert()

    def uebersicht(self):
        self.abgleich()
        with self.sperre:
            platten = self.system.laufwerke()
            nach_id = {p["id"]: p for p in platten}
            freigaben = []
            for name, f in sorted(self.konfig["freigaben"].items(), key=lambda x: x[0].lower()):
                platte = nach_id.get(f["laufwerk"])
                anzeige = (platte["kurz"] if platte else "?:") + "\\" + f["ordner"].replace("/", "\\")
                freigaben.append({"name": name, **f, "anzeige": anzeige, "aktiv": name in self.aktiv,
                                  "meldung": self.meldungen.get(name, "")})
            grenze = time.time() - 300
            return {
                "laufwerke": platten, "freigaben": freigaben,
                "benutzer": [{"name": n, "aktiv": b["aktiv"]} for n, b in
                             sorted(self.konfig["benutzer"].items(), key=lambda x: x[0].lower())],
                "sitzungen": [{"benutzer": u, "rechner": ip, "vor": int(time.time() - t)}
                              for (u, ip), t in list(self.sitzungen.items()) if t > grenze]}
