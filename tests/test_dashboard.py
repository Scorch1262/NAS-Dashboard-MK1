import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import app
from nas.fehler import NasFehler
from nas.kern import Nas
from nas.linux import abschnitt
from nas.nachbildung import Nachbildung
from nas.web import Server

DATEN, SYSTEM = "5e6f-daten", "1a2b-system"
WDATEN, WSYSTEM = "5E6F7081", "1A2B3C4D"
WEB = Path(__file__).resolve().parent.parent / "web"


class Basis(unittest.TestCase):
    windows = False

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = temp.name
        self.system = Nachbildung(temp.name, self.windows)
        self.nas = Nas(self.system, temp.name, os.path.join(temp.name, "programm"))


@unittest.skipIf(os.name == "nt", "Linux-Regeln werden unter Linux geprueft")
class KernLinux(Basis):
    def neu(self, name, ordner, rechte=None, platte=DATEN):
        self.nas.freigabe_speichern(name, platte, ordner, rechte or {}, neu=True)

    def test_keine_ganzen_laufwerke_und_systemordner(self):
        for platte, ordner in ((DATEN, ""), (DATEN, "/"), (DATEN, "a/../.."), (DATEN, "lost+found"),
                               (DATEN, "a%U"), (SYSTEM, "etc"), (SYSTEM, "srv"), (SYSTEM, "home/x"),
                               (SYSTEM, "home/x/.ssh"), (SYSTEM, "srv/nas-laufwerke/abc"), (SYSTEM, "root/x")):
            with self.assertRaises(NasFehler, msg=ordner):
                self.neu("T", ordner, platte=platte)
        self.neu("T", "home/x/Bilder", platte=SYSTEM)

    def test_verknuepfung_auf_laufwerk_wird_abgelehnt(self):
        wurzel = self.system.platten[1]["wurzel"]
        try:
            os.symlink(wurzel, os.path.join(wurzel, "alles"), target_is_directory=True)
        except OSError:
            self.skipTest("Verknuepfungen hier nicht moeglich")
        with self.assertRaises(NasFehler):
            self.neu("T", "alles")

    def test_keine_ueberschneidung(self):
        self.neu("A", "Daten/Eins")
        for ordner in ("Daten", "Daten/Eins/unter"):
            with self.assertRaises(NasFehler):
                self.neu("B", ordner)
        self.neu("C", "Daten/Einszwei")

    def test_eigene_benutzer(self):
        self.nas.benutzer_neu("anna", "kennwort123")
        for name, kennwort in (("Anna", "kennwort123"), ("a b", "kennwort123"), ("root", "kennwort123"),
                               ("ben", "kurz")):
            with self.assertRaises(NasFehler):
                self.nas.benutzer_neu(name, kennwort)
        self.neu("A", "a", {"anna": "lesen", "fremd": "schreiben"})
        self.assertEqual(self.system.freigaben["A"]["rechte"], {"anna": "lesen"})
        self.nas.benutzer_aktiv("anna", False)
        self.assertFalse(self.system.konten["anna"])
        self.nas.benutzer_weg("anna")
        self.assertEqual(self.nas.konfig["freigaben"]["A"]["rechte"], {})

    def test_laufwerk_abgezogen(self):
        self.neu("A", "a")
        platte = self.system.platten.pop(1)
        self.nas.abgleich()
        self.assertNotIn("A", self.system.freigaben)
        self.system.platten.append(platte)
        self.nas.abgleich()
        self.assertIn("A", self.system.freigaben)

    def test_einbinden_wird_gemerkt(self):
        self.nas.einbinden("77aa-neu")
        self.assertEqual(self.nas.konfig["einbinden"], ["77aa-neu"])
        self.assertEqual(self.system.unbenutzt(), [])

    def test_konfiguration_endet_im_global_abschnitt(self):
        import nas.linux as linux
        with tempfile.TemporaryDirectory() as t:
            alt, linux.NAS_CONF = linux.NAS_CONF, os.path.join(t, "nas.conf")
            try:
                linux.Linux(t)._schreiben({})
                self.assertTrue(Path(linux.NAS_CONF).read_text().endswith("[global]\n"))
            finally:
                linux.NAS_CONF = alt

    def test_samba_abschnitt_ohne_rechte_ist_gesperrt(self):
        f = {"pfad": "/srv/a", "rechte": {}, "konto": "nas-daten", "dateisystem": "ext4"}
        self.assertIn("available = no", abschnitt("A", f))
        f["rechte"] = {"anna": "lesen", "ben": "schreiben"}
        self.assertIn("valid users = anna ben\n", abschnitt("A", f))
        self.assertIn("write list = ben\n", abschnitt("A", f))


class KernWindows(Basis):
    windows = True

    def neu(self, name, ordner, rechte=None, platte=WDATEN):
        self.nas.freigabe_speichern(name, platte, ordner, rechte or {}, neu=True)

    def test_keine_ganzen_laufwerke_und_systemordner(self):
        for platte, ordner in ((WDATEN, ""), (WDATEN, "/"), (WDATEN, "\\"), (WDATEN, "a/../.."),
                               (WDATEN, "$RECYCLE.BIN"), (WSYSTEM, "Windows"), (WSYSTEM, "Users"),
                               (WSYSTEM, "Users/x"), (WSYSTEM, "Users/x/AppData/y")):
            with self.assertRaises(NasFehler, msg=ordner):
                self.neu("T", ordner, platte=platte)
        self.neu("T", "Users/x/Bilder", platte=WSYSTEM)

    def test_verknuepfung_auf_laufwerk_wird_abgelehnt(self):
        wurzel = self.system.platten[1]["wurzel"]
        try:
            os.symlink(wurzel, os.path.join(wurzel, "alles"), target_is_directory=True)
        except OSError:
            self.skipTest("Verknuepfungen hier nicht moeglich")
        with self.assertRaises(NasFehler):
            self.neu("T", "alles")

    def test_keine_ueberschneidung(self):
        self.neu("A", "Daten/Eins")
        for ordner in ("Daten", "daten/eins/unter"):
            with self.assertRaises(NasFehler):
                self.neu("B", ordner)
        self.neu("C", "Daten/Einszwei")

    def test_eigene_benutzer(self):
        self.nas.benutzer_neu("anna", "kennwort123")
        for name, kennwort in (("Anna", "kennwort123"), ("a b", "kennwort123"),
                               ("ben", "kurz")):
            with self.assertRaises(NasFehler):
                self.nas.benutzer_neu(name, kennwort)
        self.neu("A", "a", {"anna": "lesen", "fremd": "schreiben"})
        self.assertEqual(self.system.freigaben["A"]["rechte"], {"anna": "lesen"})
        self.nas.benutzer_aktiv("anna", False)
        self.assertFalse(self.system.konten["anna"])
        self.nas.benutzer_weg("anna")
        self.assertEqual(self.nas.konfig["freigaben"]["A"]["rechte"], {})

    def test_laufwerk_abgezogen(self):
        self.neu("A", "a")
        platte = self.system.platten.pop(1)
        self.nas.abgleich()
        self.assertNotIn("A", self.system.freigaben)
        self.system.platten.append(platte)
        self.nas.abgleich()
        self.assertIn("A", self.system.freigaben)

    def laden(self, inhalt):
        Path(self.temp, "config.json").write_text(json.dumps(inhalt), encoding="utf-8")
        return Nas(self.system, self.temp, os.path.join(self.temp, "programm"))

    def test_uebernahme_aus_version_2(self):
        nas = self.laden({"version": 2, "admin": "x:y", "benutzer": {"anna": {"digest": "abc", "aktiv": True}},
                          "freigaben": {"A": {"laufwerk": WDATEN, "ordner": "a", "rechte": {"anna": "lesen"}}}})
        os.makedirs(os.path.join(self.system.platten[1]["wurzel"], "a"))
        nas.abgleich()
        self.assertNotIn("digest", nas.konfig["benutzer"]["anna"])
        self.assertFalse(nas.uebersicht()["benutzer"][0]["konto"])
        self.assertEqual(self.system.freigaben["A"]["rechte"], {})
        nas.benutzer_kennwort("anna", "kennwort123")
        self.assertEqual(self.system.freigaben["A"]["rechte"], {"anna": "lesen"})

    def test_uebernahme_aus_version_1(self):
        self.system.konten["anna"] = True
        self.system.freigaben["Ganz"] = {"pfad": "D:", "rechte": {}}
        nas = self.laden({"admin": "x:y", "freigaben": {
            "Ganz": {"laufwerk": WDATEN, "ordner": "", "rechte": {}},
            "Ordner": {"laufwerk": WDATEN, "ordner": "NAS\\x", "rechte": {"anna": "lesen"}}}})
        os.makedirs(os.path.join(self.system.platten[1]["wurzel"], "NAS", "x"))
        nas.abgleich()
        self.assertEqual(list(self.system.freigaben), ["Ordner"])
        self.assertIn("anna", nas.konfig["benutzer"])


class Web(Basis):
    def setUp(self):
        super().setUp()
        self.server = Server(("127.0.0.1", 0), self.nas, WEB)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.cookie = ""

    def ruf(self, pfad, inhalt=None, kopf=True):
        kopfzeilen = {"Cookie": self.cookie}
        if kopf:
            kopfzeilen["X-NAS-Dashboard"] = "1"
        roh = None if inhalt is None else json.dumps(inhalt).encode()
        try:
            with urllib.request.urlopen(urllib.request.Request(
                    f"http://127.0.0.1:{self.server.server_address[1]}{pfad}", roh, kopfzeilen), timeout=20) as r:
                if r.headers.get("Set-Cookie"):
                    self.cookie = r.headers["Set-Cookie"].split(";")[0]
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    def test_zugriffsschutz(self):
        for pfad in ("/api/daten", f"/api/ordner?laufwerk={DATEN}"):
            self.assertEqual(self.ruf(pfad), 401)
        self.assertEqual(self.ruf("/api/einrichten", {"kennwort": "verwaltung1"}, kopf=False), 403)
        self.assertEqual(self.ruf("/api/einrichten", {"kennwort": "verwaltung1"}), 200)
        self.assertEqual(self.ruf("/api/daten"), 200)
        self.assertEqual(self.ruf(f"/api/ordner?laufwerk={DATEN}&pfad=.."), 400)
        self.assertEqual(self.ruf("/api/einrichten", {"kennwort": "uebernahme1"}), 403)
        self.assertEqual(self.ruf("/api/abmelden", {}), 200)
        self.assertEqual(self.ruf("/api/daten"), 401)

    def test_sperre_nach_fehlversuchen(self):
        self.nas.admin_setzen("verwaltung1")
        for _ in range(5):
            self.assertEqual(self.ruf("/api/anmelden", {"kennwort": "falsch"}), 403)
        self.assertEqual(self.ruf("/api/anmelden", {"kennwort": "verwaltung1"}), 429)


class FertigesProgramm(unittest.TestCase):
    def test_selbsttest(self):
        self.assertEqual(app.selbsttest(), 0)


if __name__ == "__main__":
    unittest.main()
