from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit


def is_allowed(url: str, allow_private: bool = False) -> bool:
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not host:
        return False
    if allow_private:  # режим разработки: webhook-sink в docker-сети
        return True
    if parts.scheme != "https":
        return False
    if host == "localhost" or host.endswith((".local", ".internal", ".localhost")):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        # имя без точки это служебное имя docker-сети (core, postgres, rabbitmq)
        return "." in host
    return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified)
