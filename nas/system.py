"""Zugriff auf Linux: Laufwerke, Samba-Konten und SMB-Freigaben.

Wie bei einem NAS-Geraet werden Benutzer nur im Programm verwaltet. Im
Hintergrund gehoert zu jedem ein Linux-Konto ohne Anmeldung, das nur fuer
Samba da ist. Kennwoerter gehen ausschliesslich ueber die Standardeingabe.
"""

import grp
import json
import os
import pwd
import shutil
import subprocess
from pathlib import Path

from .fehler import NasFehler

MARKE = "NAS-Dashboard-MK1"
GRUPPE = "nas-benutzer"      # alle NAS-Benutzer
DATEIKONTO = "nas-daten"     # diesem Konto gehoeren die Dateien der Freigaben
EINHAENGEN = "/srv/nas-laufwerke"
SMB_CONF = "/etc/samba/smb.conf"
NAS_CONF = "/etc/samba/nas-dashboard.conf"
POSIX = {"ext2", "ext3", "ext4", "xfs", "btrfs", "f2fs", "zfs"}
OHNE_XATTR = {"vfat", "exfat", "msdos"}
EINBINDBAR = POSIX | OHNE_XATTR | {"ntfs"}


def lauf(*befehl, eingabe=None, pruefen=True):
    try:
        p = subprocess.run(befehl, input=eingabe, capture_output=True, text=True, timeout=900,
                           errors="replace", env={**os.environ, "LC_ALL": "C.UTF-8"})
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise NasFehler(f"{befehl[0]} fehlgeschlagen: {exc}") from None
    if pruefen and p.returncode:
        zeilen = [z.strip() for z in (p.stderr + p.stdout).splitlines() if z.strip()]
        raise NasFehler(f"{befehl[0]}: {zeilen[-1] if zeilen else 'Fehler'}"[:300])
    return p


def abschnitt(name, f):
    """Ein Freigabe-Abschnitt der Samba-Konfiguration."""
    alle = sorted(f["rechte"])
    z = [f"[{name}]", f"   comment = {MARKE}", f"   path = {f['pfad']}", "   browseable = yes",
         "   guest ok = no", "   read only = yes", "   access based share enum = yes"]
    if not alle:
        z.append("   available = no")  # leeres "valid users" hiesse: jeder darf
    else:
        z.append("   valid users = " + " ".join(alle))
        z.append("   write list = " + " ".join(n for n in alle if f["rechte"][n] == "schreiben"))
    z += [f"   force user = {f['konto']}", "   create mask = 0660", "   force create mode = 0660",
          "   directory mask = 0770", "   force directory mode = 0770"]
    if f["dateisystem"] not in OHNE_XATTR:
        z += ["   vfs objects = fruit streams_xattr", "   fruit:metadata = stream",
              "   fruit:model = MacSamba"]
    return "\n".join(z) + "\n"


class Linux:
    demo = False

    def __init__(self, daten):
        self.stand = Path(daten) / "freigaben.json"

    def _freigaben(self):
        try:
            return json.loads(self.stand.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    # ----- Laufwerke -----
    def _geraete(self):
        p = lauf("lsblk", "-J", "-b", "-l", "-o", "PATH,TYPE,FSTYPE,UUID,LABEL,SIZE,RM,TRAN,MOUNTPOINT",
                 pruefen=False)
        try:
            return json.loads(p.stdout)["blockdevices"]
        except (ValueError, KeyError):
            return []

    def laufwerke(self):
        p = lauf("findmnt", "-J", "-l", "-o", "TARGET,SOURCE,FSTYPE,UUID,LABEL", pruefen=False)
        try:
            eintraege = json.loads(p.stdout)["filesystems"]
        except (ValueError, KeyError):
            return []
        geraete = {g["path"]: g for g in self._geraete()}
        ergebnis = {}
        for e in sorted(eintraege, key=lambda e: len(e["target"])):
            ziel, quelle = e["target"], (e.get("source") or "").split("[")[0]
            if not quelle.startswith("/dev/") or quelle.startswith("/dev/loop") \
                    or ziel.startswith(("/boot", "/snap", "/var/")) or not os.path.exists(quelle) \
                    or e.get("fstype") not in EINBINDBAR | {"fuseblk"}:
                continue
            g = geraete.get(os.path.realpath(quelle), {})
            kennung = e.get("uuid") or g.get("uuid") or quelle
            try:
                platz = shutil.disk_usage(ziel)
            except OSError:
                continue
            fs = g.get("fstype") or e.get("fstype") or ""
            ergebnis.setdefault(kennung, {
                "wurzel": ziel, "kurz": ziel, "id": kennung, "dateisystem": fs,
                "name": e.get("label") or g.get("label") or ("System" if ziel == "/" else "Datenträger"),
                "art": "USB" if g.get("tran") == "usb" or g.get("rm") else "Festplatte",
                "gesamt": platz.total, "frei": platz.free, "system": ziel == "/"})
        return list(ergebnis.values())

    def unbenutzt(self):
        """Angeschlossene, aber nicht eingebundene Datentraeger."""
        return [{"id": g["uuid"], "name": g.get("label") or "Datenträger", "geraet": g["path"],
                 "dateisystem": g["fstype"], "gesamt": int(g.get("size") or 0)}
                for g in self._geraete()
                if g.get("uuid") and g.get("fstype") in EINBINDBAR and not g.get("mountpoint")
                and g.get("type") in ("part", "disk")]

    def einbinden(self, kennung):
        g = next((g for g in self.unbenutzt() if g["id"] == kennung), None)
        if g is None:
            return
        ziel = os.path.join(EINHAENGEN, "".join(z for z in kennung if z.isalnum() or z == "-"))
        os.makedirs(ziel, exist_ok=True)
        optionen = "nosuid,nodev"
        if g["dateisystem"] not in POSIX:  # ohne Linux-Dateirechte: Besitzer beim Einbinden setzen
            k = pwd.getpwnam(DATEIKONTO)
            optionen += f",uid={k.pw_uid},gid={k.pw_gid},umask=007"
        lauf("mount", "-o", optionen, g["geraet"], ziel)

    def aufraeumen(self):
        """Haengengebliebene Einbindungen abgezogener Datentraeger loesen."""
        try:
            zeilen = Path("/proc/self/mounts").read_text().splitlines()
        except OSError:
            return
        for zeile in zeilen:
            quelle, ziel = zeile.split()[:2]
            if ziel.startswith(EINHAENGEN + "/") and not os.path.exists(quelle):
                lauf("umount", "-l", ziel, pruefen=False)

    # ----- Vorbereitung -----
    def vorbereiten(self):
        if not shutil.which("smbd"):
            raise NasFehler("Samba fehlt. Bitte zuerst  sudo ./install.sh  ausführen.")
        try:
            grp.getgrnam(GRUPPE)
        except KeyError:
            lauf("groupadd", "--system", GRUPPE)
        try:
            pwd.getpwnam(DATEIKONTO)
        except KeyError:
            lauf("useradd", "--system", "-M", "-U", "-s", "/usr/sbin/nologin", DATEIKONTO)
        self._schreiben(self._freigaben())
        conf = Path(SMB_CONF)
        inhalt = conf.read_text() if conf.is_file() else "[global]\n"
        zeile = f"include = {NAS_CONF}"
        if zeile not in inhalt:
            conf.write_text(inhalt.rstrip("\n") + f"\n\n# {MARKE}\n{zeile}\n")
            self._neu_laden()

    def _schreiben(self, freigaben):
        kopf = (f"# Von {MARKE} erzeugt - Aenderungen werden ueberschrieben\n[global]\n"
                "   server min protocol = SMB2\n   map to guest = never\n"
                "   multicast dns register = no\n\n[homes]\n   available = no\n\n")
        neu = Path(NAS_CONF + ".neu")
        neu.write_text(kopf + "\n".join(abschnitt(n, f) for n, f in sorted(freigaben.items())))
        neu.chmod(0o644)
        os.replace(neu, NAS_CONF)
        self.stand.write_text(json.dumps(freigaben, ensure_ascii=False), encoding="utf-8")

    def _neu_laden(self):
        lauf("smbcontrol", "all", "reload-config", pruefen=False)

    # ----- Stand -----
    def _konten(self):
        gid = grp.getgrnam(GRUPPE).gr_gid
        return [k.pw_name for k in pwd.getpwall() if k.pw_gid == gid]

    def _samba(self):
        """Name -> aktiv, fuer alle Konten in der Samba-Datenbank."""
        ergebnis = {}
        for zeile in lauf("pdbedit", "-L", "-w").stdout.splitlines():
            teile = zeile.split(":")
            if len(teile) > 4:
                ergebnis[teile[0]] = "D" not in teile[4]
        return ergebnis

    def _sitzungen(self):
        try:
            d = json.loads(lauf("smbstatus", "--json", pruefen=False).stdout)
        except ValueError:
            return []
        offen = {}
        for datei in d.get("open_files", {}).values():
            for o in datei.get("opens", {}).values():
                pid = str(o.get("server_id", {}).get("pid"))
                offen[pid] = offen.get(pid, 0) + 1
        ergebnis = []
        for s in d.get("sessions", {}).values():
            pid = str(s.get("server_id", {}).get("pid"))
            ergebnis.append({"benutzer": s.get("username", "?"), "rechner": s.get("remote_machine", "?"),
                             "dateien": offen.get(pid, 0), "pid": pid})
        return ergebnis

    def status(self):
        samba = self._samba()
        return {"benutzer": [{"name": n, "aktiv": samba[n]} for n in self._konten() if n in samba],
                "freigaben": [{"name": n, "pfad": f["pfad"], "rechte": f["rechte"]}
                              for n, f in self._freigaben().items()],
                "sitzungen": self._sitzungen()}

    # ----- Benutzer -----
    def _pruefe(self, name):
        if name not in self._konten():
            raise NasFehler(f"Kein Benutzer dieses NAS: {name}")

    def _trennen(self, name):
        for s in self._sitzungen():
            if s["benutzer"] == name:
                lauf("smbcontrol", s["pid"], "shutdown", pruefen=False)

    def benutzer_setzen(self, name, kennwort):
        try:
            pwd.getpwnam(name)
        except KeyError:
            lauf("useradd", "-M", "-N", "-g", GRUPPE, "-s", "/usr/sbin/nologin", name)
        else:
            if name not in self._konten():
                raise NasFehler(f"Der Name „{name}“ ist auf diesem System bereits vergeben.")
        lauf("smbpasswd", "-s", "-a", name, eingabe=f"{kennwort}\n{kennwort}\n")
        self._trennen(name)

    def benutzer_aktiv(self, name, aktiv):
        self._pruefe(name)
        lauf("smbpasswd", "-e" if aktiv else "-d", name)
        if not aktiv:
            self._trennen(name)

    def benutzer_weg(self, name):
        try:
            pwd.getpwnam(name)
        except KeyError:
            return
        self._pruefe(name)
        self._trennen(name)
        freigaben = self._freigaben()
        for f in freigaben.values():
            f["rechte"].pop(name, None)
        self._schreiben(freigaben)
        self._neu_laden()
        lauf("smbpasswd", "-x", name, pruefen=False)
        lauf("userdel", name)

    # ----- Freigaben -----
    def _dateirechte(self, pfad, dateisystem):
        """Gibt dem Dateikonto Zugriff; liefert das Konto, als das Samba arbeitet."""
        besitzer = os.stat(pfad).st_uid
        try:
            besitzer = pwd.getpwuid(besitzer).pw_name
        except KeyError:
            besitzer = "root"
        if dateisystem not in POSIX:
            return besitzer  # z. B. NTFS/exFAT: dort zaehlt der Besitzer der Einbindung
        regeln = f"u:{DATEIKONTO}:rwX,d:u:{DATEIKONTO}:rwX"
        if besitzer not in ("root", DATEIKONTO):
            regeln += f",d:u:{besitzer}:rwX"  # bisheriger Besitzer behaelt Zugriff
        lauf("setfacl", "-R", "-P", "-m", regeln, pfad)
        for eltern in Path(pfad).parents:  # nur durchgehen, nicht lesen
            if not eltern.stat().st_mode & 0o001:
                lauf("setfacl", "-m", f"u:{DATEIKONTO}:x", str(eltern))
        return DATEIKONTO

    def freigabe_setzen(self, name, pfad, lesen, schreiben, dateisystem):
        freigaben = self._freigaben()
        if name not in freigaben:
            vorhanden = lauf("testparm", "-s", SMB_CONF, pruefen=False).stdout.lower()
            if f"[{name.lower()}]" in vorhanden.splitlines():
                raise NasFehler(f"Eine fremde Freigabe heißt bereits „{name}“.")
        alt = freigaben.get(name)
        konto = alt["konto"] if alt and alt["pfad"] == pfad else self._dateirechte(pfad, dateisystem)
        freigaben[name] = {"pfad": pfad, "konto": konto, "dateisystem": dateisystem,
                           "rechte": {n: "lesen" for n in lesen} | {n: "schreiben" for n in schreiben}}
        self._schreiben(freigaben)
        self._neu_laden()
        lauf("smbcontrol", "all", "close-share", name, pruefen=False)  # neue Rechte sofort

    def freigabe_weg(self, name, pfad):
        freigaben = self._freigaben()
        f = freigaben.pop(name, None)
        if f is None:
            return
        self._schreiben(freigaben)
        self._neu_laden()
        lauf("smbcontrol", "all", "close-share", name, pruefen=False)
        if pfad and f["dateisystem"] in POSIX and os.path.isdir(pfad):
            lauf("setfacl", "-R", "-P", "-x", f"u:{DATEIKONTO},d:u:{DATEIKONTO}", pfad, pruefen=False)


class Nachbildung:
    """Linux aus normalen Ordnern nachgebildet - fuer Demo, Tests und Selbsttest."""

    demo = True
    GB = 1000 ** 3

    def __init__(self, basis):
        self.platten = []
        for ordner, kurz, name, kennung, fs, art, gesamt, frei, system in (
                ("s", "/", "System", "1a2b-system", "ext4", "Festplatte", 128, 90, True),
                ("d", "/srv/nas-laufwerke/daten", "Daten", "5e6f-daten", "ext4", "USB", 4000, 2650, False),
                ("e", "/media/usb-archiv", "USB-Archiv", "92a3-archiv", "exfat", "USB", 2000, 480, False)):
            wurzel = os.path.join(basis, ordner)
            os.makedirs(wurzel, exist_ok=True)
            self.platten.append({"wurzel": wurzel, "kurz": kurz, "name": name, "id": kennung,
                                 "dateisystem": fs, "art": art, "gesamt": gesamt * self.GB,
                                 "frei": frei * self.GB, "system": system})
        self.konten, self.freigaben, self.sitzungen = {}, {}, []
        self.neu = [{"id": "77aa-neu", "name": "Backup", "geraet": "/dev/sdc1",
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
                "sitzungen": list(self.sitzungen)}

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
