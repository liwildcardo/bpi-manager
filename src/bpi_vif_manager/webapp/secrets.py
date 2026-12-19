"""Windows DPAPI helpers for credentials stored at rest.

Protected values are encoded as ``"dpapi1:" + base64(DATA_BLOB)``. Windows
DPAPI derives the encryption key from the current user account, so the
inventory file alone is not enough to recover a password on another account
or machine.

Only the standard library is used (``ctypes`` + ``crypt32``/``kernel32``).
"""

from __future__ import annotations

import base64
import binascii
import ctypes
import functools
import sys
from typing import Any

_PREFIX = "dpapi1:"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01


class SecretsError(Exception):
    """Raised when a secret cannot be protected or unprotected."""


class _DataBlob(ctypes.Structure):
    """Win32 ``DATA_BLOB``: ``(DWORD cbData, POINTER(BYTE) pbData)``."""

    _fields_ = [
        ("cbData", ctypes.c_uint32),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


@functools.lru_cache(maxsize=1)
def _api() -> tuple[Any, Any, Any, Any]:
    """Configure ctypes signatures and return the Win32 entry points.

    Returns ``(CryptProtectData, CryptUnprotectData, LocalFree, GetLastError)``.
    """
    if sys.platform != "win32":
        raise SecretsError("Windows DPAPI is only available on Windows")
    try:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
    except (AttributeError, OSError) as exc:
        raise SecretsError("Windows DPAPI is unavailable") from exc

    crypt_protect = crypt32.CryptProtectData
    crypt_protect.argtypes = [
        ctypes.POINTER(_DataBlob),  # pDataIn
        ctypes.c_void_p,  # szDataDescr (optional)
        ctypes.POINTER(_DataBlob),  # pOptionalEntropy
        ctypes.c_void_p,  # pvReserved
        ctypes.c_void_p,  # pPromptStruct
        ctypes.c_uint32,  # dwFlags
        ctypes.POINTER(_DataBlob),  # pDataOut
    ]
    crypt_protect.restype = ctypes.c_int

    crypt_unprotect = crypt32.CryptUnprotectData
    crypt_unprotect.argtypes = [
        ctypes.POINTER(_DataBlob),  # pDataIn
        ctypes.POINTER(ctypes.c_void_p),  # ppszDataDescr (optional)
        ctypes.POINTER(_DataBlob),  # pOptionalEntropy
        ctypes.c_void_p,  # pvReserved
        ctypes.c_void_p,  # pPromptStruct
        ctypes.c_uint32,  # dwFlags
        ctypes.POINTER(_DataBlob),  # pDataOut
    ]
    crypt_unprotect.restype = ctypes.c_int

    local_free = kernel32.LocalFree
    local_free.argtypes = [ctypes.c_void_p]
    local_free.restype = ctypes.c_void_p

    get_last_error = kernel32.GetLastError
    get_last_error.argtypes = []
    get_last_error.restype = ctypes.c_uint32
    return crypt_protect, crypt_unprotect, local_free, get_last_error


def _input_blob(data: bytes) -> tuple[_DataBlob, Any]:
    """Build an input DATA_BLOB plus the backing buffer that keeps it alive."""
    buffer = ctypes.create_string_buffer(data)
    blob = _DataBlob()
    blob.cbData = len(data)
    blob.pbData = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))
    return blob, buffer


def _copy_output(local_free: Any, blob: _DataBlob) -> bytes:
    """Copy an output DATA_BLOB and release it with ``LocalFree``."""
    try:
        if not blob.cbData:
            return b""
        return ctypes.string_at(blob.pbData, blob.cbData)
    finally:
        if blob.pbData:
            local_free(ctypes.cast(blob.pbData, ctypes.c_void_p))


def protect(plain: str) -> str:
    """Encrypt ``plain`` with the current user's DPAPI key.

    Returns a ``"dpapi1:"``-prefixed token; no plaintext is written anywhere.
    """
    if not isinstance(plain, str):
        raise SecretsError("secret must be a string")
    try:
        raw = plain.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise SecretsError("secret is not valid UTF-8 text") from exc

    crypt_protect, _, local_free, get_last_error = _api()
    in_blob, _in_buffer = _input_blob(raw)
    out_blob = _DataBlob()
    ok = crypt_protect(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        error = ctypes.WinError(get_last_error())
        raise SecretsError(f"CryptProtectData failed: {error}") from error
    encrypted = _copy_output(local_free, out_blob)
    return _PREFIX + base64.b64encode(encrypted).decode("ascii")


def unprotect(token: str) -> str:
    """Decrypt a token returned by :func:`protect`."""
    if not isinstance(token, str) or not token.startswith(_PREFIX):
        raise SecretsError("unsupported secret token")
    payload = token[len(_PREFIX) :]
    if not payload:
        raise SecretsError("empty secret token")
    try:
        raw = base64.b64decode(payload.encode("ascii"), validate=True)
    except (binascii.Error, UnicodeEncodeError, ValueError) as exc:
        raise SecretsError("invalid secret token encoding") from exc
    if not raw:
        raise SecretsError("empty secret token")

    _, crypt_unprotect, local_free, get_last_error = _api()
    in_blob, _in_buffer = _input_blob(raw)
    out_blob = _DataBlob()
    ok = crypt_unprotect(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        error = ctypes.WinError(get_last_error())
        raise SecretsError(f"CryptUnprotectData failed: {error}") from error
    plain = _copy_output(local_free, out_blob)

    try:
        return plain.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SecretsError("decrypted secret is not valid UTF-8") from exc
