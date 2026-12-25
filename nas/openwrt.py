"""OpenWrt (z. B. GL.iNet Brume 2): wie Linux, aber mit BusyBox, UCI-Samba und Automount."""

import hashlib
import os
import shutil
import subprocess
from pathlib import Path

from .fehler import NasFehler
from .linux import DATEIKONTO, GRUPPE, Linux, lauf

VORLAGE = "/etc/samba/smb.conf.template"  # daraus erzeugt OpenWrt die smb.conf
DIENST = "/etc/init.d/samba4"
ORTE = ("/mnt/", "/media/", "/run/media/", "/tmp/mountd/", "/srv/", "/data/")
TYPEN = {"ext2", "ext3", "ext4", "vfat", "exfat", "ntfs", "ntfs3", "fuseblk", "btrfs", "xfs",
         "f2fs", "hfsplus"}
PAKETE = {"smbd": "samba4-server", "smbpasswd": "samba4-server", "pdbedit": "samba4-server",
          "smbcontrol": "samba4-admin", "useradd": "shadow-useradd",
          "groupadd": "shadow-groupadd", "userdel": "shadow-userdel"}


def openwrt():
    return os.path.exists("/etc/openwrt_release")


def klartext(s):
    for alt, neu in (("\\040", " "), ("\\011", "\t"), ("\\012", "\n"), ("\\134", "\\")):
        s = s.replace(alt, neu)
    return s


class OpenWrt(Linux):
    shell = "/bin/false"

    # ----- Laufwerke: nur eingehaengte Datenlaufwerke, nie das System -----
    def _angaben(self):
        """{Geraet: {UUID, LABEL, TYPE}} aus "block info"."""
        try:
            aus = subprocess.run(["block", "info"], capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            return {}
        ergebnis = {}
        for zeile in aus.splitlines():
            geraet, _, rest = zeile.partition(":")
            werte = {}
            for schluessel in ("UUID", "LABEL", "TYPE"):
                i = rest.find(f' {schluessel}="')
                if i >= 0:
                    werte[schluessel] = rest[i + len(schluessel) + 3:].split('"')[0]
            ergebnis[os.path.realpath(geraet)] = werte
        return ergebnis

    def _mounts(self):
        system = set()
        for p in ("/", "/overlay", "/rom", "/boot"):
            try:
                system.add(os.stat(p).st_dev)
            except OSError:
                pass
        gefunden = {}
        for zeile in Path("/proc/mounts").read_text(errors="replace").splitlines():
            teile = zeile.split()
            if len(teile) < 3:
                continue
            geraet, ort, art = klartext(teile[0]), klartext(teile[1]), teile[2]
            gefunden.pop(ort, None)  # spaeter Eingehaengtes verdeckt Frueheres
            if not geraet.startswith("/dev/") or art not in TYPEN or not (ort + "/").startswith(ORTE):
                continue
            try:
                if os.stat(ort).st_dev in system:
                    continue
            except OSError:
                continue
            gefunden[ort] = (geraet, ort, art)
        return list(gefunden.values())

    def laufwerke(self):
        angaben, ergebnis = self._angaben(), []
        for geraet, ort, art in self._mounts():
            g = angaben.get(os.path.realpath(geraet), {})
            try:
                platz = shutil.disk_usage(ort)
            except OSError:
                continue
            # Kennung wie bisher im Netzwerk-Core, damit vorhandene Freigaben bleiben
            kennung = hashlib.sha1((g.get("UUID") or f"{geraet} {art}").encode()).hexdigest()[:8].upper()
            ergebnis.append({
                "wurzel": ort.rstrip("/") + "/", "kurz": ort, "id": kennung,
                "name": g.get("LABEL") or os.path.basename(ort), "dateisystem": g.get("TYPE") or art,
                "art": "Datenträger", "gesamt": platz.total, "frei": platz.free, "system": False})
        return ergebnis

    def unbenutzt(self):
        return []  # das Einhaengen uebernimmt OpenWrt selbst

    # ----- Vorbereitung -----
    def _pruefe_programme(self):
        fehlt = sorted({paket for befehl, paket in PAKETE.items() if not shutil.which(befehl)})
        if fehlt:
            raise NasFehler("Es fehlen Pakete:  opkg update && opkg install " + " ".join(fehlt))

    def vorbereiten(self):
        self._pruefe_programme()
        self._gruppe_und_dateikonto()
        self._schreiben(self._freigaben())
        ziel = VORLAGE if os.path.isfile(VORLAGE) else None
        if self._include(ziel) and os.path.isfile(DIENST):
            lauf(DIENST, "enable", pruefen=False)
            lauf(DIENST, "restart", pruefen=False)
