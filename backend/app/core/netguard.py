"""Outbound-call safety: never let a configured URL point at the cloud metadata service or a link-local address."""
from __future__ import annotations

import ipaddress
import socket


class BlockedHost(Exception):
    pass


def guard_host(host: str) -> None:
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return                                        # unresolved here (e.g. VPN-only name): the call will report it
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            raise BlockedHost(f"{host} resolves to a link-local/metadata address and is not allowed")
