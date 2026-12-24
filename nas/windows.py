"""Zugriff auf Windows: Laufwerke, lokale Konten und SMB-Freigaben.

Alle Werte gehen als JSON ueber die Standardeingabe an PowerShell. Sie werden nie
in den Befehlstext eingesetzt und stehen nie in der Befehlszeile (Kennwoerter!).
"""

import base64
import ctypes
import json
import os
import shutil
import subprocess
import sys

from .fehler import NasFehler

GRUPPE = "NAS-Benutzer"
MARKE = "NAS-Dashboard-MK1"
KEIN_FENSTER = getattr(subprocess, "CREATE_NO_WINDOW", 0)

KOPF = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$d = [Console]::In.ReadToEnd() | ConvertFrom-Json
$gruppe = 'NAS-Benutzer'
$marke = 'NAS-Dashboard-MK1'
function Konto($n) { "$env:COMPUTERNAME\$n" }
function Verwaltet($n) {
  $g = Get-LocalGroupMember -Group $gruppe -ErrorAction SilentlyContinue
  [bool]($g | Where-Object { ($_.Name -split '\\')[-1] -ieq $n })
}
function Pruefe($n) { if (-not (Verwaltet $n)) { throw "Kein Benutzer dieses NAS: $n" } }
function Trennen($n) {
  Get-SmbSession -ErrorAction SilentlyContinue |
    Where-Object { ($_.ClientUserName -split '\\')[-1] -ieq $n } |
    Close-SmbSession -Force -ErrorAction SilentlyContinue
}
function Eigene($n) {
  $s = Get-SmbShare -Name $n -ErrorAction SilentlyContinue
  if ($s -and $s.Description -ne $marke) { throw "Eine fremde Freigabe heisst bereits '$n'." }
  $s
}
"""

SKRIPTE = {
    "vorbereiten": r"""
if (-not (Get-LocalGroup -Name $gruppe -ErrorAction SilentlyContinue)) {
  New-LocalGroup -Name $gruppe -Description 'Konten von NAS-Dashboard-MK1' | Out-Null
}
""",
    "status": r"""
$benutzer = @(Get-LocalGroupMember -Group $gruppe -ErrorAction SilentlyContinue | ForEach-Object {
  $u = Get-LocalUser -Name (($_.Name -split '\\')[-1]) -ErrorAction SilentlyContinue
  if ($u) { @{ name = $u.Name; aktiv = [bool]$u.Enabled } }
})
$freigaben = @(Get-SmbShare | Where-Object { $_.Description -eq $marke } | ForEach-Object {
  $rechte = @{}
  Get-SmbShareAccess -Name $_.Name | Where-Object { "$($_.AccessControlType)" -eq 'Allow' } | ForEach-Object {
    $teile = $_.AccountName -split '\\'
    if ($teile[0] -ieq $env:COMPUTERNAME) {
      $rechte[$teile[-1]] = if ("$($_.AccessRight)" -eq 'Read') { 'lesen' } else { 'schreiben' }
    }
  }
  @{ name = $_.Name; pfad = $_.Path; rechte = $rechte }
})
$sitzungen = @(Get-SmbSession -ErrorAction SilentlyContinue | ForEach-Object {
  @{ benutzer = ($_.ClientUserName -split '\\')[-1]; rechner = "$($_.ClientComputerName)"; dateien = [int]$_.NumOpens }
})
$netze = @(Get-NetConnectionProfile -ErrorAction SilentlyContinue | ForEach-Object {
  @{ name = $_.Name; art = "$($_.NetworkCategory)" }
})
@{ benutzer = $benutzer; freigaben = $freigaben; sitzungen = $sitzungen; netze = $netze } |
  ConvertTo-Json -Depth 5 -Compress
""",
    "benutzer_neu": r"""
if (Get-LocalUser -Name $d.name -ErrorAction SilentlyContinue) { throw "Ein Windows-Konto '$($d.name)' gibt es bereits." }
$pw = ConvertTo-SecureString $d.kennwort -AsPlainText -Force
New-LocalUser -Name $d.name -Password $pw -PasswordNeverExpires -Description 'NAS-Konto' | Out-Null
try {
  Add-LocalGroupMember -Group $gruppe -Member $d.name
} catch {
  Remove-LocalUser -Name $d.name
  throw
}
# Konto nicht auf dem Windows-Anmeldebildschirm anzeigen
$k = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon\SpecialAccounts\UserList'
if (-not (Test-Path $k)) { New-Item -Path $k -Force | Out-Null }
New-ItemProperty -Path $k -Name $d.name -Value 0 -PropertyType DWord -Force | Out-Null
""",
    "benutzer_kennwort": r"""
Pruefe $d.name
Set-LocalUser -Name $d.name -Password (ConvertTo-SecureString $d.kennwort -AsPlainText -Force)
Trennen $d.name
""",
    "benutzer_aktiv": r"""
Pruefe $d.name
if ($d.aktiv) { Enable-LocalUser -Name $d.name } else { Disable-LocalUser -Name $d.name; Trennen $d.name }
""",
    "benutzer_weg": r"""
Pruefe $d.name
Trennen $d.name
Get-SmbShare | Where-Object { $_.Description -eq $marke } | ForEach-Object {
  Revoke-SmbShareAccess -Name $_.Name -AccountName (Konto $d.name) -Force -ErrorAction SilentlyContinue | Out-Null
}
Remove-LocalUser -Name $d.name
$k = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon\SpecialAccounts\UserList'
Remove-ItemProperty -Path $k -Name $d.name -ErrorAction SilentlyContinue
""",
    "freigabe_setzen": r"""
$s = Eigene $d.name
$lesen = @($d.lesen | ForEach-Object { Konto $_ })
$schreiben = @($d.schreiben | ForEach-Object { Konto $_ })
if ($d.ntfs) {
  $aus = & icacls.exe $d.pfad /grant "$($gruppe):(OI)(CI)M" /Q 2>&1
  if ($LASTEXITCODE -ne 0) { throw "Dateirechte konnten nicht gesetzt werden: $aus" }
}
if ($s) { Remove-SmbShare -Name $d.name -Force }
$p = @{ Name = $d.name; Path = $d.pfad; Description = $marke; FolderEnumerationMode = 'AccessBased' }
if ($lesen.Count) { $p.ReadAccess = $lesen }
if ($schreiben.Count) { $p.ChangeAccess = $schreiben }
# Ohne jede Angabe wuerde Windows "Jeder: Lesen" vergeben - dann nur Administratoren.
if (-not ($lesen.Count + $schreiben.Count)) {
  $admins = (New-Object Security.Principal.SecurityIdentifier 'S-1-5-32-544').Translate([Security.Principal.NTAccount]).Value
  $p.FullAccess = $admins
}
New-SmbShare @p | Out-Null
""",
    "freigabe_weg": r"""
if (Eigene $d.name) { Remove-SmbShare -Name $d.name -Force }
if ($d.ntfs -and (Test-Path -LiteralPath $d.pfad)) { & icacls.exe $d.pfad /remove:g $gruppe /Q 2>&1 | Out-Null }
""",
    "netzwerk": r"""
Set-Service -Name LanmanServer -StartupType Automatic
Start-Service -Name LanmanServer
foreach ($n in 'fdPHost', 'FDResPub') {
  try { Set-Service -Name $n -StartupType Automatic; Start-Service -Name $n } catch {}
}
# Datei- und Druckerfreigabe nur fuer private Netze und Domaenen (sprachunabhaengige Gruppe)
Get-NetFirewallRule -Group '@FirewallAPI.dll,-28502' |
  Where-Object { "$($_.Profile)" -match 'Private|Domain' } | Enable-NetFirewallRule
Get-NetFirewallRule -DisplayName $marke -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName $marke -Direction Inbound -Protocol TCP -LocalPort ([int]$d.port) -Action Allow -Profile Private,Domain | Out-Null
""",
}


FUSS = r"""
} catch {
  [Console]::Error.WriteLine($_.Exception.Message)
  exit 1
}
exit 0
"""


def powershell(name, daten=None):
    skript = base64.b64encode((KOPF + "try {\n" + SKRIPTE[name] + FUSS).encode("utf-16-le")).decode()
    exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                       r"System32\WindowsPowerShell\v1.0\powershell.exe")
    try:
        p = subprocess.run(
            [exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", skript],
            input=json.dumps(daten or {}).encode("ascii"), capture_output=True,
            timeout=600, creationflags=KEIN_FENSTER)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise NasFehler(f"PowerShell-Aufruf fehlgeschlagen: {exc}") from None
    if p.returncode:
        raise NasFehler(fehlertext(p.stderr.decode("utf-8", "replace")))
    return p.stdout.decode("utf-8-sig", "replace").strip()


def fehlertext(roh):
    zeile = next((z.strip() for z in roh.splitlines() if z.strip()), "")
    return zeile[:300] or "Unbekannter Windows-Fehler."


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
                "wurzel": wurzel, "name": name.value or "Datenträger", "id": f"{seriennr.value:08X}",
                "dateisystem": dateisystem.value, "art": "Wechseldatenträger" if art == 2 else "Festplatte",
                "gesamt": platz.total, "frei": platz.free, "system": buchstabe == system})
        return ergebnis

    def vorbereiten(self):
        powershell("vorbereiten")

    def status(self):
        d = json.loads(powershell("status") or "{}")
        return {k: d.get(k) or [] for k in ("benutzer", "freigaben", "sitzungen", "netze")}

    def benutzer_neu(self, name, kennwort):
        powershell("benutzer_neu", {"name": name, "kennwort": kennwort})

    def benutzer_kennwort(self, name, kennwort):
        powershell("benutzer_kennwort", {"name": name, "kennwort": kennwort})

    def benutzer_aktiv(self, name, aktiv):
        powershell("benutzer_aktiv", {"name": name, "aktiv": aktiv})

    def benutzer_weg(self, name):
        powershell("benutzer_weg", {"name": name})

    def freigabe_setzen(self, name, pfad, lesen, schreiben, ntfs):
        powershell("freigabe_setzen", {"name": name, "pfad": pfad, "lesen": lesen,
                                       "schreiben": schreiben, "ntfs": ntfs})

    def freigabe_weg(self, name, pfad, ntfs):
        powershell("freigabe_weg", {"name": name, "pfad": pfad, "ntfs": ntfs})

    def netzwerk(self, port):
        powershell("netzwerk", {"port": port})

    def ordner_anlegen(self, pfad):
        os.makedirs(pfad, exist_ok=True)

    def echter_pfad(self, pfad):
        return os.path.realpath(pfad)

    def autostart(self, setzen=None):
        def aufruf(*a):
            return subprocess.run(["schtasks", *a], capture_output=True, creationflags=KEIN_FENSTER)
        if setzen is True:
            if not getattr(sys, "frozen", False):
                raise NasFehler("Autostart geht nur mit der fertigen exe.")
            p = aufruf("/Create", "/F", "/TN", MARKE, "/SC", "ONLOGON", "/RL", "HIGHEST",
                       "/TR", f'"{sys.executable}" --kein-browser')
            if p.returncode:
                raise NasFehler("Autostart konnte nicht eingerichtet werden.")
        elif setzen is False:
            aufruf("/Delete", "/F", "/TN", MARKE)
        return aufruf("/Query", "/TN", MARKE).returncode == 0

    def schuetzen(self, ordner):
        """Konfiguration nur fuer Administratoren und System (sprachunabhaengige SIDs)."""
        subprocess.run(["icacls", str(ordner), "/inheritance:r", "/grant:r",
                        "*S-1-5-32-544:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F", "/Q"],
                       capture_output=True, creationflags=KEIN_FENSTER)
