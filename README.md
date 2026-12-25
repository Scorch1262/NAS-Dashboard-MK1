# NAS-Dashboard-MK1 (v3.0.0)

<img src="web/icon-192.png" width="96" alt="Logo">

Macht aus einem Windows-PC ein NAS mit echten SMB-Freigaben für Windows, Mac, iPad und iPhone. Benutzer und Ordner werden auf einer Webseite verwaltet.

![Übersicht](docs/uebersicht.png)
![Freigaben](docs/freigaben.png)
![Benutzer](docs/benutzer.png)

## Funktionen
- SMB-Freigaben einzelner Ordner (keine ganzen Laufwerke), mehrere Laufwerke
- Benutzer anlegen, sperren, löschen, Kennwort setzen; Rechte je Freigabe
- Erscheint im Windows-Explorer unter „Netzwerk“ und im Mac-Finder (Bonjour)
- Laufwerke werden an der Datenträger-Kennung erkannt
- Weboberfläche als Web-App mit eigenem Icon

## Einrichtung
1. Den entpackten Ordner nach `C:\Program Files\NAS-Dashboard-MK1` kopieren.
2. `NAS-Dashboard-MK1.exe` starten und die Administratorabfrage bestätigen.
3. Im Browser das Verwaltungskennwort festlegen (nur direkt an diesem PC).
4. **Einstellungen → Netzwerkzugriff einrichten**. Das Windows-Netzwerk muss auf „Privat“ stehen.
5. Unter **Benutzer** Konten anlegen, unter **Freigaben** Ordner freigeben.
6. Optional **Autostart** aktivieren.

## Verbinden
| Gerät | Weg |
|---|---|
| Windows | `\\PCNAME\Freigabe`, Benutzer `PCNAME\name` |
| Mac | Finder → Netzwerk, oder ⌘K → `smb://IP/Freigabe` |
| iPad/iPhone | Dateien → … → Mit Server verbinden → `smb://IP` |

## Als Web-App auf dem iPad
In Safari `http://IP-des-PCs:8120` öffnen → Teilen → **Zum Home-Bildschirm**.

## So funktioniert die Benutzerverwaltung
Wie bei NAS-Geräten verwaltest du Benutzer nur in der Weboberfläche. Das Programm legt dazu im Hintergrund lokale Windows-Konten an (Gruppe `NAS-Benutzer`, nicht auf dem Anmeldebildschirm). Es ändert nur diese Konten und nur selbst angelegte Freigaben. Ein Benutzername darf nicht schon als Windows-Konto existieren.

## Umstieg
- **Von v2.0.0:** neue exe in den Programmordner kopieren und den Ordner `daten` mitnehmen. Freigaben und Rechte bleiben, **jedes Benutzerkennwort muss einmal neu gesetzt werden**. Autostart neu aktivieren.
- **Von v1.0.0:** ebenso; die Benutzer werden übernommen. Freigaben ganzer Laufwerke werden entfernt.

## Sicherheit
- Nur im eigenen Netz verwenden, keine Portweiterleitung. Die Weboberfläche läuft über unverschlüsseltes HTTP.
- Freigaben und Konten bleiben nach dem Beenden bestehen. Zum Entfernen zuerst Freigaben und Benutzer auf der Webseite löschen.
- Verwaltungskennwort vergessen: `daten\config.json` mit Adminrechten öffnen, `"admin"` auf `""` setzen, neu starten.

## Optionen
`--port 8120` · `--host 127.0.0.1` · `--kein-browser` · `--demo`

## exe bauen
Inhalt dieser ZIP in ein GitHub-Repo legen und auf `main` pushen. Die fertige ZIP liegt unter **Actions → Lauf → Artifacts**. Ein Tag `v3.0.0` erzeugt zusätzlich ein Release. Am Ende läuft ein echter SMB-Test auf dem Build-Server.
