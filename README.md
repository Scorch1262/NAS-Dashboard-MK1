# NAS-Dashboard-MK1 (v4.0.0)

<img src="web/icon-192.png" width="96" alt="Logo">

Macht aus einem Linux-Rechner ein NAS mit SMB-Freigaben für Windows, Mac, iPad und iPhone. Benutzer und Ordner werden auf einer Webseite verwaltet.

![Übersicht](docs/uebersicht.png)
![Freigaben](docs/freigaben.png)
![Benutzer](docs/benutzer.png)

## Voraussetzungen
Debian, Ubuntu oder Raspberry Pi OS mit systemd und Internet für die Installation. Windows, OpenWrt und andere Paketverwaltungen werden nicht unterstützt.

## Installieren
```sh
unzip NAS-Dashboard-MK1-v4.0.0.zip
cd NAS-Dashboard-MK1
sudo sh install.sh
```
Das Skript installiert Samba und die Zusatzpakete, fragt nach dem Verwaltungskennwort und startet den Dienst. Danach im Browser `http://IP-des-NAS:8120` öffnen.

## Einrichten
1. Unter **Übersicht** ein USB-Laufwerk **einbinden** (falls nicht schon eingebunden; es wird nichts formatiert).
2. Unter **Benutzer** Konten anlegen.
3. Unter **Freigaben** einen Ordner wählen und die Rechte vergeben.

Auf dem Systemlaufwerk sind nur Ordner unter `/srv`, `/mnt`, `/media`, `/data` und in Benutzerordnern unter `/home` erlaubt.

## Verbinden
| Gerät | Weg |
|---|---|
| Windows | `\\NASNAME\Freigabe` |
| Mac | Finder → Netzwerk, oder ⌘K → `smb://IP/Freigabe` |
| iPad/iPhone | Dateien → … → Mit Server verbinden → `smb://IP` |

Web-App auf dem iPad: Seite in Safari öffnen → Teilen → **Zum Home-Bildschirm**.

## Benutzer
Benutzer verwaltest du nur auf der Webseite. Im Hintergrund gehört zu jedem ein Linux-Konto ohne Anmeldemöglichkeit (Gruppe `nas-benutzer`), das nur für Samba da ist – so wie bei NAS-Geräten.

## Was am System geändert wird
- Eine `include`-Zeile in `/etc/samba/smb.conf`; Freigaben stehen in `/etc/samba/nas-dashboard.conf`
- Die Standard-Freigabe `[homes]` wird abgeschaltet, SMB1 ist gesperrt
- Freigegebene Ordner bekommen Dateirechte für das Konto `nas-daten`
- Daten des Programms: `/etc/nas-dashboard`

## Befehle
| Zweck | Befehl |
|---|---|
| Aktualisieren | neue ZIP entpacken, `sudo sh install.sh` |
| Kennwort neu setzen | `sudo nas-dashboard --kennwort` |
| Meldungen ansehen | `journalctl -u nas-dashboard` |
| Ansehen ohne Installation | `python3 app.py --demo` |
| SMB-Test | `sudo nas-dashboard --samba-test` |
| Entfernen | `sudo sh deinstallieren.sh` |

Nur im eigenen Netz verwenden, keine Portweiterleitung: Die Weboberfläche läuft über unverschlüsseltes HTTP.
