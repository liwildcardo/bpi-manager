"""LAN IP change helpers: validation and reconnect probing (no Qt dependency)."""

from __future__ import annotations

import ipaddress


def validate_lan_ip(new_ip: str, current_ip: str) -> str:
    """Validate a candidate LAN IP address.

    Returns the normalized (stripped) IPv4 string. Raises ValueError when the
    input is empty, not a valid IPv4 address, or identical to the current
    address.
    """
    value = new_ip.strip()
    if not value:
        raise ValueError("IP address is empty")
    try:
        ip = ipaddress.IPv4Address(value)
    except ipaddress.AddressValueError as e:
        raise ValueError(f"Invalid IPv4 address: {value}") from e
    if value == current_ip.strip():
        raise ValueError(f"New address is the same as the current one: {value}")
    return str(ip)
