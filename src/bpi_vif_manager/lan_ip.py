"""LAN IP change helpers: validation and reconnect probing (no Qt dependency)."""

from __future__ import annotations

import ipaddress
import time
from collections.abc import Callable

from bpi_vif_manager.ubus_client import UbusClient


class LanIpError(Exception):
    """Raised when the device cannot be reached at the new address in time."""


def format_lan_ipaddr(
    new_ip: str,
    current_ipaddr: str | list | None,
    netmask: str | None = None,
) -> str:
    """Build the lan ``ipaddr`` value for ``new_ip``, preserving the prefix.

    The device stores this option in CIDR form (`list ipaddr '192.168.1.1/24'`,
    as LuCI edits it); writing a bare IP drops the prefix and netifd ends up
    without a usable subnet. ``current_ipaddr`` may be the uci ``value`` shape:
    a CIDR string, a legacy bare address, or a list of those. Falls back to the
    legacy ``netmask`` option, then to /24.
    """
    value = ""
    if isinstance(current_ipaddr, list):
        value = str(current_ipaddr[0]) if current_ipaddr else ""
    elif current_ipaddr is not None:
        value = str(current_ipaddr)

    prefix = None
    if "/" in value:
        suffix = value.rsplit("/", 1)[1]
        if suffix.isdigit() and 0 <= int(suffix) <= 32:
            prefix = suffix
    if prefix is None and netmask:
        try:
            prefix = str(ipaddress.IPv4Network(f"0.0.0.0/{netmask}").prefixlen)
        except ValueError:
            prefix = None
    return f"{new_ip}/{prefix or '24'}"


def probe_login(
    host: str,
    username: str,
    password: str,
    *,
    timeout_s: float = 90.0,
    interval_s: float = 2.0,
    sleep: Callable[[float], None] = time.sleep,
    client_factory: Callable[[str], UbusClient] = UbusClient,
    should_abort: Callable[[], bool] | None = None,
) -> UbusClient:
    """Probe the device at ``host`` until a ubus login succeeds.

    Retries ``client_factory`` + ``login`` every ``interval_s`` seconds until
    ``timeout_s`` elapses, then raises LanIpError. Login cannot distinguish a
    wrong password from a connection failure, so both retry until timeout.
    Always attempts at least once before checking the deadline. When
    ``should_abort`` returns True, raises LanIpError immediately (checked
    before every attempt, so cancellation latency is bounded by one attempt).
    """
    deadline = time.monotonic() + timeout_s
    while True:
        if should_abort is not None and should_abort():
            raise LanIpError(f"Probing {host} aborted")
        try:
            client = client_factory(host)
            if client.login(username, password):
                return client
        except Exception:
            pass
        if time.monotonic() >= deadline:
            raise LanIpError(f"Device at {host} not reachable within {timeout_s:.0f}s")
        sleep(interval_s)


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
    if ip.is_unspecified or ip.is_loopback or ip.is_multicast or ip.is_link_local or ip.is_reserved:
        raise ValueError(f"Address is not usable as a LAN IP: {value}")
    if value == current_ip.strip():
        raise ValueError(f"New address is the same as the current one: {value}")
    return str(ip)
