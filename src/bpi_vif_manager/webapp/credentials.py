"""Shared server-side validation for wireless client credentials."""

from __future__ import annotations

import re

PSK_MODES = frozenset({"psk", "psk2", "psk-mixed", "sae", "sae-mixed"})
WIRELESS_MODES = frozenset({"none", "wep", *PSK_MODES})


def validate_wireless_credentials(encryption: str, key: str) -> str | None:
    """Return an error code, or None when the offered mode/key combination is valid."""
    mode = str(encryption).split("+", 1)[0].strip().lower()
    if mode not in WIRELESS_MODES:
        return "invalid_vif_encryption"
    if mode == "none":
        return None if key == "" else "invalid_vif_open_key"
    if mode == "wep":
        simple_ascii = len(key) in (5, 13) and key.isascii() and not re.search(
            r"[\x00-\x1f\x7f\ud800-\udfff]", key
        )
        hexadecimal = bool(re.fullmatch(r"(?:[0-9a-fA-F]{10}|[0-9a-fA-F]{26})", key))
        return None if simple_ascii or hexadecimal else "invalid_vif_wep_key"
    valid_passphrase = not re.search(r"[\x00\r\n\ud800-\udfff]", key) and (
        8 <= len(key.encode("utf-8")) <= 63
    )
    if not valid_passphrase and not re.fullmatch(r"[a-fA-F0-9]{64}", key):
        return "invalid_vif_psk"
    return None
