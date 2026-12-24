# NAS-Dashboard-MK1 (v2.0.0)

Stellt einzelne Ordner von angeschlossenen Laufwerken im Netzwerk bereit, mit eigener Benutzerverwaltung und Verwaltungswebseite. Keine Windows-Konten, keine Adminrechte.

![Übersicht](docs/uebersicht.png)
![Freigaben](docs/freigaben.png)
![Benutzer](docs/benutzer.png)

## Funktionen
- Nur einzelne Ordner freigeben (ganze Laufwerke und Systemordner sind gesperrt), Ordnerauswahl auf der Webseite
- Eigene Benutzer: anlegen, sperren, löschen, Kennwort setzen
- Rechte je Freigabe: kein Zugriff, nur lesen, lesen und schreiben
- Mehrere Laufwerke, Erkennung an der Datenträger-Kennung (auch bei neuem Laufwerksbuchstaben)
- Eingebauter Dateiserver (WebDAV, Port 8121), Verwaltung auf Port 8120

## Einrichtung
1. Ordner an einen Platz mit Schreibrecht entpacken, **nicht** nach `C:\Program Files`.
2. `NAS-Dashboard-MK1.exe` starten. Fragt die Firewall, für **private Netzwerke** zulassen.
3. Im Browser das Verwaltungskennwort festlegen (nur direkt an diesem PC).
4. Unter **Benutzer** Konten anlegen, unter **Freigaben** Ordner freigeben.
5. Optional **Autostart** aktivieren.

## Verbinden
Benutzername genau wie angelegt eingeben (Groß/Klein zählt, ohne PC-Namen davor).

| Gerät | Weg |
|---|---|
| Windows | Explorer → Dieser PC → Netzlaufwerk verbinden → `http://IP:8121/Freigabe` → „Verbindung mit anderen Anmeldeinformationen“ |
| Mac | Finder → Gehe zu → Mit Server verbinden → `http://IP:8121/Freigabe` |
| iPhone/iPad | Eine App mit WebDAV-Unterstützung nötig; die Dateien-App kann kein WebDAV |

### Grenzen des Windows-Explorers
- Ab Werk lädt Windows über WebDAV nur Dateien bis **50 MB** herunter. Anheben (höchstens 4 GB), als Administrator, auf jedem zugreifenden PC:
  ```
  reg add HKLM\SYSTEM\CurrentControlSet\Services\WebClient\Parameters /v FileSizeLimitInBytes /t REG_DWORD /d 0xffffffff /f
  net stop webclient & net start webclient
  ```
- Meldet Windows, der Netzwerkpfad sei nicht gefunden: einmalig `net start webclient`.
- Microsoft entwickelt den WebDAV-Client nicht mehr weiter. Für sehr große Dateien eignen sich Programme wie WinSCP.

## Umstieg von v1.0.0
Falls v1.0.0 schon lief: **vorher dort** alle Freigaben und Benutzer löschen und den Autostart abschalten (v1 hat Windows-Konten und Windows-Freigaben angelegt). v2 in einen neuen Ordner entpacken.

## Sicherheit
- Nur im eigenen Netz verwenden, keine Portweiterleitung. Die Übertragung ist unverschlüsselt (HTTP); Kennwörter gehen nicht im Klartext über das Netz (Digest), Dateiinhalte schon.
- `daten\config.json` enthält Kennwort-Prüfwerte, mit denen man sich am NAS anmelden könnte. Nicht weitergeben.
- Verwaltungskennwort vergessen: in `config.json` den Wert von `"admin"` auf `""` setzen und neu starten.

## Optionen
`--port 8120` · `--dateiport 8121` · `--host 127.0.0.1` · `--kein-browser` · `--demo`

## exe bauen
Inhalt dieser ZIP in ein GitHub-Repo legen und auf `main` pushen. Die fertige ZIP liegt unter **Actions → Lauf → Artifacts**. Ein Tag `v2.0.0` erzeugt zusätzlich ein Release.
