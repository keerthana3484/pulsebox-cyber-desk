import socket
import logging
from typing import Optional
from zeroconf import Zeroconf, ServiceInfo

logger = logging.getLogger(__name__)

class MDNSAdvertiser:
    """Advertises pulsebox.local on the LAN using Zeroconf."""
    def __init__(self, name: str = "pulsebox", port: int = 5000):
        self.name = name
        self.port = port
        self.zeroconf: Optional[Zeroconf] = None
        self.service_info: Optional[ServiceInfo] = None
        self._is_running = False

    def _get_local_ip(self) -> str:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
        except Exception:
            ip = "127.0.0.1"
        finally:
            s.close()
        return ip

    def start(self) -> bool:
        if self._is_running:
            return True
        try:
            ip = self._get_local_ip()
            service_type = "_http._tcp.local."
            service_name = f"{self.name}.{service_type}"
            server_host = f"{self.name}.local."

            self.service_info = ServiceInfo(
                service_type,
                service_name,
                addresses=[socket.inet_aton(ip)],
                port=self.port,
                properties={"service": "pulsebox-backend", "version": "1.0"},
                server=server_host,
            )

            self.zeroconf = Zeroconf()
            self.zeroconf.register_service(self.service_info)
            self._is_running = True
            logger.info(f"[mDNS] Successfully advertising {server_host} ({ip}:{self.port})")
            return True
        except Exception as e:
            logger.warning(f"[mDNS] Could not register mDNS service ({e}). Continuing without mDNS.")
            return False

    def stop(self) -> None:
        if not self._is_running:
            return
        try:
            if self.zeroconf and self.service_info:
                self.zeroconf.unregister_service(self.service_info)
                self.zeroconf.close()
            logger.info("[mDNS] Service unregistered.")
        except Exception as e:
            logger.warning(f"[mDNS] Error stopping mDNS service: {e}")
        finally:
            self._is_running = False
