"""Regeln des NAS: Benutzer, Ordner-Freigaben, Konfiguration und Abgleich mit Windows."""

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
from pathlib import Path

from .fehler import NasFehler

NAME_BENUTZER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,19}")
NAME_FREIGABE = re.compile(r"[A-Za-z0-9ÄÖÜäöüß][A-Za-z0-9ÄÖÜäöüß _-]{0,39}")
RECHTE = ("lesen", "schreiben")
RESERVIERT = {"admin$", "ipc$", "print$", "netlogon", "sysvol", "global", "con", "nul"}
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
        self.konfig = {"version": 3, "admin": "", "benutzer": {}, "freigaben": {}, "entfernen": []}
        self.meldungen = {}  # Freigabe -> Grund, warum sie nicht aktiv ist
        if self.datei.is_file():
            try:
                alt = json.loads(self.datei.read_text(encoding="utf-8"))
                self.konfig.update(self._uebernehmen(alt))
            except (ValueError, OSError, AttributeError, KeyError) as exc:
                raise NasFehler(f"{self.datei} ist nicht lesbar: {exc}") from None

    @staticmethod
    def _uebernehmen(alt):
        """Aeltere Versionen: v1 (Windows-Konten) und v2 (WebDAV-Benutzer)."""
        version = alt.get("version", 1)
        if version == 3:
            return alt
        freigaben, entfernen = {}, []
        for n, f in alt.get("freigaben", {}).items():
            ordner = f["ordner"].replace("\\", "/")
            if ordner:
                freigaben[n] = {"laufwerk": f["laufwerk"], "ordner": ordner, "rechte": f["rechte"]}
            else:
                entfernen.append(n)  # ganze Laufwerke sind nicht mehr erlaubt
        benutzer = {n: {"aktiv": b["aktiv"]} for n, b in alt.get("benutzer", {}).items()}
        return {"version": 3, "admin": alt.get("admin", ""), "benutzer": benutzer,
                "freigaben": freigaben, "entfernen": entfernen}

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

    # ----- Benutzer -----
    @staticmethod
    def _kennwort(kennwort):
        kennwort = text(kennwort, "Kennwort", 127)
        if len(kennwort) < 8:
            raise NasFehler("Das Kennwort braucht mindestens 8 Zeichen.")
        return kennwort

    def _finde(self, name):
        if name not in self.konfig["benutzer"]:
            raise NasFehler("Benutzer unbekannt.")
        return self.konfig["benutzer"][name]

    def _konten(self):
        return {b["name"]: b["aktiv"] for b in self.system.status()["benutzer"]}

    def benutzer_neu(self, name, kennwort):
        name = text(name, "Benutzername", 20)
        if not NAME_BENUTZER.fullmatch(name) or name.endswith("."):
            raise NasFehler("Benutzername: 1–20 Zeichen (A–Z, 0–9, Punkt, Minus, Unterstrich).")
        kennwort = self._kennwort(kennwort)
        with self.sperre:
            if name.lower() in (n.lower() for n in self.konfig["benutzer"]):
                raise NasFehler("Diesen Benutzer gibt es bereits.")
            self.system.benutzer_setzen(name, kennwort)
            self.konfig["benutzer"][name] = {"aktiv": True}
            self.speichern()

    def benutzer_kennwort(self, name, kennwort):
        kennwort = self._kennwort(kennwort)
        with self.sperre:
            benutzer = self._finde(name)
            self.system.benutzer_setzen(name, kennwort)
            if not benutzer["aktiv"]:
                self.system.benutzer_aktiv(name, False)
            self.abgleich()  # neues Konto bekommt seine Rechte

    def benutzer_aktiv(self, name, aktiv):
        with self.sperre:
            benutzer = self._finde(name)
            if name in self._konten():
                self.system.benutzer_aktiv(name, bool(aktiv))
            benutzer["aktiv"] = bool(aktiv)
            self.speichern()

    def benutzer_weg(self, name):
        with self.sperre:
            self._finde(name)
            self.system.benutzer_weg(name)
            del self.konfig["benutzer"][name]
            for f in self.konfig["freigaben"].values():
                f["rechte"].pop(name, None)
            self.speichern()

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
        if not NAME_FREIGABE.fullmatch(name) or name.lower() in RESERVIERT:
            raise NasFehler("Name: 1–40 Zeichen (Buchstaben, Ziffern, Leerzeichen, Minus, Unterstrich).")
        if not isinstance(rechte, dict):
            raise NasFehler("Ungültige Rechte.")
        with self.sperre:
            alle = self.konfig["freigaben"]
            sauber = {n: r for n, r in rechte.items() if n in self.konfig["benutzer"] and r in RECHTE}
            if neu:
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
                eintrag = {"laufwerk": platte["id"], "ordner": "/".join(teile), "rechte": sauber}
            else:
                if name not in alle:
                    raise NasFehler("Freigabe unbekannt.")
                eintrag = {**alle[name], "rechte": sauber}
                platte = self._laufwerk(eintrag["laufwerk"])
            self._setzen(name, eintrag, platte, self._konten())
            alle[name] = eintrag
            self.meldungen.pop(name, None)
            self.speichern()

    @staticmethod
    def _ntfs(platte):
        return platte["dateisystem"].upper() in ("NTFS", "REFS")

    def _setzen(self, name, f, platte, konten):
        rechte = {n: r for n, r in f["rechte"].items() if n in konten}
        self.system.freigabe_setzen(
            name, self._pfad(platte, ordner_teile(f["ordner"])),
            sorted(n for n, r in rechte.items() if r == "lesen"),
            sorted(n for n, r in rechte.items() if r == "schreiben"),
            self._ntfs(platte))

    def freigabe_weg(self, name):
        with self.sperre:
            f = self.konfig["freigaben"].get(text(name, "Name", 40))
            if f is None:
                raise NasFehler("Freigabe unbekannt.")
            platte = next((p for p in self.system.laufwerke() if p["id"] == f["laufwerk"]), None)
            pfad = os.path.join(platte["wurzel"], *f["ordner"].split("/")) if platte else ""
            self.system.freigabe_weg(name, pfad, bool(platte) and self._ntfs(platte))
            del self.konfig["freigaben"][name]
            self.meldungen.pop(name, None)
            self.speichern()

    def abgleich(self):
        """Stellt Windows auf den gespeicherten Stand.

        Laufwerke werden an der Datentraeger-Kennung erkannt. Aendert sich der
        Buchstabe, wandert die Freigabe mit. Fehlt das Laufwerk, wird die Freigabe
        entfernt, damit nie ein fremder Datentraeger unter dem Namen erscheint.
        """
        with self.sperre:
            platten = {p["id"]: p for p in self.system.laufwerke()}
            stand = self.system.status()
            konten = {b["name"]: b["aktiv"] for b in stand["benutzer"]}
            aktiv = {f["name"]: f for f in stand["freigaben"]}
            geaendert = bool(self.konfig["entfernen"])

            for name in self.konfig["entfernen"]:
                self.system.freigabe_weg(name, "", False)
            self.konfig["entfernen"] = []
            for name, an in konten.items():
                if name not in self.konfig["benutzer"]:  # Konto aus Version 1
                    self.konfig["benutzer"][name] = {"aktiv": an}
                    geaendert = True
                elif self.konfig["benutzer"][name]["aktiv"] != an:
                    self.system.benutzer_aktiv(name, not an)

            for name, f in self.konfig["freigaben"].items():
                platte = platten.get(f["laufwerk"])
                ist = aktiv.get(name)
                try:
                    if platte is None:
                        if ist:
                            self.system.freigabe_weg(name, "", False)
                        self.meldungen[name] = "Laufwerk fehlt"
                        continue
                    pfad = self._pfad(platte, ordner_teile(f["ordner"]))
                    if not os.path.isdir(pfad):
                        if ist:
                            self.system.freigabe_weg(name, "", False)
                        raise NasFehler("Ordner fehlt")
                    soll = {n: r for n, r in f["rechte"].items() if n in konten}
                    if not ist or os.path.normcase(ist["pfad"]) != os.path.normcase(pfad) \
                            or ist["rechte"] != soll:
                        self._setzen(name, f, platte, konten)
                    self.meldungen.pop(name, None)
                except (NasFehler, OSError) as exc:
                    self.meldungen[name] = str(exc)
            if geaendert:
                self.speichern()

    def uebersicht(self):
        with self.sperre:
            platten = self.system.laufwerke()
            stand = self.system.status()
            nach_id = {p["id"]: p for p in platten}
            aktiv = {f["name"] for f in stand["freigaben"]}
            konten = {b["name"] for b in stand["benutzer"]}
            freigaben = []
            for name, f in sorted(self.konfig["freigaben"].items(), key=lambda x: x[0].lower()):
                platte = nach_id.get(f["laufwerk"])
                anzeige = (platte["kurz"] if platte else "?:") + "\\" + f["ordner"].replace("/", "\\")
                freigaben.append({"name": name, **f, "anzeige": anzeige,
                                  "aktiv": name in aktiv and bool(platte),
                                  "meldung": self.meldungen.get(name, "")})
            return {
                "laufwerke": platten, "freigaben": freigaben,
                "benutzer": [{"name": n, "aktiv": b["aktiv"], "konto": n in konten} for n, b in
                             sorted(self.konfig["benutzer"].items(), key=lambda x: x[0].lower())],
                "sitzungen": stand["sitzungen"], "netze": stand["netze"]}
