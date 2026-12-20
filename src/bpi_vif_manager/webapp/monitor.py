"""Monitor sampling: SQLite store and the background sampler thread.

Storage lives on the controlling PC (stdlib ``sqlite3``)::

    samples      original per-client rows, kept for 7 days (default 5 s cadence)
    samples_1m   60 s rollups, kept for 30 days
    events       persisted ``log`` events (ts, device_id, level, text), for
                 event-log exports that must survive restarts
    meta         key/value settings (e.g. the ``monitor_config`` JSON)

Design notes
------------
* ``samples_1m`` is kept in sync by :meth:`MonitorStore.insert` (every insert
  re-aggregates the minute buckets it touched) *and* by
  :meth:`MonitorStore.prune` for raw rows that were never rolled up. That keeps
  ``query(bucket_s >= 60)`` usable for the whole 30-day window instead of only
  for data older than the 7-day raw retention.
* ``prune`` aggregates whole 60 s buckets that contain expired rows (a boundary
  bucket is never half-rolled) but deletes only rows older than the cutoff, and
  rolls up with ``INSERT OR IGNORE`` so an already-complete bucket is never
  replaced by a partial re-aggregation on a later prune.
* Probe failures or missing probe readings only null the probe columns; the
  cached client ``state`` (online/offline/disconnect) is copied verbatim.
* A single SQLite connection guarded by an RLock is shared by the sampler
  thread and API request threads (WAL mode, ``check_same_thread=False``).
* ``MonitorSampler.run`` prunes retention at startup and then at most once per
  hour (``prune_interval_s``), so the 7/30-day retention is enforced without a
  separate scheduler thread.
* ``events`` rows are written by :meth:`MonitorStore.insert_event`, wired as
  the :class:`~bpi_vif_manager.webapp.events.EventBus` ``log_sink`` when the
  monitor is attached. The in-memory 500-entry ring remains for SSE replay.
* Sampling probes one device per worker (at most ``SAMPLER_MAX_WORKERS``
  devices concurrently) and each device's clients are probed in parallel by
  the remote batch script. Devices are committed (inserted + published) as
  soon as their own worker finishes instead of behind a round-wide barrier;
  a round waits at most ``min(0.95 * interval_s, SAMPLER_ROUND_WAIT_CAP_S)``
  for slow workers, which then finish in the background (their late rows are
  committed by the worker) while the next round skips that in-flight device.
  The run loop schedules the next round from the round start
  (``max(0, interval_s - elapsed)``).
"""

from __future__ import annotations

import logging
import math
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from bpi_vif_manager.webapp import probes
from bpi_vif_manager.webapp.localfs import data_dir
from bpi_vif_manager.webapp.probes import ProbeTargets

logger = logging.getLogger(__name__)

SAMPLE_COLUMNS = (
    "ts",
    "device_id",
    "device_host",
    "device_name",
    "client_type",
    "index",
    "iface",
    "mac",
    "state",
    "tx_rate",
    "rx_rate",
    "rssi",
    "ip",
    "ping_dut_rtt",
    "ping_dut_loss",
    "ping_wan_rtt",
    "ping_wan_loss",
    "dns_ok",
    "dns_ms",
    "http_code",
    "http_ms",
    "rx_bps",
    "tx_bps",
    "rx_bytes",
    "tx_bytes",
)

DEFAULT_DB_NAME = "monitor.sqlite"
RAW_RETENTION_S = 7 * 86400.0
ROLLUP_RETENTION_S = 30 * 86400.0
ROLLUP_BUCKET_S = 60.0
DEFAULT_BUCKET_S = 5.0
DEFAULT_PRUNE_INTERVAL_S = 3600.0
# At most this many devices are sampled concurrently in one round.
SAMPLER_MAX_WORKERS = 4
# Upper bound on how long one sampling round waits for slow device workers.
# Workers are daemon threads: a timed-out device finishes in the background
# (its late rows are still written) while healthy devices/next rounds proceed.
SAMPLER_ROUND_WAIT_CAP_S = 8.0
# Smallest wait budget: tiny intervals must still let a fast worker finish.
SAMPLER_ROUND_WAIT_FLOOR_S = 0.25
# Per-device build-failure warnings are rate-limited to one per this interval.
SAMPLER_FAILURE_WARN_INTERVAL_S = 60.0
# Rows fetched per chunk while streaming an export (a private read-only
# connection is used so a long export never blocks the sampler's writes).
EXPORT_CHUNK_SIZE = 500
# Upper bound for one Event.wait() slice: long intervals are waited in chunks
# because Event.wait() raises OverflowError past the platform time limit.
_WAIT_SLICE_S = 3600.0

_COLUMN_DEFS = (
    ("ts", "REAL NOT NULL"),
    ("device_id", "TEXT NOT NULL"),
    ("device_host", "TEXT NOT NULL DEFAULT ''"),
    ("device_name", "TEXT NOT NULL DEFAULT ''"),
    ("client_type", "TEXT NOT NULL"),
    ("index", "INTEGER NOT NULL"),
    ("iface", "TEXT NOT NULL DEFAULT ''"),
    ("mac", "TEXT NOT NULL DEFAULT ''"),
    ("state", "TEXT NOT NULL DEFAULT ''"),
    ("tx_rate", "REAL"),
    ("rx_rate", "REAL"),
    ("rssi", "REAL"),
    ("ip", "TEXT NOT NULL DEFAULT ''"),
    ("ping_dut_rtt", "REAL"),
    ("ping_dut_loss", "REAL"),
    ("ping_wan_rtt", "REAL"),
    ("ping_wan_loss", "REAL"),
    ("dns_ok", "INTEGER"),
    ("dns_ms", "REAL"),
    ("http_code", "INTEGER"),
    ("http_ms", "REAL"),
    ("rx_bps", "REAL"),
    ("tx_bps", "REAL"),
    ("rx_bytes", "INTEGER"),
    ("tx_bytes", "INTEGER"),
)
assert tuple(name for name, _ in _COLUMN_DEFS) == SAMPLE_COLUMNS

_COLS_SQL = ", ".join(f'"{name}"' for name in SAMPLE_COLUMNS)
_COLUMNS_DDL = ", ".join(f'"{name}" {kind}' for name, kind in _COLUMN_DEFS)
_INSERT_SQL = f"INSERT INTO samples ({_COLS_SQL}) VALUES ({', '.join('?' for _ in SAMPLE_COLUMNS)})"

_TEXT_COLUMNS = ("device_host", "device_name", "iface", "mac", "state", "ip")
_INT_COLUMNS = ("index", "rssi", "http_code", "rx_bytes", "tx_bytes")
_FLOAT_COLUMNS = (
    "ts",
    "tx_rate",
    "rx_rate",
    "ping_dut_rtt",
    "ping_dut_loss",
    "ping_wan_rtt",
    "ping_wan_loss",
    "dns_ms",
    "http_ms",
    "rx_bps",
    "tx_bps",
)

# One minute rollup. Attributes pick a deterministic representative: the worst
# state seen in the minute, "any success" for dns_ok, highest HTTP code, and
# the last/max counter for cumulative bytes; metrics are means over the bucket.
_ROLLUP_SELECT = (
    'SELECT CAST("ts" / 60 AS INTEGER) * 60.0 AS "ts", '
    '"device_id", '
    'MAX("device_host") AS "device_host", '
    'MAX("device_name") AS "device_name", '
    '"client_type", '
    '"index", '
    'MAX("iface") AS "iface", '
    'MAX("mac") AS "mac", '
    'MIN("state") AS "state", '
    'AVG("tx_rate") AS "tx_rate", '
    'AVG("rx_rate") AS "rx_rate", '
    'AVG("rssi") AS "rssi", '
    'MAX("ip") AS "ip", '
    'AVG("ping_dut_rtt") AS "ping_dut_rtt", '
    'AVG("ping_dut_loss") AS "ping_dut_loss", '
    'AVG("ping_wan_rtt") AS "ping_wan_rtt", '
    'AVG("ping_wan_loss") AS "ping_wan_loss", '
    'MAX("dns_ok") AS "dns_ok", '
    'AVG("dns_ms") AS "dns_ms", '
    'MAX("http_code") AS "http_code", '
    'AVG("http_ms") AS "http_ms", '
    'AVG("rx_bps") AS "rx_bps", '
    'AVG("tx_bps") AS "tx_bps", '
    'MAX("rx_bytes") AS "rx_bytes", '
    'MAX("tx_bytes") AS "tx_bytes" '
    "FROM samples "
)

_GROUP_BY_1M = 'GROUP BY CAST("ts" / 60 AS INTEGER), "device_id", "client_type", "index"'

# Re-aggregate the minute buckets a fresh insert touched (keeps samples_1m live
# inside the 7-day raw window too).
_ROLLUP_TOUCHED_SQL = (
    f"INSERT OR REPLACE INTO samples_1m ({_COLS_SQL}) "
    f"{_ROLLUP_SELECT}"
    'WHERE "ts" >= ? AND "ts" < ? '
    f"{_GROUP_BY_1M}"
)

# Prune rollup: aggregate whole minute buckets that contain at least one
# expired row. INSERT OR IGNORE keeps an already-complete bucket untouched.
_PRUNE_ROLLUP_SQL = (
    f"INSERT OR IGNORE INTO samples_1m ({_COLS_SQL}) "
    f"{_ROLLUP_SELECT}"
    # Only buckets that contain an expired row can qualify, so the outer scan
    # is bounded to ts < cutoff + 60 s (uses the ts index instead of a full scan).
    'WHERE "ts" < ? AND CAST("ts" / 60 AS INTEGER) IN ('
    'SELECT DISTINCT CAST("ts" / 60 AS INTEGER) FROM samples WHERE "ts" < ?'
    ") "
    f"{_GROUP_BY_1M}"
)

_QUERY_1M_SQL = (
    'SELECT CAST(samples_1m."ts" / ? AS INTEGER) * ? AS "ts", '
    '"device_id", '
    'MAX("device_host") AS "device_host", '
    'MAX("device_name") AS "device_name", '
    '"client_type", '
    '"index", '
    'MAX("iface") AS "iface", '
    'MAX("mac") AS "mac", '
    'MIN("state") AS "state", '
    'AVG("tx_rate") AS "tx_rate", '
    'AVG("rx_rate") AS "rx_rate", '
    'AVG("rssi") AS "rssi", '
    'MAX("ip") AS "ip", '
    'AVG("ping_dut_rtt") AS "ping_dut_rtt", '
    'AVG("ping_dut_loss") AS "ping_dut_loss", '
    'AVG("ping_wan_rtt") AS "ping_wan_rtt", '
    'AVG("ping_wan_loss") AS "ping_wan_loss", '
    'MAX("dns_ok") AS "dns_ok", '
    'AVG("dns_ms") AS "dns_ms", '
    'MAX("http_code") AS "http_code", '
    'AVG("http_ms") AS "http_ms", '
    'AVG("rx_bps") AS "rx_bps", '
    'AVG("tx_bps") AS "tx_bps", '
    'MAX("rx_bytes") AS "rx_bytes", '
    'MAX("tx_bytes") AS "tx_bytes" '
    "FROM samples_1m "
    'WHERE "device_id" IN ({placeholders}) AND "ts" >= ? AND "ts" <= ? {client_filter} '
    'GROUP BY CAST(samples_1m."ts" / ? AS INTEGER), "device_id", "client_type", "index"'
)

def _db_row(row: dict) -> tuple:
    """Coerce one sampler row dict into a tuple in SAMPLE_COLUMNS order."""
    ts = row.get("ts")
    device_id = row.get("device_id")
    if ts is None or not device_id:
        raise ValueError("sample rows require ts and device_id")
    values: list[Any] = []
    for column in SAMPLE_COLUMNS:
        value = row.get(column)
        if column == "ts":
            value = float(value)
        elif column == "dns_ok":
            value = None if value is None else (1 if value else 0)
        elif column in _TEXT_COLUMNS:
            value = "" if value is None else str(value)
        elif column == "device_id":
            value = str(value)
        elif column == "client_type":
            value = "" if value is None else str(value)
        elif column == "index":
            value = 0 if value is None else int(value)
        elif value is not None and column in ("rssi", "http_code", "rx_bytes", "tx_bytes"):
            value = int(value)
        values.append(value)
    return tuple(values)


def _row_to_dict(values: tuple) -> dict:
    """Turn a SELECT row back into a plain dict (all SAMPLE_COLUMNS present)."""
    out: dict = {}
    for column, value in zip(SAMPLE_COLUMNS, values, strict=True):
        if value is None:
            out[column] = "" if column in _TEXT_COLUMNS else None
        elif column == "dns_ok":
            out[column] = bool(value)
        elif column in _INT_COLUMNS:
            out[column] = int(round(float(value)))
        elif column in _FLOAT_COLUMNS:
            out[column] = float(value)
        else:
            out[column] = value
    return out


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _event_row(event: Any) -> tuple[float, str, str, str] | None:
    """Normalize one ``log`` event dict into the ``events`` table tuple.

    Returns ``None`` when the event has no usable finite numeric timestamp
    (those events cannot be selected by a time range anyway).
    """
    if not isinstance(event, dict):
        return None
    raw_ts = event.get("ts")
    if raw_ts is None or isinstance(raw_ts, bool):
        return None
    try:
        ts = float(raw_ts)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(ts):
        return None
    return (
        ts,
        "" if event.get("device_id") is None else str(event.get("device_id")),
        "" if event.get("level") is None else str(event.get("level")),
        "" if event.get("text") is None else str(event.get("text")),
    )


class MonitorStore:
    """SQLite persistence for monitor samples and log events.

    Tables: ``samples``, ``samples_1m``, ``events`` and ``meta``.
    """

    def __init__(self, path: Path | None = None) -> None:
        if path is None:
            path = data_dir() / DEFAULT_DB_NAME
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._closed = False
        self._conn = sqlite3.connect(str(self.path), timeout=10.0, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self.ensure_schema()

    def ensure_schema(self) -> None:
        """Create missing tables/indexes (safe on existing databases)."""
        with self._lock, self._conn:
            self._conn.execute(f"CREATE TABLE IF NOT EXISTS samples ({_COLUMNS_DDL})")
            self._conn.execute(
                f"CREATE TABLE IF NOT EXISTS samples_1m ({_COLUMNS_DDL}, "
                'PRIMARY KEY ("ts", "device_id", "client_type", "index"))'
            )
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
            self._conn.execute(
                'CREATE TABLE IF NOT EXISTS events ("ts" REAL NOT NULL, '
                '"device_id" TEXT NOT NULL DEFAULT \'\', '
                '"level" TEXT NOT NULL DEFAULT \'\', '
                '"text" TEXT NOT NULL DEFAULT \'\')'
            )
            self._conn.execute(
                'CREATE INDEX IF NOT EXISTS idx_samples_dev_ts ON samples ("device_id", "ts")'
            )
            self._conn.execute('CREATE INDEX IF NOT EXISTS idx_samples_ts ON samples ("ts")')
            self._conn.execute(
                'CREATE INDEX IF NOT EXISTS idx_samples_1m_dev_ts ON samples_1m ("device_id", "ts")'
            )
            self._conn.execute('CREATE INDEX IF NOT EXISTS idx_events_ts ON events ("ts")')
            self._conn.execute(
                'CREATE INDEX IF NOT EXISTS idx_events_dev_ts ON events ("device_id", "ts")'
            )

    def close(self) -> None:
        """Close the SQLite connection (idempotent)."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._conn.close()

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    def insert(self, rows: list[dict]) -> None:
        """Insert raw samples and refresh the 1-minute rollup of touched buckets."""
        if not rows:
            return
        db_rows = [_db_row(row) for row in rows]
        ts_values = [float(row["ts"]) for row in rows]
        low = math.floor(min(ts_values) / ROLLUP_BUCKET_S) * ROLLUP_BUCKET_S
        high = (math.floor(max(ts_values) / ROLLUP_BUCKET_S) + 1) * ROLLUP_BUCKET_S
        with self._lock, self._conn:
            self._conn.executemany(_INSERT_SQL, db_rows)
            self._conn.execute(_ROLLUP_TOUCHED_SQL, (low, high))

    def prune(self, now: float | None = None) -> dict:
        """Roll expired raw rows into ``samples_1m`` and enforce retention.

        Raw rows older than 7 days are aggregated per 60 s bucket into
        ``samples_1m`` and then deleted (whole buckets are rolled up, but only
        rows with ``ts < now - 7d`` are deleted). ``samples_1m`` rows older than
        30 days are dropped. Returns ``{"raw_deleted": n}``.
        """
        current = time.time() if now is None else float(now)
        raw_cutoff = current - RAW_RETENTION_S
        rollup_cutoff = current - ROLLUP_RETENTION_S
        with self._lock, self._conn:
            self._conn.execute(_PRUNE_ROLLUP_SQL, (raw_cutoff + ROLLUP_BUCKET_S, raw_cutoff))
            deleted = self._conn.execute(
                'DELETE FROM samples WHERE "ts" < ?', (raw_cutoff,)
            ).rowcount
            self._conn.execute('DELETE FROM samples_1m WHERE "ts" < ?', (rollup_cutoff,))
        return {"raw_deleted": int(deleted)}

    def insert_event(self, event: Any) -> bool:
        """Persist one ``log`` event (ts, device_id, level, text).

        Wired as the :class:`~bpi_vif_manager.webapp.events.EventBus` log sink,
        so every emitted log line survives a restart. Events without a finite
        numeric timestamp are ignored (they cannot be selected by range).
        Returns True when a row was written.
        """
        row = _event_row(event)
        if row is None:
            return False
        with self._lock, self._conn:
            self._conn.execute(
                'INSERT INTO events ("ts", "device_id", "level", "text") VALUES (?, ?, ?, ?)',
                row,
            )
        return True

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    @staticmethod
    def _query_sql_params(
        ids: list[str],
        start: float,
        end: float,
        bucket: float,
        *,
        client_type: str | None,
        limit: int | None,
    ) -> tuple[str, tuple[Any, ...]]:
        """Build the samples SELECT for ``bucket`` (rollup vs raw) + filters.

        ``limit`` selects the most recent N rows: the SQL orders descending and
        the caller re-sorts ascending. ``client_type`` is pushed into SQL so a
        filtered export never materialises the other client type.
        """
        placeholders = ", ".join("?" for _ in ids)
        params: list[Any] = []
        if bucket >= ROLLUP_BUCKET_S:
            client_filter = 'AND "client_type" = ?' if client_type else ""
            sql = _QUERY_1M_SQL.format(placeholders=placeholders, client_filter=client_filter)
            params.extend((bucket, bucket, *ids, float(start), float(end)))
            if client_type:
                params.append(client_type)
            params.append(bucket)
        else:
            sql = (
                f"SELECT {_COLS_SQL} FROM samples "
                f'WHERE "device_id" IN ({placeholders}) AND "ts" >= ? AND "ts" <= ?'
            )
            params.extend((*ids, float(start), float(end)))
            if client_type:
                sql += ' AND "client_type" = ?'
                params.append(client_type)
        direction = "DESC" if limit is not None else "ASC"
        columns = ('"ts"', '"device_id"', '"client_type"', '"index"')
        sql += " ORDER BY " + ", ".join(f"{column} {direction}" for column in columns)
        if limit is not None:
            sql += " LIMIT ?"
            params.append(int(limit))
        return sql, tuple(params)

    def query(
        self,
        device_ids: list[str],
        start: float,
        end: float,
        bucket_s: float = 5.0,
        *,
        limit: int | None = None,
        client_type: str | None = None,
    ) -> list[dict]:
        """Return rows for ``device_ids`` within ``[start, end]``.

        ``bucket_s >= 60`` reads the 1-minute rollup table (further grouped by
        ``bucket_s``); anything smaller reads the raw 5 s table. Rows are
        ordered by ``ts, device_id, client_type, index``. ``client_type``
        (``"wired"``/``"wireless"``) filters in SQL; ``limit`` keeps only the
        most recent N rows (returned in ascending order), so the API can cap
        oversized result sets without materialising them first.
        """
        ids = list(dict.fromkeys(str(device_id) for device_id in device_ids))
        if not ids:
            return []
        bucket = float(bucket_s)
        if bucket <= 0:
            bucket = DEFAULT_BUCKET_S
        if limit is not None:
            limit = int(limit)
            if limit <= 0:
                return []
        sql, params = self._query_sql_params(
            ids,
            float(start),
            float(end),
            bucket,
            client_type=client_type,
            limit=limit,
        )
        with self._lock:
            fetched = self._conn.execute(sql, params).fetchall()
        rows = [_row_to_dict(tuple(values)) for values in fetched]
        rows.sort(key=lambda row: (row["ts"], row["device_id"], row["client_type"], row["index"]))
        return rows

    def iter_query(
        self,
        device_ids: list[str],
        start: float,
        end: float,
        bucket_s: float = 5.0,
        *,
        client_type: str | None = None,
        chunk_size: int | None = None,
    ) -> Iterator[dict]:
        """Stream rows for ``device_ids`` within ``[start, end]`` in chunks.

        Same selection/order as :meth:`query`, but the cursor is read on a
        dedicated read-only connection (WAL) and fetched with ``fetchmany`` so
        a long export neither holds the store lock nor blocks sampler writes,
        and never materialises the whole range in Python memory.
        """
        ids = list(dict.fromkeys(str(device_id) for device_id in device_ids))
        if not ids:
            return
        bucket = float(bucket_s)
        if bucket <= 0:
            bucket = DEFAULT_BUCKET_S
        sql, params = self._query_sql_params(
            ids,
            float(start),
            float(end),
            bucket,
            client_type=client_type,
            limit=None,
        )
        chunk = EXPORT_CHUNK_SIZE if chunk_size is None else max(1, int(chunk_size))
        conn = sqlite3.connect(str(self.path), timeout=10.0, check_same_thread=False)
        try:
            conn.execute("PRAGMA busy_timeout=5000")
            cursor = conn.execute(sql, params)
            while True:
                batch = cursor.fetchmany(chunk)
                if not batch:
                    break
                for values in batch:
                    yield _row_to_dict(tuple(values))
        finally:
            conn.close()

    def iter_events(
        self,
        device_ids: list[str],
        start: float,
        end: float,
        *,
        chunk_size: int | None = None,
    ) -> Iterator[dict]:
        """Stream persisted log events for ``device_ids`` within ``[start, end]``.

        Ordered by ``(ts, insertion order)``; uses a dedicated read-only
        connection + ``fetchmany`` like :meth:`iter_query`.
        """
        ids = list(dict.fromkeys(str(device_id) for device_id in device_ids))
        if not ids:
            return
        placeholders = ", ".join("?" for _ in ids)
        sql = (
            'SELECT "ts", "device_id", "level", "text" FROM events '
            f'WHERE "device_id" IN ({placeholders}) AND "ts" >= ? AND "ts" <= ? '
            'ORDER BY "ts", rowid'
        )
        params = (*ids, float(start), float(end))
        chunk = EXPORT_CHUNK_SIZE if chunk_size is None else max(1, int(chunk_size))
        conn = sqlite3.connect(str(self.path), timeout=10.0, check_same_thread=False)
        try:
            conn.execute("PRAGMA busy_timeout=5000")
            cursor = conn.execute(sql, params)
            while True:
                batch = cursor.fetchmany(chunk)
                if not batch:
                    break
                for ts, device_id, level, text in batch:
                    yield {
                        "type": "log",
                        "ts": float(ts),
                        "device_id": str(device_id),
                        "level": str(level),
                        "text": str(text),
                    }
        finally:
            conn.close()

    def get_meta(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self._conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        if row is None or row[0] is None:
            return default
        return str(row[0])

    def set_meta(self, key: str, value: str) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )


class MonitorSampler(threading.Thread):
    """Daemon thread writing one probe row per client every ``interval_s``.

    Only sessions inside ``fleet.scope()`` that are currently connected
    (``session.manager is not None``) are sampled. ``targets`` and
    ``interval_s`` are mutable attributes: the config route (Task 5) writes
    them and the run loop reads them on every wake. The run loop also prunes
    retention at startup and then at most once per ``prune_interval_s``
    (default 1 h); ``wake()`` interrupts the wait early when config changes.
    """

    def __init__(
        self,
        fleet: Any,
        store: MonitorStore,
        interval_s: float = 5.0,
        probe_fn: Callable[[str, str, list[tuple[str, str]], ProbeTargets], dict] | None = None,
    ) -> None:
        super().__init__(name="fleet-monitor", daemon=True)
        self.fleet = fleet
        self.store = store
        self.interval_s = float(interval_s)
        self.targets = ProbeTargets()
        self._probe_fn = probes.probe_device if probe_fn is None else probe_fn
        self._wake = threading.Event()
        self._stopped = threading.Event()
        # Retention cleanup: once at startup, then at most once per interval.
        self.prune_interval_s = DEFAULT_PRUNE_INTERVAL_S
        self._last_prune_at: float | None = None
        # Last successful byte counters per (device_id, client_type, index) so
        # rx_bps/tx_bps can be derived without persisting sampler state.
        self._prev_bytes: dict[tuple[str, str, int], tuple[float, int, int]] = {}
        # Device workers run concurrently; each (device_id, client_type, index)
        # key is owned by one device's worker but guard the map anyway.
        self._rates_lock = threading.Lock()
        # Devices whose worker from an earlier (timed-out) round is still busy:
        # a new round skips them instead of stacking more slow calls.
        self._inflight: set[str] = set()
        self._inflight_lock = threading.Lock()
        # Per-device build failure counter + last warning time; both are
        # bounded by the number of managed devices.
        self.build_failures: dict[str, int] = {}
        self._build_warned_at: dict[str, float] = {}
        self._failure_lock = threading.Lock()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def stop(self) -> None:
        self._stopped.set()
        self._wake.set()

    def wake(self) -> None:
        """Wake the run loop early (e.g. after the monitor config changed)."""
        self._wake.set()

    def maybe_prune(self, now: float | None = None) -> bool:
        """Prune the store at startup and then at most once per ``prune_interval_s``.

        ``now`` defaults to the monotonic clock and exists for tests. Returns
        True when a prune was attempted. A failing prune is swallowed (it must
        never kill the sampler) and still consumes the interval so a broken
        database is not retried on every sampling tick.
        """
        current = time.monotonic() if now is None else float(now)
        try:
            interval = max(0.0, float(self.prune_interval_s))
        except (TypeError, ValueError):
            interval = DEFAULT_PRUNE_INTERVAL_S
        if self._last_prune_at is not None and current < self._last_prune_at + interval:
            return False
        self._last_prune_at = current
        try:
            self.store.prune()
        except Exception:  # noqa: BLE001 - housekeeping must never kill the sampler
            pass
        return True

    def run(self) -> None:
        while not self._stopped.is_set():
            # Schedule from the round start: a slow round must not push the
            # next round out by a full interval on top of its own duration.
            round_started = time.monotonic()
            try:
                self.maybe_prune()
            except Exception:  # noqa: BLE001 - housekeeping must never kill the sampler
                pass
            try:
                self.sample_once()
            except Exception:  # noqa: BLE001 - a bad round must never kill the sampler
                pass
            if self._stopped.is_set():
                break
            self._wait_next_round(round_started)
            self._wake.clear()

    def _wait_next_round(self, round_started: float | None = None) -> None:
        """Wait until ``round_started + interval_s`` (or a wake()/stop()).

        ``round_started`` is the monotonic time the current round began; the
        wait is the remaining part of the interval only (``max(0, interval -
        elapsed)``), so the effective cadence stays ``interval_s`` when a round
        is fast and is bounded by the round duration when a round overruns.
        Omitted, the wait is measured from now.
        The config API accepts any finite ``interval_s``, while
        ``threading.Event.wait`` raises ``OverflowError`` for timeouts past the
        platform limit; waiting in slices honours the full interval safely.
        """
        try:
            interval = float(self.interval_s)
        except (TypeError, ValueError):
            interval = 5.0
        if not math.isfinite(interval) or interval < 0:
            interval = 5.0
        base = time.monotonic() if round_started is None else float(round_started)
        deadline = base + interval
        while not self._stopped.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            if self._wake.wait(min(remaining, _WAIT_SLICE_S)):
                return

    def _round_wait_budget_s(self) -> float:
        """How long one round waits for its device workers before returning."""
        try:
            interval = float(self.interval_s)
        except (TypeError, ValueError):
            interval = 5.0
        if not math.isfinite(interval) or interval <= 0:
            interval = 5.0
        return max(
            SAMPLER_ROUND_WAIT_FLOOR_S,
            min(interval * 0.95, SAMPLER_ROUND_WAIT_CAP_S),
        )

    def _record_build_failure(self, device_id: str, error: BaseException) -> None:
        """Count a per-device build/commit failure and rate-limit its warning."""
        now = time.monotonic()
        with self._failure_lock:
            self.build_failures[device_id] = self.build_failures.get(device_id, 0) + 1
            last = self._build_warned_at.get(device_id)
            warn = last is None or now - last >= SAMPLER_FAILURE_WARN_INTERVAL_S
            if warn:
                self._build_warned_at[device_id] = now
        if warn:
            logger.warning("monitor sampling failed for device %s: %s", device_id, error)

    def _commit_rows(self, device_id: str, rows: list[dict]) -> None:
        """Write one device's rows, then publish its monitor event."""
        if not rows:
            return
        # Write first: a failed insert must not leak a monitor event.
        self.store.insert(rows)
        events = getattr(self.fleet, "events", None)
        if events is not None:
            events.publish({"type": "monitor", "device_id": device_id, "rows": rows})

    # ------------------------------------------------------------------
    # One sampling round
    # ------------------------------------------------------------------

    def sample_once(self, now: float | None = None) -> list[dict]:
        """Sample every connected in-scope session once; return the written rows."""
        ts = time.time() if now is None else float(now)
        targets: list[tuple[str, Any]] = []
        for device_id in list(self.fleet.scope()):
            try:
                session = self.fleet.session(device_id)
            except Exception:  # noqa: BLE001 - removed between scope() and session()
                continue
            if getattr(session, "manager", None) is None:
                continue  # only connected sessions are sampled
            targets.append((device_id, session))
        if not targets:
            return []

        # A device whose previous worker is still stuck in a slow ubus/SSH call
        # is skipped until that worker finishes: one bad device can neither
        # starve the round nor accumulate more in-flight work.
        with self._inflight_lock:
            items = [
                (device_id, session)
                for device_id, session in targets
                if device_id not in self._inflight
            ]
            if not items:
                return []
            self._inflight.update(device_id for device_id, _ in items)

        cond = threading.Condition()
        completed: list[tuple[str, list[dict]]] = []
        state = {"pending": len(items), "abandoned": False}
        results: dict[str, list[dict]] = {}
        pending_iter = iter(items)
        pending_lock = threading.Lock()

        def worker() -> None:
            while True:
                with pending_lock:
                    item = next(pending_iter, None)
                if item is None:
                    return
                device_id, session = item
                try:
                    try:
                        rows = self._build_rows(device_id, session, ts)
                    except Exception as exc:  # noqa: BLE001 - one bad session must not starve the rest
                        self._record_build_failure(device_id, exc)
                        rows = []
                    with cond:
                        if not state["abandoned"]:
                            completed.append((device_id, rows))
                            state["pending"] -= 1
                            cond.notify_all()
                            continue
                    # The round already returned while this device was slow:
                    # commit its late rows here so the sample is not lost, but
                    # never hold up healthy devices or the next round for it.
                    if rows and not self._stopped.is_set():
                        try:
                            self._commit_rows(device_id, rows)
                        except Exception as exc:  # noqa: BLE001 - late write: log only
                            self._record_build_failure(device_id, exc)
                finally:
                    with self._inflight_lock:
                        self._inflight.discard(device_id)

        # Bound device concurrency: at most SAMPLER_MAX_WORKERS workers pull
        # devices; each device is committed independently as it completes.
        workers = min(SAMPLER_MAX_WORKERS, len(items))
        threads = [
            threading.Thread(
                target=worker, name=f"fleet-sampler-{index}", daemon=True
            )
            for index in range(workers)
        ]
        try:
            for thread in threads:
                thread.start()
        except Exception:
            with self._inflight_lock:
                for device_id, _ in items:
                    self._inflight.discard(device_id)
            raise

        deadline = time.monotonic() + self._round_wait_budget_s()

        def drain_completed() -> None:
            while completed:
                device_id, device_rows = completed.pop(0)
                results[device_id] = device_rows
                self._commit_rows(device_id, device_rows)

        try:
            with cond:
                while state["pending"] > 0:
                    drain_completed()
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    cond.wait(remaining)
                # Still holding the lock: no completion can slip past here.
                drain_completed()
                if state["pending"] > 0:
                    # Slow devices are abandoned by the round; their daemon
                    # workers finish and commit late on their own.
                    state["abandoned"] = True
                    cond.notify_all()
        except Exception:
            with cond:
                state["abandoned"] = True
                cond.notify_all()
            raise

        rows: list[dict] = []
        for device_id, _session in targets:
            rows.extend(results.get(device_id, []))
        return rows

    def _build_rows(self, device_id: str, session: Any, ts: float) -> list[dict]:
        record: Any = None
        try:
            record = self.fleet.get(device_id)
        except Exception:  # noqa: BLE001 - metadata is best effort
            record = None
        record_host = str(getattr(record, "host", "") or "")
        device_name = str(getattr(record, "name", "") or "")
        host = str(getattr(session, "host", "") or record_host)
        username = str(getattr(session, "username", "") or "")

        try:
            vif_statuses = list(session.cached_vif_statuses() or [])
        except Exception:  # noqa: BLE001
            vif_statuses = []
        try:
            wired_statuses = list(session.cached_wired_statuses() or [])
        except Exception:  # noqa: BLE001
            wired_statuses = []
        if not vif_statuses and not wired_statuses:
            return []  # nothing to record: skip every ubus/SSH metadata call
        targets = self.targets
        netdevs: dict = {}
        vif_bindings: dict = {}
        manager = getattr(session, "manager", None)
        if manager is not None and vif_statuses:
            try:
                netdevs = manager.get_vif_netdevs() or {}
            except Exception:  # noqa: BLE001 - missing netdev => iface ""
                netdevs = {}
            if not targets.dut:
                try:
                    # Resolved once per session per sample (never per client):
                    # the DUT is the client's gateway, not the AP's BSSID MAC.
                    # With an explicit DUT override no binding lookup is needed.
                    vif_bindings = manager.get_vif_bindings() or {}
                except Exception:  # noqa: BLE001 - missing bindings => no DUT target
                    vif_bindings = {}
        wired_bindings: dict = {}
        wired_manager = getattr(session, "wired_manager", None)
        if wired_manager is not None and wired_statuses and not targets.dut:
            try:
                wired_bindings = wired_manager.get_client_bindings() or {}
            except Exception:  # noqa: BLE001 - missing bindings => host fallback
                wired_bindings = {}

        def gateway_of(bindings: dict, index: int) -> str:
            binding = bindings.get(index)
            if not isinstance(binding, dict):
                binding = bindings.get(str(index))
            if not isinstance(binding, dict):
                return ""
            return str(binding.get("gateway", "") or "").strip()

        entries: list[dict] = []
        for status in vif_statuses:
            index = _as_int(status.get("index"))
            iface = str(netdevs.get(index) or netdevs.get(str(index)) or "")
            entries.append(
                {
                    "client_type": "wireless",
                    "index": index,
                    "iface": iface,
                    # Spec §5.6: the DUT is the client's gateway (the AP it
                    # associates to). ``bssid`` is the AP's MAC address and
                    # cannot be pinged, so it must never be the probe target.
                    "dut": targets.dut or gateway_of(vif_bindings, index),
                    "status": status,
                }
            )
        for status in wired_statuses:
            index = _as_int(status.get("index"))
            entries.append(
                {
                    "client_type": "wired",
                    "index": index,
                    "iface": f"wcl{index}",
                    # Wired clients have no AP: the DUT is their gateway, with
                    # the device host as fallback when no binding is known yet.
                    "dut": targets.dut or gateway_of(wired_bindings, index) or host,
                    "status": status,
                }
            )

        # A client without a resolved DUT is kept: only its DUT probe is
        # skipped (empty target => no ping -I DUT line), while WAN/DNS/HTTP
        # probes still run for it. A client with no netdev at all cannot run
        # any interface-bound probe and is recorded with probe fields None.
        clients: list[tuple[str, str]] = []
        seen: set[tuple[str, str]] = set()
        for entry in entries:
            if not entry["iface"]:
                continue
            pair = (entry["iface"], entry["dut"])
            if pair not in seen:
                seen.add(pair)
                clients.append(pair)

        probe: dict[str, dict] = {}
        if clients:
            try:
                result = self._probe_fn(host, username, clients, targets)
            except Exception:  # noqa: BLE001 - probe failure => None probe fields
                result = None
            if isinstance(result, dict):
                probe = result

        rows: list[dict] = []
        for entry in entries:
            status = entry["status"]
            client_type = entry["client_type"]
            iface = entry["iface"]
            raw_probe = probe.get(iface) if iface else None
            data = raw_probe if isinstance(raw_probe, dict) else {}
            wireless = client_type == "wireless"
            row: dict = {
                "ts": ts,
                "device_id": str(getattr(session, "device_id", "") or device_id),
                "device_host": host,
                "device_name": device_name,
                "client_type": client_type,
                "index": entry["index"],
                "iface": iface,
                "mac": str(status.get("macaddr", "") or ""),
                "state": str(status.get("state", "") or ""),
                # Wired clients have no iw station dump, but they do have a
                # negotiated rate: the Ethernet link speed (wired_manager's
                # `link_speed`, e.g. 1000 Mbps). Without it the monitor's
                # 协商速率 column showed '—' for every wired client.
                "tx_rate": data.get("tx_rate") if wireless else status.get("link_speed"),
                "rx_rate": data.get("rx_rate") if wireless else None,
                "rssi": data.get("rssi") if wireless else None,
                "ip": str(status.get("ip_address", "") or ""),
                "ping_dut_rtt": data.get("ping_dut_rtt"),
                "ping_dut_loss": data.get("ping_dut_loss"),
                "ping_wan_rtt": data.get("ping_wan_rtt"),
                "ping_wan_loss": data.get("ping_wan_loss"),
                "dns_ok": data.get("dns_ok"),
                "dns_ms": data.get("dns_ms"),
                "http_code": data.get("http_code"),
                "http_ms": data.get("http_ms"),
                "rx_bps": None,
                "tx_bps": None,
                "rx_bytes": data.get("rx_bytes"),
                "tx_bytes": data.get("tx_bytes"),
            }
            self._fill_rates(row, entry, ts)
            rows.append(row)
        return rows

    def _fill_rates(self, row: dict, entry: dict, ts: float) -> None:
        """Derive rx_bps/tx_bps from /proc/net/dev byte counters (None if no baseline)."""
        rx_value = row["rx_bytes"]
        tx_value = row["tx_bytes"]
        if rx_value is None or tx_value is None:
            return  # probe missing: keep the last successful baseline
        try:
            rx_bytes = int(rx_value)
            tx_bytes = int(tx_value)
        except (TypeError, ValueError):
            return
        key = (row["device_id"], entry["client_type"], entry["index"])
        with self._rates_lock:
            previous = self._prev_bytes.get(key)
            if previous is not None:
                prev_ts, prev_rx, prev_tx = previous
                elapsed = ts - prev_ts
                # Counters reset when an interface is recreated: no bogus negative rate.
                if elapsed > 0 and rx_bytes >= prev_rx and tx_bytes >= prev_tx:
                    row["rx_bps"] = (rx_bytes - prev_rx) / elapsed
                    row["tx_bps"] = (tx_bytes - prev_tx) / elapsed
            self._prev_bytes[key] = (ts, rx_bytes, tx_bytes)
