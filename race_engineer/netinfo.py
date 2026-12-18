"""This PC's addresses on the local network, so the start-up message can say what to type on another PC."""
from __future__ import annotations

import ipaddress
import socket


def _route_address() -> str | None:
    """The address Windows would send from on the default route. A UDP connect sends no packet."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))          # TEST-NET-1: never routed anywhere real
            return s.getsockname()[0]
    except OSError:
        return None


def _host_addresses() -> list[str]:
    try:
        return [info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        return []


def usable(addresses) -> list[str]:
    """Keep addresses another device could reach: no loopback, no self-assigned 169.254.x, no duplicates.
    The first one given (the default route's) stays first; private network addresses come before others."""
    seen, keep = set(), []
    for text in addresses:
        try:
            ip = ipaddress.IPv4Address(text)
        except (ipaddress.AddressValueError, TypeError):
            continue
        if ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast or text in seen:
            continue
        seen.add(text)
        keep.append(ip)
    first = keep[:1]
    rest = sorted(keep[1:], key=lambda ip: not ip.is_private)
    return [str(ip) for ip in first + rest]


def lan_addresses() -> list[str]:
    return usable([_route_address(), *_host_addresses()])


def startup_lines(host: str, port: int, addresses: list[str], frozen: bool = False) -> list[str]:
    """What the console says about where to open the app."""
    lines = ["Race engineer is running.", f"  On this PC:       http://localhost:{port}",
             f"  Setup page:       http://localhost:{port}/setup   (voice, Claude key, updates, Stream Deck)"]
    if host == "127.0.0.1":
        lines.append("  Other PCs:        not allowed. Start with --lan to use another PC or tablet.")
        return lines
    if not addresses:
        lines.append(f"  From another PC:  http://<this PC's IP address>:{port}   (address not found: run ipconfig)")
        return lines
    main, *others = addresses
    lines.append(f"  From another PC:  http://{main}:{port}")
    lines.append(f"  Pit screen there: http://{main}:{port}/pit")
    for other in others:
        lines.append(f"  (also on          http://{other}:{port})")
    who = "this program" if frozen else "Python"
    lines.append(f"  If the other PC cannot connect, allow {who} through Windows Firewall for private networks.")
    return lines
