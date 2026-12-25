#!/bin/sh
# NAS-Dashboard-MK1 installieren oder aktualisieren (Debian, Ubuntu, Raspberry Pi OS)
set -e
[ "$(id -u)" = 0 ] || { echo "Bitte mit sudo starten: sudo ./install.sh"; exit 1; }
QUELLE=$(cd "$(dirname "$0")" && pwd)
ZIEL=/opt/nas-dashboard
export DEBIAN_FRONTEND=noninteractive

apt-get update
apt-get install -y python3 samba smbclient acl util-linux avahi-daemon ntfs-3g
# Mac-Unterstuetzung (bei manchen Versionen ein eigenes Paket)
apt-get install -y samba-vfs-modules || true
# Anzeige im Windows-Explorer (nicht auf jedem System verfuegbar)
apt-get install -y wsdd2 || apt-get install -y wsdd || echo "Hinweis: wsdd nicht verfuegbar."

mkdir -p "$ZIEL"
rm -rf "$ZIEL/nas" "$ZIEL/web"
cp -r "$QUELLE/app.py" "$QUELLE/nas" "$QUELLE/web" "$ZIEL/"
printf '#!/bin/sh\nexec python3 %s/app.py "$@"\n' "$ZIEL" > /usr/local/sbin/nas-dashboard
chmod 755 /usr/local/sbin/nas-dashboard

cp "$QUELLE/system/nas-dashboard.service" /etc/systemd/system/
mkdir -p /etc/avahi/services
cp "$QUELLE/system/nas-smb.service" /etc/avahi/services/

if ! grep -qs '"admin": "[0-9a-f]' /etc/nas-dashboard/config.json; then
  nas-dashboard --kennwort
fi

systemctl daemon-reload
systemctl enable --now smbd avahi-daemon
systemctl enable nas-dashboard
systemctl restart nas-dashboard
systemctl restart smbd

if command -v ufw >/dev/null && ufw status | grep -q "Status: active"; then
  NETZ=$(ip -o -4 route show scope link | awk 'NR==1{print $1}')
  for p in 445/tcp 8120/tcp 3702/udp 5353/udp 5357/tcp; do
    ufw allow from "$NETZ" to any port "${p%/*}" proto "${p#*/}"
  done
fi

echo
echo "Fertig. Weboberflaeche: http://$(hostname -I | awk '{print $1}'):8120"
