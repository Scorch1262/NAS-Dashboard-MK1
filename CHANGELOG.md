# Changelog

## v4.2.0
- Läuft auf OpenWrt (GL.iNet Brume 2) über den Netzwerk-Core ab v2.2.5
- Behoben: Installation scheiterte unter Python 3.9 an `zeroconf`

## v4.1.0
- Ein Programm für beide Systeme: Windows-exe (GitHub Actions) wieder dabei, Linux läuft direkt

## v4.0.0
- Läuft auf Linux mit Samba, ohne Windows, ohne exe und ohne GitHub Actions
- Installation mit `sudo ./install.sh`, Start als systemd-Dienst
- USB-Laufwerke auf der Weboberfläche einbinden

## v3.0.0
- Echte SMB-Freigaben wie bei einem NAS, WebDAV entfernt
- Benutzer nur im Programm verwaltet, Systemkonten im Hintergrund
- Anzeige im Mac-Finder (Bonjour)
- Eigenes Logo, auch als iPad-Icon der Web-App

## v2.0.0
- Eigene Benutzerverwaltung, keine Windows-Konten und keine Adminrechte mehr
- Eigener Dateiserver (WebDAV) statt Windows-Freigaben (SMB)
- Nur noch einzelne Ordner freigebbar, mit Ordnerauswahl

## v1.0.0
- Erste Version
