"""Unified CSV export helpers: sample rows, per-client summary and event logs.

The builders are pure functions over plain dicts so they can be unit-tested
without a fleet; the route (``POST /api/fleet/export``) gathers the rows over
the current scope and runs them inside a job.

Formats
-------
* ``sample_csv``: header is exactly :data:`monitor.SAMPLE_COLUMNS` (which
  already contains ``device_name`` once), one row per sample point.
* ``summary_csv``: one row per ``(device_id, client_type, index)`` with
  ``samples``, ``avg_rx_bps``, ``avg_tx_bps``, ``avg_rssi``,
  ``disconnect_count`` and ``wan_ok_rate``. Averages skip missing readings
  (``None``) instead of treating them as zero and are rounded to 2 decimals;
  ``disconnect_count`` counts samples whose cached client state is
  ``"disconnect"``; ``wan_ok_rate`` is the fraction of samples with a WAN ping
  reading (``ping_wan_loss is not None``) whose loss is below 1.0, rounded to
  4 decimals. A metric with no underlying reading is written as an empty cell.
* ``events_csv``: ``ts, device_id, level, text``. ``ts`` is rendered as an
  ISO-ish local timestamp (``YYYY-MM-DD HH:MM:SS``) from the event's epoch
  seconds; a non-numeric ``ts`` is passed through unchanged. Callers filter
  event history before calling this builder.
* ``export_to_file``: writes under ``~/.bpi-fleet/exports`` as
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
from typing import Any

from bpi_vif_manager.webapp.monitor import SAMPLE_COLUMNS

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
# ``~/.bpi-fleet/exports`` at call time; tests point it at a temp directory.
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


def sample_csv(rows: list[dict]) -> str:
    """Return the samples CSV text; header is ``SAMPLE_COLUMNS`` as-is.

    ``device_name`` is already part of ``SAMPLE_COLUMNS`` (the sampler stores
    it with every row), so it must not be appended a second time. Missing
    columns become empty cells.
    """
    out = [[row.get(column, "") for column in SAMPLE_COLUMNS] for row in rows]
    return _csv_text(SAMPLE_COLUMNS, out)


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


def _numbers(rows: list[dict], column: str) -> list[float]:
    """Numeric, finite readings for ``column``; ``None``/blank/non-numeric skipped."""
    values: list[float] = []
    for row in rows:
        value = row.get(column)
        if value is None or value == "" or isinstance(value, bool):
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(number):
            values.append(number)
    return values


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _rounded(value: float | None, digits: int) -> float | str:
    return "" if value is None else round(value, digits)


def _is_disconnect(row: dict) -> bool:
    return str(row.get("state") or "").strip().lower() == "disconnect"


def _wan_ok_rate(rows: list[dict]) -> float | str:
    """Share of WAN-probed samples with loss < 1.0; empty if nothing was probed.

    Samples without a ``ping_wan_loss`` reading (probe unavailable) are not
    counted as attempts, so a probe outage neither helps nor hurts the rate.
    """
    attempts = 0
    successes = 0
    for row in rows:
        value = row.get("ping_wan_loss")
        if value is None or value == "" or isinstance(value, bool):
            continue
        try:
            loss = float(value)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(loss):
            continue
        attempts += 1
        if loss < 1.0:
            successes += 1
    if attempts == 0:
        return ""
    return round(successes / attempts, 4)


def summary_csv(rows: list[dict]) -> str:
    """Return the per-client summary CSV text.

    Rows are grouped by ``(device_id, client_type, index)`` and emitted in a
    deterministic order (device id, client type, index). ``rx_bps``/``tx_bps``/
    ``rssi`` averages ignore missing readings; ``disconnect_count`` counts
    samples in state ``"disconnect"``; ``wan_ok_rate`` is defined in
    :func:`_wan_ok_rate`.
    """
    groups: dict[tuple[str, str, int | str], list[dict]] = {}
    for row in rows:
        device_id = "" if row.get("device_id") is None else str(row.get("device_id"))
        client_type = "" if row.get("client_type") is None else str(row.get("client_type"))
        key = (device_id, client_type, _index_value(row.get("index")))
        groups.setdefault(key, []).append(row)

    out: list[list[Any]] = []
    for key in sorted(groups, key=_group_sort_key):
        group = groups[key]
        out.append(
            [
                key[0],
                key[1],
                key[2],
                len(group),
                _rounded(_mean(_numbers(group, "rx_bps")), 2),
                _rounded(_mean(_numbers(group, "tx_bps")), 2),
                _rounded(_mean(_numbers(group, "rssi")), 2),
                sum(1 for row in group if _is_disconnect(row)),
                _wan_ok_rate(group),
            ]
        )
    return _csv_text(SUMMARY_COLUMNS, out)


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


def events_csv(events: list[dict]) -> str:
    """Return the event-log CSV text (``ts, device_id, level, text``).

    The caller is responsible for selecting the events (``type == "log"``,
    in-scope device, time range); this builder only formats what it is given.
    """
    out: list[list[Any]] = []
    for event in events:
        out.append(
            [
                _event_ts_text(event.get("ts")),
                event.get("device_id", ""),
                event.get("level", ""),
                event.get("text", ""),
            ]
        )
    return _csv_text(EVENT_COLUMNS, out)


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------


def _export_dir() -> Path:
    if EXPORT_DIR is not None:
        return Path(EXPORT_DIR)
    return Path.home() / ".bpi-fleet" / "exports"


def _write_new_csv(path: Path, content: str) -> None:
    """Create ``path`` exclusively and write ``content`` as UTF-8 with BOM.

    ``newline=""`` is required because the CSV text already uses CRLF; text
    mode's default translation would turn it into ``\\r\\r\\n`` on Windows.
    """
    with path.open("x", encoding="utf-8-sig", newline="") as handle:
        handle.write(content)


def export_to_file(kind: str, content: str) -> Path:
    """Write ``content`` to ``~/.bpi-fleet/exports/fleet-{kind}-{ts}.csv``.

    ``kind`` becomes part of the filename, so only a single safe path segment
    is accepted. The directory is created on demand. If a file with the same
    second-stamp already exists, a ``-2``/``-3``... suffix is used rather than
    overwriting it.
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
            _write_new_csv(candidate, content)
            return candidate
        except FileExistsError:
            candidate = directory / f"{base}-{suffix}.csv"
            suffix += 1


def export_summary(detail_path: Path | str, content: str) -> Path:
    """Write ``<detail stem>.summary.csv`` next to a sample export file.

    Returns the summary path (e.g. ``fleet-samples-20261220-024917.csv`` ->
    ``fleet-samples-20261220-024917.summary.csv``). The summary is written with
    the same UTF-8 BOM / CRLF-safe handling as :func:`export_to_file`.
    """
    detail = Path(detail_path)
    path = detail.with_name(f"{detail.stem}.summary.csv")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        handle.write(content)
    return path
