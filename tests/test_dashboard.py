import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from nas.demo import Demo
from nas.fehler import NasFehler
from nas.kern import Nas, liegt_in
from nas.web import Server

DATEN = "5E6F7081"
WEB = Path(__file__).resolve().parent.parent / "web"


class Kern(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.system = Demo()
        self.nas = Nas(self.system, self.temp.name, "D:\\Tools\\NAS")
        self.nas.benutzer_neu("anna", "kennwort123")

    def neu(self, name, ordner, rechte=None, platte=DATEN):
        self.nas.freigabe_speichern(name, platte, ordner, rechte or {}, neu=True)

    def test_namen_und_kennwoerter(self):
        for name in ("", "a b", "x" * 21, "a\\b", "punkt."):
            with self.assertRaises(NasFehler):
                self.nas.benutzer_neu(name, "kennwort123")
        with self.assertRaises(NasFehler):
            self.nas.benutzer_neu("ben", "kurz")
        for name in ("a/b", "IPC$", "", "con"):
            with self.assertRaises(NasFehler):
                self.neu(name, "x")

    def test_verbotene_ordner(self):
        for ordner in ("..\\x", "a\\..\\b", "C:\\Windows", "Tools", "Tools\\NAS\\daten", "", "$RECYCLE.BIN"):
            with self.assertRaises(NasFehler, msg=ordner):
                self.neu("T", ordner)
        for ordner in ("", "Windows", "NASX"):
            with self.assertRaises(NasFehler, msg=ordner):
                self.neu("T", ordner, platte="1A2B3C4D")
        self.neu("T", "NAS\\ok", platte="1A2B3C4D")

    def test_keine_ueberschneidung(self):
        self.neu("A", "Daten\\Eins")
        for ordner in ("Daten", "daten\\eins\\unter"):
            with self.assertRaises(NasFehler):
                self.neu("B", ordner)
        self.neu("C", "Daten\\Einszwei")
        self.assertFalse(liegt_in("D:\\abc", "D:\\ab"))

    def test_nur_bekannte_benutzer_und_rechte(self):
        self.neu("A", "a", {"anna": "lesen", "fremd": "schreiben"})
        self.assertEqual(self.system.freigaben["A"]["rechte"], {"anna": "lesen"})
        self.nas.benutzer_weg("anna")
        self.assertEqual(self.nas.konfig["freigaben"]["A"]["rechte"], {})

    def test_laufwerk_wechselt_oder_fehlt(self):
        self.neu("A", "a", {"anna": "schreiben"})
        platte = self.system.platten[1]
        platte["wurzel"] = "G:\\"
        self.nas.abgleich()
        self.assertEqual(self.system.freigaben["A"]["pfad"], "G:\\a")
        self.system.platten.remove(platte)
        self.nas.abgleich()
        self.assertNotIn("A", self.system.freigaben)
        self.assertEqual(self.nas.uebersicht()["freigaben"][0]["zustand"], "laufwerk_fehlt")
        self.system.platten.append(platte)
        self.nas.abgleich()
        self.assertEqual(self.system.freigaben["A"]["rechte"], {"anna": "schreiben"})

    def test_speichern_und_laden(self):
        self.neu("A", "a")
        self.nas.admin_setzen("verwaltung1")
        roh = (Path(self.temp.name) / "config.json").read_text(encoding="utf-8")
        self.assertNotIn("verwaltung1", roh)
        self.assertNotIn("kennwort123", roh)
        self.assertIn("A", Nas(self.system, self.temp.name, "x").konfig["freigaben"])


class Web(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.server = Server(("127.0.0.1", 0), Nas(Demo(), temp.name, "x:\\y"), WEB)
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
        self.assertEqual(self.ruf("/api/daten"), 401)
        self.assertEqual(self.ruf("/api/benutzer/neu", {"name": "x", "kennwort": "kennwort123"}), 401)
        self.assertEqual(self.ruf("/api/einrichten", {"kennwort": "verwaltung1"}, kopf=False), 403)
        self.assertEqual(self.ruf("/api/einrichten", {"kennwort": "verwaltung1"}), 200)
        self.assertEqual(self.ruf("/api/daten"), 200)
        self.assertEqual(self.ruf("/api/einrichten", {"kennwort": "uebernahme1"}), 403)
        self.assertEqual(self.ruf("/api/abmelden", {}), 200)
        self.assertEqual(self.ruf("/api/daten"), 401)
        self.assertEqual(self.ruf("/../app.py"), 404)

    def test_sperre_nach_fehlversuchen(self):
        self.server.nas.admin_setzen("verwaltung1")
        for _ in range(5):
            self.assertEqual(self.ruf("/api/anmelden", {"kennwort": "falsch"}), 403)
        self.assertEqual(self.ruf("/api/anmelden", {"kennwort": "verwaltung1"}), 429)


if __name__ == "__main__":
    unittest.main()
