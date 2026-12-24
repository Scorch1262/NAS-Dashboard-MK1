"""Laufwerke und Autostart. Braucht keine Administratorrechte."""

import ctypes
import os
import shutil
import sys

from .fehler import NasFehler

MARKE = "NAS-Dashboard-MK1"
LAUF = r"Software\Microsoft\Windows\CurrentVersion\Run"


class Windows:
    demo = False

    def laufwerke(self):
        k = ctypes.windll.kernel32
        k.SetErrorMode(1)  # keine Meldungsfenster bei leeren Laufwerken
        maske = k.GetLogicalDrives()
        system = os.environ.get("SystemDrive", "C:").upper()
        ergebnis = []
        for i in range(26):
            if not maske >> i & 1:
                continue
            buchstabe = f"{chr(65 + i)}:"
            wurzel = buchstabe + "\\"
            art = k.GetDriveTypeW(wurzel)
            if art not in (2, 3):  # nur Wechsel- und Festplatten
                continue
            name = ctypes.create_unicode_buffer(261)
            dateisystem = ctypes.create_unicode_buffer(261)
            seriennr = ctypes.c_uint32()
            if not k.GetVolumeInformationW(wurzel, name, 261, ctypes.byref(seriennr),
                                           None, None, dateisystem, 261):
                continue
            try:
                platz = shutil.disk_usage(wurzel)
            except OSError:
                continue
            ergebnis.append({
                "wurzel": wurzel, "kurz": buchstabe, "name": name.value or "Datenträger",
                "id": f"{seriennr.value:08X}", "dateisystem": dateisystem.value,
                "art": "Wechseldatenträger" if art == 2 else "Festplatte",
                "gesamt": platz.total, "frei": platz.free, "system": buchstabe == system})
        return ergebnis

    def kennung(self, wurzel):
        """Datentraeger-Kennung des Laufwerks, das gerade an dieser Stelle steckt."""
        seriennr = ctypes.c_uint32()
        if not ctypes.windll.kernel32.GetVolumeInformationW(
                wurzel, None, 0, ctypes.byref(seriennr), None, None, None, 0):
            return None
        return f"{seriennr.value:08X}"

    def autostart(self, setzen=None):
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, LAUF) as k:
            if setzen is True:
                if not getattr(sys, "frozen", False):
                    raise NasFehler("Autostart geht nur mit der fertigen exe.")
                winreg.SetValueEx(k, MARKE, 0, winreg.REG_SZ, f'"{sys.executable}" --kein-browser')
            elif setzen is False:
                try:
                    winreg.DeleteValue(k, MARKE)
                except FileNotFoundError:
                    pass
            try:
                winreg.QueryValueEx(k, MARKE)
                return True
            except FileNotFoundError:
                return False


class Nachbildung:
    """Laufwerke aus normalen Ordnern - fuer Demo, Tests und Selbsttest."""

    demo = True
    GB = 1000 ** 3

    def __init__(self, basis):
        self.platten = []
        for kurz, name, kennung, fs, art, gesamt, frei, system in (
                ("C:", "System", "1A2B3C4D", "NTFS", "Festplatte", 512, 210, True),
                ("D:", "Daten", "5E6F7081", "NTFS", "Festplatte", 4000, 2650, False),
                ("E:", "USB-Archiv", "92A3B4C5", "exFAT", "Wechseldatenträger", 2000, 480, False)):
            wurzel = os.path.join(basis, kurz[0]) + os.sep
            os.makedirs(wurzel, exist_ok=True)
            self.platten.append({"wurzel": wurzel, "kurz": kurz, "name": name, "id": kennung,
                                 "dateisystem": fs, "art": art, "gesamt": gesamt * self.GB,
                                 "frei": frei * self.GB, "system": system})
        self.auto = False

    def laufwerke(self):
        return [dict(p) for p in self.platten]

    def kennung(self, wurzel):
        return next((p["id"] for p in self.platten if p["wurzel"] == wurzel), None)

    def autostart(self, setzen=None):
        if setzen is not None:
            self.auto = setzen
        return self.auto
