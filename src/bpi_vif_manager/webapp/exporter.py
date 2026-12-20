"""Unified CSV export helpers: sample rows, per-client summary and event logs.

The builders are pure functions over plain dicts so they can be unit-tested
without a fleet; the route (``POST /api/fleet/export``) gathers the rows over
the current scope and runs them inside a job.

Large exports are streamed: :class:`SampleCsvWriter` / :class:`EventCsvWriter`
append rows to an already-open file (the route feeds them from a chunked
SQLite cursor) and :class:`SummaryAccumulator` keeps only running per-client
aggregates, so neither the detail CSV nor the summary ever needs every row in
memory at once. :func:`sample_csv` / :func:`summary_csv` / :func:`events_csv`
remain as string builders for small inputs and unit tests.

Formats
-------
* ``sample_csv``: header is exactly :data:`monitor.SAMPLE_COLUMNS` (which
  already contains ``device_name`` once), one row per sample point.
* ``summary_csv``: one row per ``(device_id, client_type, index)`` with
  ``samples``, ``avg_rx_bps``, ``avg_tx_bps``, ``avg_rssi``,
  ``disconnect_count`` and ``wan_ok_rate``. Rows from a >7-day export mix 5 s
  raw samples with 60 s rollup rows; each row carries its bucket width as
  ``_bucket_s`` and is weighted in 5 s sample equivalents (raw weight 1,
  rollup weight 12). ``samples`` and ``disconnect_count`` are time-weighted
  counts; averages and ``wan_ok_rate`` are time-weighted too, so one old
  minute counts as 12 samples and not as one. Averages skip missing readings
  (``None``) instead of treating them as zero and are rounded to 2 decimals;
  ``disconnect_count`` counts 5 s-equivalents whose cached client state is
  ``"disconnect"``; ``wan_ok_rate`` is the time-weighted fraction of samples
  with a WAN ping reading (``ping_wan_loss is not None``) whose loss is below
  1.0, rounded to 4 decimals. A metric with no underlying reading is written
  as an empty cell. Rows built directly (no ``_bucket_s``) count as one 5 s
  sample each.
* ``events_csv``: ``ts, device_id, level, text``. ``ts`` is rendered as an
  ISO-ish local timestamp (``YYYY-MM-DD HH:MM:SS``) from the event's epoch
  seconds; a non-numeric ``ts`` is passed through unchanged. Callers filter
  event history before calling this builder.
* ``export_to_file``: writes under ``<tool folder>/data/exports`` as
  ``fleet-{kind}-{ts}.csv``, UTF-8 with BOM (``utf-8-sig``) so Excel detects
  Chinese device names, and keeps the CSV's CRLF line endings intact
  (``newline=""``). A name collision within the same second gets a ``-2``,
  ``-3``... suffix instead of overwriting an earlier export.
"""

from __future__ import annotations

import csv
import io
import math
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO

from bpi_vif_manager.webapp.localfs import data_dir
from bpi_vif_manager.webapp.monitor import DEFAULT_BUCKET_S, SAMPLE_COLUMNS

# One row per (device_id, client_type, index) grouping of the exported samples.
SUMMARY_COLUMNS = (
    "device_id",
    "client_type",
    "index",
    "samples",
    "avg_rx_bps",
    "avg_tx_bps",
    "avg_rssi",
    "disconnect_count",
    "wan_ok_rate",
)

# Event-log CSV columns (``ts`` is the human-readable form of the epoch value).
EVENT_COLUMNS = ("ts", "device_id", "level", "text")

# Destination directory for exported CSVs. ``None`` resolves to
# ``<tool folder>/data/exports`` at call time; tests point it at a temp dir.
EXPORT_DIR: Path | None = None

# ``kind`` is used as a filename component: keep it to a single safe segment.
_KIND_RE = re.compile(r"[A-Za-z0-9_-]+")


# ---------------------------------------------------------------------------
# CSV builders
# ---------------------------------------------------------------------------


def _csv_text(header: tuple[str, ...], rows: list[list[Any]]) -> str:
    """Render a header + rows with stdlib ``csv`` (CRLF, RFC-4180 quoting)."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(header)
    writer.writerows(rows)
    return buffer.getvalue()


class SampleCsvWriter:
    """Incrementally write the sample-detail CSV (header + rows) to a handle."""

    def __init__(self, handle: TextIO) -> None:
        self._writer = csv.writer(handle)
        self._writer.writerow(SAMPLE_COLUMNS)
        self.rows = 0

    def write(self, row: dict) -> None:
        self._writer.writerow([row.get(column, "") for column in SAMPLE_COLUMNS])
        self.rows += 1


def sample_csv(rows: list[dict]) -> str:
    """Return the samples CSV text; header is ``SAMPLE_COLUMNS`` as-is.

    ``device_name`` is already part of ``SAMPLE_COLUMNS`` (the sampler stores
    it with every row), so it must not be appended a second time. Missing
    columns become empty cells.
    """
    buffer = io.StringIO(newline="")
    writer = SampleCsvWriter(buffer)
    for row in rows:
        writer.write(row)
    return buffer.getvalue()


def _index_value(value: Any) -> int | str:
    """Normalize a client index for grouping/sorting (ints stay ints)."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else str(value)
    if value is None:
        return ""
    text = str(value).strip()
    try:
        return int(text)
    except ValueError:
        return text


def _group_sort_key(key: tuple[str, str, int | str]) -> tuple[str, str, int, int, str]:
    device_id, client_type, index = key
    if isinstance(index, int):
        return (device_id, client_type, 0, index, "")
    return (device_id, client_type, 1, 0, index)


def _finite_number(value: Any) -> float | None:
    """A finite numeric reading; ``None``/blank/non-numeric/NaN/inf skipped."""
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _rounded(value: float | None, digits: int) -> float | str:
    return "" if value is None else round(value, digits)


def _is_disconnect(row: dict) -> bool:
    return str(row.get("state") or "").strip().lower() == "disconnect"


def _row_weight(row: dict) -> float:
    """Time weight of an exported row in 5 s sample equivalents.

    ``_iter_export_rows`` tags raw rows with ``_bucket_s = 5`` (weight 1) and
    60 s rollup rows with ``_bucket_s = 60`` (weight 12). A row without the
    tag (direct builder callers / old fixtures) counts as one 5 s sample.
    """
    bucket = _finite_number(row.get("_bucket_s"))
    if bucket is None or bucket <= 0:
        return 1.0
    return bucket / DEFAULT_BUCKET_S


class SummaryAccumulator:
    """Streaming per-client summary: only running aggregates are retained.

    ``add(row)`` folds one exported sample into its
    ``(device_id, client_type, index)`` group and ``csv()`` renders the same
    CSV as ``summary_csv(rows)`` without keeping the rows themselves. Running
    sums and counts are weighted by the row's bucket width (see
    :func:`_row_weight`), so mixing 60 s rollups with 5 s raw rows stays
    proportional to elapsed time instead of biasing averages 12:1.
    """

    def __init__(self) -> None:
        self._groups: dict[tuple[str, str, int | str], dict[str, float | int]] = {}

    def add(self, row: dict) -> None:
        device_id = "" if row.get("device_id") is None else str(row.get("device_id"))
        client_type = "" if row.get("client_type") is None else str(row.get("client_type"))
        key = (device_id, client_type, _index_value(row.get("index")))
        group = self._groups.get(key)
        if group is None:
            group = {
                "samples": 0,
                "rx_sum": 0.0,
                "rx_count": 0,
                "tx_sum": 0.0,
                "tx_count": 0,
                "rssi_sum": 0.0,
                "rssi_count": 0,
                "disconnect_count": 0,
                "wan_attempts": 0,
                "wan_ok": 0,
            }
            self._groups[key] = group
        weight = _row_weight(row)
        group["samples"] = float(group["samples"]) + weight
        for column, prefix in (("rx_bps", "rx"), ("tx_bps", "tx"), ("rssi", "rssi")):
            number = _finite_number(row.get(column))
            if number is not None:
                group[f"{prefix}_sum"] = float(group[f"{prefix}_sum"]) + number * weight
                group[f"{prefix}_count"] = float(group[f"{prefix}_count"]) + weight
        if _is_disconnect(row):
            group["disconnect_count"] = float(group["disconnect_count"]) + weight
        loss = _finite_number(row.get("ping_wan_loss"))
        if loss is not None:
            group["wan_attempts"] = float(group["wan_attempts"]) + weight
            if loss < 1.0:
                group["wan_ok"] = float(group["wan_ok"]) + weight

    def rows(self) -> list[list[Any]]:
        out: list[list[Any]] = []
        for key in sorted(self._groups, key=_group_sort_key):
            group = self._groups[key]
            rx_count = float(group["rx_count"])
            tx_count = float(group["tx_count"])
            rssi_count = float(group["rssi_count"])
            attempts = float(group["wan_attempts"])
            out.append(
                [
                    key[0],
                    key[1],
                    key[2],
                    int(round(float(group["samples"]))),
                    _rounded(
                        float(group["rx_sum"]) / rx_count if rx_count else None, 2
                    ),
                    _rounded(
                        float(group["tx_sum"]) / tx_count if tx_count else None, 2
                    ),
                    _rounded(
                        float(group["rssi_sum"]) / rssi_count if rssi_count else None, 2
                    ),
                    int(round(float(group["disconnect_count"]))),
                    round(float(group["wan_ok"]) / attempts, 4) if attempts else "",
                ]
            )
        return out

    def csv(self) -> str:
        return _csv_text(SUMMARY_COLUMNS, self.rows())


def summary_csv(rows: list[dict]) -> str:
    """Return the per-client summary CSV text.

    Rows are grouped by ``(device_id, client_type, index)`` and emitted in a
    deterministic order (device id, client type, index). ``rx_bps``/``tx_bps``/
    ``rssi`` averages ignore missing readings; ``disconnect_count`` counts
    samples in state ``"disconnect"``; ``wan_ok_rate`` is defined in
    :class:`SummaryAccumulator` (share of WAN-probed samples with loss < 1.0;
    empty when nothing was probed, so an outage neither helps nor hurts).
    """
    accumulator = SummaryAccumulator()
    for row in rows:
        accumulator.add(row)
    return accumulator.csv()


def _event_ts_text(value: Any) -> str:
    """Format an event's epoch seconds as an ISO-ish local timestamp."""
    if value is None or value == "":
        return ""
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return str(value)
    if not math.isfinite(seconds):
        return str(value)
    try:
        return datetime.fromtimestamp(seconds).strftime("%Y-%m-%d %H:%M:%S")
    except (OverflowError, OSError, ValueError):
        return str(value)


class EventCsvWriter:
    """Incrementally write the event-log CSV (header + rows) to a handle."""

    def __init__(self, handle: TextIO) -> None:
        self._writer = csv.writer(handle)
        self._writer.writerow(EVENT_COLUMNS)
        self.rows = 0

    def write(self, event: dict) -> None:
        self._writer.writerow(
            [
                _event_ts_text(event.get("ts")),
                event.get("device_id", ""),
                event.get("level", ""),
                event.get("text", ""),
            ]
        )
        self.rows += 1


def events_csv(events: list[dict]) -> str:
    """Return the event-log CSV text (``ts, device_id, level, text``).

    The caller selects the events (persisted ``events`` rows or the in-memory
    fallback, in-scope device, time range); this builder only formats them.
    """
    buffer = io.StringIO(newline="")
    writer = EventCsvWriter(buffer)
    for event in events:
        writer.write(event)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------


def _export_dir() -> Path:
    if EXPORT_DIR is not None:
        return Path(EXPORT_DIR)
    return data_dir() / "exports"


def open_export_file(kind: str) -> tuple[Path, TextIO]:
    """Exclusively create ``fleet-{kind}-{ts}.csv`` and return (path, handle).

    The handle is UTF-8 with BOM (``utf-8-sig``) and ``newline=""`` so the
    CRLF line endings written by ``csv.writer`` are not translated a second
    time on Windows. Callers stream rows with a writer class and close it via
    ``with handle:``; :func:`export_to_file` uses the same naming rules for
    whole-string writes.
    """
    if not isinstance(kind, str) or not _KIND_RE.fullmatch(kind):
        raise ValueError(f"invalid export kind: {kind!r}")
    directory = _export_dir()
    directory.mkdir(parents=True, exist_ok=True)
    base = f"fleet-{kind}-{time.strftime('%Y%m%d-%H%M%S')}"
    candidate = directory / f"{base}.csv"
    suffix = 2
    while True:
        try:
            handle = candidate.open("x", encoding="utf-8-sig", newline="")
        except FileExistsError:
            candidate = directory / f"{base}-{suffix}.csv"
            suffix += 1
            continue
        return candidate, handle


def export_to_file(kind: str, content: str) -> Path:
    """Write ``content`` to ``<tool folder>/data/exports/fleet-{kind}-{ts}.csv``.

    ``kind`` becomes part of the filename, so only a single safe path segment
    is accepted. The directory is created on demand. If a file with the same
    second-stamp already exists, a ``-2``/``-3``... suffix is used rather than
    overwriting it.
    """
    path, handle = open_export_file(kind)
    with handle:
        handle.write(content)
    return path


def export_summary(detail_path: Path | str, content: str) -> Path:
    """Write ``<detail stem>.summary.csv`` next to a sample export file.

    Returns the summary path (e.g. ``fleet-samples-20261220-024917.csv`` ->
    ``fleet-samples-20261220-024917.summary.csv``). The summary is written with
    the same UTF-8 BOM / CRLF-safe handling as :func:`export_to_file`.
    """
    detail = Path(detail_path)
    path = detail.with_name(f"{detail.stem}.summary.csv")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            handle.write(content)
    except Exception:
        # Never leave a half-written summary next to a complete detail CSV.
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return path
