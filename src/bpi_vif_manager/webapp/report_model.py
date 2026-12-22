"""Structured client identities and business attempts used by monitoring reports."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

TERMINAL_BUSINESS_STATUSES = frozenset({"success", "failed", "stopped"})


def normalize_mac(value: object) -> str:
    """Return a lower-case, colon-separated MAC, or an empty unknown identity."""
    text = str(value or "").strip().lower()
    compact = re.sub(r"[:.\-\s]", "", text)
    if re.fullmatch(r"[0-9a-f]{12}", compact):
        return ":".join(compact[index : index + 2] for index in range(0, 12, 2))
    return ""


def normalize_target_host(value: object) -> str:
    """Keep only the normalized hostname, never credentials, path, or query."""
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        parsed = urlsplit(text if "://" in text or text.startswith("//") else "//" + text)
        host = parsed.hostname
    except ValueError:
        return ""
    return (host or "").rstrip(".").lower()


def _optional_finite(value: object, field_name: str) -> float | None:
    if value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be a finite number") from exc
    if not math.isfinite(result):
        raise ValueError(f"{field_name} must be a finite number")
    return result


def _optional_int(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True, slots=True)
class ClientIdentity:
    """The stable on-device identity of one configured virtual client."""

    index: int
    mac: str
    radio: str = ""
    ssid: str = ""
    bssid: str = ""
    vlan_id: int | None = None

    def __post_init__(self) -> None:
        try:
            index = int(self.index) if not isinstance(self.index, bool) else -1
        except (TypeError, ValueError):
            index = -1
        object.__setattr__(self, "index", index)
        object.__setattr__(self, "mac", normalize_mac(self.mac))
        object.__setattr__(self, "radio", str(self.radio or "").strip())
        object.__setattr__(self, "ssid", str(self.ssid or ""))
        object.__setattr__(self, "bssid", normalize_mac(self.bssid))
        object.__setattr__(self, "vlan_id", _optional_int(self.vlan_id))

    @property
    def is_complete(self) -> bool:
        return self.index >= 0 and bool(self.mac)


@dataclass
class ConfiguredInventory:
    """Known configured identities and whether the remote inventory is complete."""

    identities: list[ClientIdentity] = field(default_factory=list)
    complete: bool = False
    confirmed_indices: frozenset[int] | None = None

    def __post_init__(self) -> None:
        self.identities = list(self.identities)
        self.complete = bool(self.complete)
        if self.confirmed_indices is not None:
            self.confirmed_indices = frozenset(int(index) for index in self.confirmed_indices)


@dataclass(frozen=True, slots=True)
class BusinessAttempt:
    """One structured per-client business attempt and its latest observation."""

    attempt_id: str
    run_id: str
    device_id: str
    client_type: str
    index: int
    mac: str
    queued_at: float
    observed_at: float
    status: str
    mount_id: str | None = None
    business_type: str = "download"
    target_host: str = ""
    rate_mbps: float | None = None
    started_at: float | None = None
    finished_at: float | None = None
    exit_code: int | None = None
    rx_bytes_delta: int | None = None

    def __post_init__(self) -> None:
        attempt_id = str(self.attempt_id or "").strip()
        run_id = str(self.run_id or "").strip()
        if not attempt_id or not run_id:
            raise ValueError("business attempts require attempt_id and run_id")
        queued_at = _optional_finite(self.queued_at, "queued_at")
        observed_at = _optional_finite(self.observed_at, "observed_at")
        assert queued_at is not None and observed_at is not None
        try:
            index = int(self.index) if not isinstance(self.index, bool) else -1
        except (TypeError, ValueError):
            index = -1
        rate = _optional_finite(self.rate_mbps, "rate_mbps")
        if rate is not None and rate < 0:
            rate = None
        rx_delta = _optional_int(self.rx_bytes_delta)
        if rx_delta is not None and rx_delta < 0:
            rx_delta = None
        object.__setattr__(self, "attempt_id", attempt_id)
        object.__setattr__(self, "run_id", run_id)
        object.__setattr__(self, "device_id", str(self.device_id or ""))
        object.__setattr__(self, "client_type", str(self.client_type or "").strip().lower())
        object.__setattr__(self, "index", index)
        object.__setattr__(self, "mac", normalize_mac(self.mac))
        object.__setattr__(self, "queued_at", queued_at)
        object.__setattr__(self, "observed_at", observed_at)
        object.__setattr__(self, "status", str(self.status or "unknown").strip().lower())
        mount_id = str(self.mount_id or "").strip()
        object.__setattr__(self, "mount_id", mount_id or None)
        object.__setattr__(self, "business_type", str(self.business_type or "download").strip())
        object.__setattr__(self, "target_host", normalize_target_host(self.target_host))
        object.__setattr__(self, "rate_mbps", rate)
        object.__setattr__(self, "started_at", _optional_finite(self.started_at, "started_at"))
        object.__setattr__(self, "finished_at", _optional_finite(self.finished_at, "finished_at"))
        object.__setattr__(self, "exit_code", _optional_int(self.exit_code))
        object.__setattr__(self, "rx_bytes_delta", rx_delta)
