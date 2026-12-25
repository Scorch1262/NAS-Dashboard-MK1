"""Meldet das NAS per Bonjour an, damit es im Finder unter "Netzwerk" erscheint."""

import socket

from zeroconf import ServiceInfo, Zeroconf


class Bonjour:
    def __init__(self, name, ip, schnittstellen=None):
        self.ip = ip
        self.zc = Zeroconf(**({"interfaces": schnittstellen} if schnittstellen else {}))
        self.info = ServiceInfo("_smb._tcp.local.", f"{name}._smb._tcp.local.",
                                addresses=[socket.inet_aton(ip)], port=445, server=f"{name}.local.")
        self.zc.register_service(self.info, allow_name_change=True)

    def ende(self):
        self.zc.unregister_all_services()
        self.zc.close()
