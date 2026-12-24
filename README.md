# NAS-Dashboard-MK1 (v1.0.0)

Macht aus einem Windows-PC mit angeschlossenen Laufwerken ein NAS. Verwaltet wird über eine Webseite im Netzwerk.

![Übersicht](docs/uebersicht.png)
![Freigaben](docs/freigaben.png)
![Benutzer](docs/benutzer.png)

## Funktionen
- Mehrere Laufwerke (intern und USB), beliebig viele Freigaben
- Benutzer anlegen, sperren, löschen, Kennwort setzen
- Rechte je Freigabe und Benutzer: kein Zugriff, nur lesen, lesen und schreiben
- Laufwerke werden an ihrer Datenträger-Kennung erkannt: Ändert sich der Buchstabe, wandert die Freigabe mit. Wird ein Laufwerk abgezogen, verschwindet die Freigabe und kommt beim Anstecken wieder
- Anzeige der verbundenen Geräte

## Voraussetzungen
Windows 10/11 (64 Bit) und Administratorrechte. Die Dateifreigabe übernimmt der in Windows eingebaute SMB-Server.

## Einrichtung
1. Den entpackten Ordner nach `C:\Program Files\NAS-Dashboard-MK1` kopieren.
2. `NAS-Dashboard-MK1.exe` starten und die Administratorabfrage bestätigen.
3. Im Browser das Verwaltungskennwort festlegen (geht nur direkt an diesem PC).
4. **Einstellungen → Netzwerkzugriff einrichten**. Das Windows-Netzwerk muss auf „Privat“ stehen.
5. Unter **Benutzer** Konten anlegen, dann unter **Freigaben** Ordner freigeben.
6. Optional **Autostart** aktivieren.

Verwaltung von anderen Geräten: `http://<IP-des-PCs>:8120`

## Verbinden
| Gerät | Weg |
|---|---|
| Windows | Explorer → `\\PCNAME\Freigabe`, Anmeldung `PCNAME\benutzer` |
| Mac | Finder → Gehe zu → Mit Server verbinden → `smb://IP/Freigabe` |
| iPhone/iPad | Dateien → … → Mit Server verbinden → `smb://IP` |

## Gut zu wissen
- NAS-Benutzer sind **lokale Windows-Konten** in der Gruppe `NAS-Benutzer`, ohne Eintrag auf dem Anmeldebildschirm. Das Programm ändert nur Konten dieser Gruppe und nur Freigaben, die es selbst angelegt hat.
- Auf NTFS-Laufwerken bekommt die Gruppe `NAS-Benutzer` Dateirechte auf den freigegebenen Ordner. Wer lesen oder schreiben darf, regelt die Freigabe. Bei großen, vollen Laufwerken dauert das erste Anlegen länger.
- Auf dem Windows-Laufwerk sind nur Ordner unter `\NAS` freigebbar.
- Die Webseite nutzt unverschlüsseltes HTTP. Nur im eigenen Netz verwenden, nicht per Portweiterleitung ins Internet stellen.
- Freigaben und Konten bleiben nach dem Beenden bestehen. Zum Entfernen zuerst auf der Webseite Freigaben und Benutzer löschen und den Autostart abschalten.
- Verwaltungskennwort vergessen: `daten\config.json` mit Adminrechten öffnen, den Wert von `"admin"` auf `""` setzen, Programm neu starten.

## Optionen
`--port 8120` · `--host 127.0.0.1` (Verwaltung nur lokal) · `--kein-browser` · `--demo` (Beispieldaten, ändert nichts)

## exe bauen
Den Inhalt dieser ZIP in ein GitHub-Repo legen und auf `main` pushen. Die fertige ZIP liegt unter **Actions → Lauf → Artifacts**. Ein Tag `v1.0.0` erzeugt zusätzlich ein Release.
Der Ablauf führt am Ende einen echten Test auf dem Build-Server aus (Testkonten, Freigabe, Schreib- und Leserechte).
