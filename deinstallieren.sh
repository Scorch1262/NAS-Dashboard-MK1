#!/bin/sh
# Entfernt das Programm. Dateien auf den Laufwerken bleiben erhalten.
# Vorher Freigaben und Benutzer auf der Weboberflaeche loeschen.
[ "$(id -u)" = 0 ] || { echo "Bitte mit sudo starten."; exit 1; }
systemctl disable --now nas-dashboard 2>/dev/null
sed -i '/^# NAS-Dashboard-MK1$/d; /^include = \/etc\/samba\/nas-dashboard\.conf$/d' /etc/samba/smb.conf
rm -rf /opt/nas-dashboard /usr/local/sbin/nas-dashboard /etc/systemd/system/nas-dashboard.service \
  /etc/avahi/services/nas-smb.service /etc/samba/nas-dashboard.conf /etc/nas-dashboard
systemctl daemon-reload
systemctl restart smbd
echo "Entfernt."
