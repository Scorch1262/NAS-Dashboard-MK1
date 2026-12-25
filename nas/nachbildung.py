"""Nachgebildetes System ohne Zugriff auf echte Konten oder Freigaben."""

import os


class Nachbildung:
    """Windows oder Linux aus normalen Ordnern nachgebildet - fuer Demo, Tests und Selbsttest."""

    demo = True
    GB = 1000 ** 3

    def __init__(self, basis, windows=None):
        self.windows = os.name == "nt" if windows is None else windows
        self.auto = False
        self.platten = []
        orte = (("s", "C:", "System", "1A2B3C4D", "NTFS", "Festplatte", 512, 210, True),
                ("d", "D:", "Daten", "5E6F7081", "NTFS", "Festplatte", 4000, 2650, False),
                ("e", "E:", "USB-Archiv", "92A3B4C5", "exFAT", "Wechseldatenträger", 2000, 480, False)
                ) if self.windows else (
                ("s", "/", "System", "1a2b-system", "ext4", "Festplatte", 128, 90, True),
                ("d", "/srv/nas-laufwerke/daten", "Daten", "5e6f-daten", "ext4", "USB", 4000, 2650, False),
                ("e", "/media/usb-archiv", "USB-Archiv", "92a3-archiv", "exfat", "USB", 2000, 480, False))
        for ordner, kurz, name, kennung, fs, art, gesamt, frei, system in orte:
            wurzel = os.path.join(basis, ordner)
            os.makedirs(wurzel, exist_ok=True)
            self.platten.append({"wurzel": wurzel, "kurz": kurz, "name": name, "id": kennung,
                                 "dateisystem": fs, "art": art, "gesamt": gesamt * self.GB,
                                 "frei": frei * self.GB, "system": system})
        self.konten, self.freigaben, self.sitzungen = {}, {}, []
        self.neu = [] if self.windows else [{"id": "77aa-neu", "name": "Backup", "geraet": "/dev/sdc1",
                     "dateisystem": "ntfs", "gesamt": 1000 * self.GB}]
        self.basis = basis

    def laufwerke(self):
        return [dict(p) for p in self.platten]

    def unbenutzt(self):
        return list(self.neu)

    def einbinden(self, kennung):
        for g in [g for g in self.neu if g["id"] == kennung]:
            wurzel = os.path.join(self.basis, "n")
            os.makedirs(wurzel, exist_ok=True)
            self.platten.append({**g, "wurzel": wurzel, "kurz": "/srv/nas-laufwerke/backup",
                                 "art": "USB", "frei": g["gesamt"], "system": False})
            self.neu.remove(g)

    def aufraeumen(self):
        pass

    def vorbereiten(self):
        pass

    def status(self):
        return {"benutzer": [{"name": n, "aktiv": a} for n, a in self.konten.items()],
                "freigaben": [{"name": n, **f} for n, f in self.freigaben.items()],
                "sitzungen": list(self.sitzungen),
                "netze": [{"name": "Heimnetz", "art": "Private"}] if self.windows else []}

    def benutzer_setzen(self, name, kennwort):
        self.konten.setdefault(name, True)

    def benutzer_aktiv(self, name, aktiv):
        self.konten[name] = aktiv

    def benutzer_weg(self, name):
        self.konten.pop(name, None)
        for f in self.freigaben.values():
            f["rechte"].pop(name, None)

    def freigabe_setzen(self, name, pfad, lesen, schreiben, dateisystem):
        rechte = {n: "lesen" for n in lesen} | {n: "schreiben" for n in schreiben}
        self.freigaben[name] = {"pfad": pfad, "rechte": rechte}

    def freigabe_weg(self, name, pfad):
        self.freigaben.pop(name, None)

    def netzwerk(self, port):
        pass

    def autostart(self, setzen=None):
        if setzen is not None:
            self.auto = setzen
        return self.auto
