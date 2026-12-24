"""Regeln des NAS: Pruefungen, Konfiguration und Abgleich mit Windows."""

import hashlib
import hmac
import json
import ntpath
import os
import re
import secrets
import threading
from pathlib import Path

from .fehler import NasFehler

NAME_BENUTZER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,19}")
NAME_FREIGABE = re.compile(r"[A-Za-z0-9ÄÖÜäöüß][A-Za-z0-9ÄÖÜäöüß _-]{0,39}")
RESERVIERT = {"admin$", "ipc$", "print$", "netlogon", "sysvol", "global", "con", "nul"}
RECHTE = ("lesen", "schreiben")
RUNDEN = 300_000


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
    """Liegt pfad in ordner (oder ist er es)? Windows-Regeln, Gross/Klein egal."""
    a = ntpath.normcase(ntpath.normpath(pfad)).rstrip("\\") + "\\"
    b = ntpath.normcase(ntpath.normpath(ordner)).rstrip("\\") + "\\"
    return a.startswith(b)


class Nas:
    def __init__(self, system, ordner, programmordner):
        self.system = system
        self.programmordner = str(programmordner)
        self.datei = Path(ordner) / "config.json"
        self.sperre = threading.RLock()
        self.konfig = {"admin": "", "freigaben": {}}
        self.meldungen = {}  # Freigabe -> letzter Fehler
        if self.datei.is_file():
            try:
                self.konfig.update(json.loads(self.datei.read_text(encoding="utf-8")))
            except (ValueError, OSError) as exc:
                raise NasFehler(f"{self.datei} ist beschädigt: {exc}") from None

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
    def _benutzer(self):
        return {b["name"] for b in self.system.status()["benutzer"]}

    def benutzer_neu(self, name, kennwort):
        name = text(name, "Benutzername", 20)
        if not NAME_BENUTZER.fullmatch(name) or name.endswith("."):
            raise NasFehler("Benutzername: 1–20 Zeichen (A–Z, 0–9, Punkt, Minus, Unterstrich).")
        with self.sperre:
            self.system.benutzer_neu(name, self._kennwort(kennwort))

    @staticmethod
    def _kennwort(kennwort):
        kennwort = text(kennwort, "Kennwort", 127)
        if len(kennwort) < 8:
            raise NasFehler("Das Kennwort braucht mindestens 8 Zeichen.")
        return kennwort

    def benutzer_kennwort(self, name, kennwort):
        with self.sperre:
            self.system.benutzer_kennwort(text(name, "Benutzer", 20), self._kennwort(kennwort))

    def benutzer_aktiv(self, name, aktiv):
        with self.sperre:
            self.system.benutzer_aktiv(text(name, "Benutzer", 20), bool(aktiv))

    def benutzer_weg(self, name):
        with self.sperre:
            self.system.benutzer_weg(text(name, "Benutzer", 20))
            for f in self.konfig["freigaben"].values():
                f["rechte"].pop(name, None)
            self.speichern()

    # ----- Freigaben -----
    def _laufwerk(self, kennung):
        for platte in self.system.laufwerke():
            if platte["id"] == kennung:
                return platte
        raise NasFehler("Laufwerk nicht gefunden. Ist es angeschlossen?")

    def _pfad(self, platte, unterordner):
        teil = text(unterordner, "Ordner").replace("/", "\\").strip().strip("\\")
        teile = [t for t in teil.split("\\") if t]
        for t in teile:
            if t in (".", "..") or any(z in t for z in ':*?"<>|') or t != t.rstrip(" ."):
                raise NasFehler("Der Ordner enthält ungültige Zeichen.")
        pfad = platte["wurzel"] + "\\".join(teile)
        if platte["system"] and (len(teile) < 1 or teile[0].lower() != "nas"):
            raise NasFehler("Auf dem Windows-Laufwerk sind nur Ordner unterhalb von \\NAS erlaubt.")
        if teile and teile[0].lower() in ("$recycle.bin", "system volume information"):
            raise NasFehler("Dieser Systemordner kann nicht freigegeben werden.")
        return pfad, "\\".join(teile)

    def freigabe_speichern(self, name, kennung, unterordner, rechte, neu=False):
        name = text(name, "Name", 40).strip()
        if not NAME_FREIGABE.fullmatch(name) or name.lower() in RESERVIERT:
            raise NasFehler("Name: 1–40 Zeichen (Buchstaben, Ziffern, Leerzeichen, Minus, Unterstrich).")
        if not isinstance(rechte, dict):
            raise NasFehler("Ungültige Rechte.")
        with self.sperre:
            vorhanden = {n.lower(): n for n in self.konfig["freigaben"]}
            alt = self.konfig["freigaben"].get(name)
            if neu and name.lower() in vorhanden:
                raise NasFehler("Diese Freigabe gibt es bereits.")
            if not neu and alt is None:
                raise NasFehler("Freigabe unbekannt.")
            platte = self._laufwerk(text(kennung, "Laufwerk", 16))
            pfad, teil = self._pfad(platte, unterordner)
            if not neu and (alt["laufwerk"], alt["ordner"]) != (platte["id"], teil):
                raise NasFehler("Laufwerk und Ordner einer Freigabe lassen sich nicht ändern.")
            bekannt = self._benutzer()
            sauber = {n: r for n, r in rechte.items() if n in bekannt and r in RECHTE}
            if neu:
                self.system.ordner_anlegen(pfad)
            echt = self.system.echter_pfad(pfad)
            if liegt_in(echt, self.programmordner) or liegt_in(self.programmordner, echt):
                raise NasFehler("Der Ordner überschneidet sich mit dem Programmordner des NAS.")
            if neu:
                if platte["system"] and not liegt_in(echt, platte["wurzel"] + "NAS"):
                    raise NasFehler("Der Ordner verweist aus \\NAS heraus.")
                for anderer, f in self.konfig["freigaben"].items():
                    if f["laufwerk"] != platte["id"]:
                        continue
                    anderer_pfad = platte["wurzel"] + f["ordner"]
                    if liegt_in(pfad, anderer_pfad) or liegt_in(anderer_pfad, pfad):
                        raise NasFehler(f"Der Ordner überschneidet sich mit der Freigabe „{anderer}“.")
            self._setzen(name, pfad, sauber, platte)
            self.konfig["freigaben"][name] = {"laufwerk": platte["id"], "ordner": teil,
                                             "pfad": pfad, "rechte": sauber}
            self.meldungen.pop(name, None)
            self.speichern()

    def _setzen(self, name, pfad, rechte, platte):
        self.system.freigabe_setzen(
            name, pfad,
            sorted(n for n, r in rechte.items() if r == "lesen"),
            sorted(n for n, r in rechte.items() if r == "schreiben"),
            platte["dateisystem"].upper() in ("NTFS", "REFS"))

    def freigabe_weg(self, name):
        with self.sperre:
            f = self.konfig["freigaben"].get(text(name, "Name", 40))
            if f is None:
                raise NasFehler("Freigabe unbekannt.")
            platte = next((p for p in self.system.laufwerke() if p["id"] == f["laufwerk"]), None)
            ntfs = bool(platte) and platte["dateisystem"].upper() in ("NTFS", "REFS")
            self.system.freigabe_weg(name, platte["wurzel"] + f["ordner"] if platte else f["pfad"], ntfs)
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
            aktiv = {f["name"]: f for f in stand["freigaben"]}
            bekannt = {b["name"] for b in stand["benutzer"]}
            geaendert = False
            for name, f in self.konfig["freigaben"].items():
                platte = platten.get(f["laufwerk"])
                ist = aktiv.get(name)
                try:
                    if platte is None:
                        if ist:
                            self.system.freigabe_weg(name, f["pfad"], False)
                        continue
                    pfad = platte["wurzel"] + f["ordner"]
                    rechte = {n: r for n, r in f["rechte"].items() if n in bekannt}
                    if pfad != f["pfad"]:
                        f["pfad"], geaendert = pfad, True
                    if not ist or ist["pfad"].rstrip("\\").lower() != pfad.rstrip("\\").lower() \
                            or ist["rechte"] != rechte:
                        self.system.ordner_anlegen(pfad)
                        self._setzen(name, pfad, rechte, platte)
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
            freigaben = []
            for name, f in sorted(self.konfig["freigaben"].items(), key=lambda x: x[0].lower()):
                platte = nach_id.get(f["laufwerk"])
                zustand = "aktiv" if name in aktiv and platte else "laufwerk_fehlt" if not platte else "fehler"
                freigaben.append({"name": name, **f, "zustand": zustand,
                                  "meldung": self.meldungen.get(name, "")})
            return {"laufwerke": platten, "freigaben": freigaben,
                    "benutzer": sorted(stand["benutzer"], key=lambda b: b["name"].lower()),
                    "sitzungen": stand["sitzungen"], "netze": stand["netze"]}
