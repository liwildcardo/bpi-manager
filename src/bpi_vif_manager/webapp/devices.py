"""Persistent multi-router inventory with DPAPI-protected credentials.

The inventory lives in ``<tool folder>/data/devices.json`` as
``{"devices": [DeviceRecord, ...]}``. Passwords never reach disk in plaintext:
``add``/``update`` encrypt them through ``secrets.protect`` (Windows DPAPI,
bound to the current user) and ``password_of`` decrypts them on demand.
"""

from __future__ import annotations

import functools
import json
import math
import os
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, cast

from bpi_vif_manager.webapp import secrets
from bpi_vif_manager.webapp.jobs import UserError
from bpi_vif_manager.webapp.localfs import data_dir

_TEXT_FIELDS = ("id", "host", "username", "name", "password_cipher")


@functools.cache
def _path_lock(key: str) -> threading.Lock:
    """Return the process-wide lock shared by every store for ``key``."""
    return threading.Lock()


class DeviceStoreError(UserError):
    """Expected, user-facing device inventory failure."""


@dataclass
class DeviceRecord:
    """One managed router. ``password_cipher`` is a DPAPI token, never plaintext."""

    id: str
    host: str
    username: str
    name: str
    password_cipher: str
    created_at: float


def _normalize_host(host: str) -> str:
    normalized = host.strip()
    if not normalized:
        raise DeviceStoreError("device host must not be empty")
    return normalized


def _record_from_mapping(item: object) -> DeviceRecord:
    if not isinstance(item, dict):
        raise ValueError("device entry must be an object")
    entry = cast(dict[str, Any], item)
    for key in _TEXT_FIELDS:
        if not isinstance(entry.get(key), str):
            raise ValueError(f"device entry field {key!r} must be a string")
    created_at = entry.get("created_at")
    if isinstance(created_at, bool) or not isinstance(created_at, (int, float)):
        raise ValueError("device entry field 'created_at' must be a number")
    try:
        created_at_value = float(created_at)
    except OverflowError as exc:
        raise ValueError("device entry field 'created_at' is out of range") from exc
    if not math.isfinite(created_at_value):
        raise ValueError("device entry field 'created_at' must be finite")
    return DeviceRecord(
        id=entry["id"],
        host=entry["host"],
        username=entry["username"],
        name=entry["name"],
        password_cipher=entry["password_cipher"],
        created_at=created_at_value,
    )


class DeviceStore:
    """JSON-backed device inventory with atomic writes and per-path locking.

    Every operation reloads the file under a process-wide lock keyed by the
    resolved inventory path. ``DeviceStore`` instances and FastAPI worker
    threads in the same process therefore serialize their load-modify-save
    cycles and cannot silently overwrite each other's additions. Writes use a
    temporary file plus ``os.replace`` so readers only ever see complete JSON.
    Locking does not span processes; the application is single-instance.
    """

    def __init__(
        self,
        path: Path | None = None,
        *,
        encrypt: Callable[[str], str] = secrets.protect,
        decrypt: Callable[[str], str] = secrets.unprotect,
    ) -> None:
        self.path = Path(path) if path is not None else data_dir() / "devices.json"
        self._encrypt = encrypt
        self._decrypt = decrypt
        lock_key = os.path.normcase(str(self.path.resolve()))
        self._lock = _path_lock(lock_key)

    def list(self) -> list[DeviceRecord]:
        """Return every record ordered by ``created_at`` (oldest first)."""
        with self._lock:
            return sorted(self._load(), key=lambda record: record.created_at)

    def get(self, id: str) -> DeviceRecord | None:
        """Return the record with ``id``, or ``None`` when it does not exist."""
        with self._lock:
            return next((record for record in self._load() if record.id == id), None)

    def add(self, host: str, username: str, password: str, name: str = "") -> DeviceRecord:
        """Persist a new device; the password is encrypted before it touches disk."""
        clean_host = _normalize_host(host)
        with self._lock:
            records = self._load()
            if any(record.host.casefold() == clean_host.casefold() for record in records):
                raise DeviceStoreError(f"device host already exists: {clean_host}")
            record = DeviceRecord(
                id=uuid.uuid4().hex[:12],
                host=clean_host,
                username=username,
                name=name,
                password_cipher=self._encrypt(password),
                created_at=time.time(),
            )
            records.append(record)
            self._save(records)
        return record

    def update(
        self,
        id: str,
        *,
        host: str | None = None,
        username: str | None = None,
        password: str | None = None,
        name: str | None = None,
    ) -> DeviceRecord:
        """Apply the provided fields to an existing record; ``None`` means unchanged."""
        with self._lock:
            records = self._load()
            index = next((i for i, record in enumerate(records) if record.id == id), None)
            if index is None:
                raise DeviceStoreError(f"unknown device: {id}")
            updates: dict[str, Any] = {}
            if host is not None:
                clean_host = _normalize_host(host)
                clash = any(
                    i != index and record.host.casefold() == clean_host.casefold()
                    for i, record in enumerate(records)
                )
                if clash:
                    raise DeviceStoreError(f"device host already exists: {clean_host}")
                updates["host"] = clean_host
            if username is not None:
                updates["username"] = username
            if password is not None:
                updates["password_cipher"] = self._encrypt(password)
            if name is not None:
                updates["name"] = name
            updated = replace(records[index], **updates)
            records[index] = updated
            self._save(records)
        return updated

    def remove(self, id: str) -> None:
        """Delete a record; unknown ids raise ``DeviceStoreError``."""
        with self._lock:
            records = self._load()
            remaining = [record for record in records if record.id != id]
            if len(remaining) == len(records):
                raise DeviceStoreError(f"unknown device: {id}")
            self._save(remaining)

    def password_of(self, rec: DeviceRecord) -> str:
        """Decrypt and return the plaintext password for ``rec``."""
        return self._decrypt(rec.password_cipher)

    def _load(self) -> list[DeviceRecord]:
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return []
        except OSError as exc:
            raise DeviceStoreError(f"could not read device inventory: {self.path}") from exc
        try:
            payload: object = json.loads(raw.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("expected a JSON object")
            devices = payload.get("devices")
            if not isinstance(devices, list):
                raise ValueError("expected a 'devices' list")
            return [_record_from_mapping(entry) for entry in devices]
        except (UnicodeDecodeError, ValueError, TypeError, OverflowError, RecursionError) as exc:
            raise DeviceStoreError(f"device inventory is corrupt: {self.path}") from exc

    def _save(self, records: list[DeviceRecord]) -> None:
        payload = {"devices": [asdict(record) for record in records]}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            handle = tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                prefix=f".{self.path.name}.",
                suffix=".tmp",
                dir=self.path.parent,
                delete=False,
            )
        except (OSError, UnicodeError) as exc:
            raise DeviceStoreError(f"could not save device inventory: {self.path}") from exc
        temp_path = Path(handle.name)
        try:
            with handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_path, self.path)
        except (OSError, UnicodeError) as exc:
            raise DeviceStoreError(f"could not save device inventory: {self.path}") from exc
        finally:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
