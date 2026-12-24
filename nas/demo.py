"""Nachgebildetes Windows fuer Demo und Tests. Aendert nichts am Rechner."""

from .fehler import NasFehler

GB = 1000 ** 3


class Demo:
    demo = True
    rechner, ip = "NAS-PC", "192.168.200.10"

    def __init__(self, beispiele=True):
        self.platten = [
            self._platte("C:\\", "System", "1A2B3C4D", "NTFS", "Festplatte", 512, 210, True),
            self._platte("D:\\", "Daten", "5E6F7081", "NTFS", "Festplatte", 4000, 2650),
            self._platte("E:\\", "USB-Archiv", "92A3B4C5", "exFAT", "Wechseldatenträger", 2000, 480),
        ]
        self.benutzer, self.freigaben, self.sitzungen = {}, {}, []
        self.auto = False
        self.ordner = set()

    @staticmethod
    def _platte(wurzel, name, kennung, fs, art, gesamt, frei, system=False):
        return {"wurzel": wurzel, "name": name, "id": kennung, "dateisystem": fs, "art": art,
                "gesamt": gesamt * GB, "frei": frei * GB, "system": system}

    def laufwerke(self):
        return [dict(p) for p in self.platten]

    def vorbereiten(self):
        pass

    def status(self):
        return {
            "benutzer": [{"name": n, "aktiv": a} for n, a in self.benutzer.items()],
            "freigaben": [{"name": n, **f} for n, f in self.freigaben.items()],
            "sitzungen": list(self.sitzungen),
            "netze": [{"name": "Heimnetz", "art": "Private"}],
        }

    def _pruefe(self, name):
        if name not in self.benutzer:
            raise NasFehler(f"Kein Benutzer dieses NAS: {name}")

    def benutzer_neu(self, name, kennwort):
        if name.lower() in (n.lower() for n in self.benutzer):
            raise NasFehler(f"Ein Windows-Konto '{name}' gibt es bereits.")
        self.benutzer[name] = True

    def benutzer_kennwort(self, name, kennwort):
        self._pruefe(name)

    def benutzer_aktiv(self, name, aktiv):
        self._pruefe(name)
        self.benutzer[name] = aktiv

    def benutzer_weg(self, name):
        self._pruefe(name)
        del self.benutzer[name]
        for f in self.freigaben.values():
            f["rechte"].pop(name, None)

    def freigabe_setzen(self, name, pfad, lesen, schreiben, ntfs):
        rechte = {n: "lesen" for n in lesen} | {n: "schreiben" for n in schreiben}
        self.freigaben[name] = {"pfad": pfad, "rechte": rechte}

    def freigabe_weg(self, name, pfad, ntfs):
        self.freigaben.pop(name, None)

    def netzwerk(self, port):
        pass

    def ordner_anlegen(self, pfad):
        self.ordner.add(pfad)

    def echter_pfad(self, pfad):
        return pfad

    def autostart(self, setzen=None):
        if setzen is not None:
            self.auto = setzen
        return self.auto

    def schuetzen(self, ordner):
        pass
