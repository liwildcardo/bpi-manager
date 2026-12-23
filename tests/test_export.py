"""Unified export tests (Task 6): samples CSV + summary CSV + event-log CSV.

Everything is real except the device network layer: the fleet, inventory store,
monitor SQLite store and event bus all live on ``tmp_path`` and the export
directory is redirected there, so no user file is read or written. HTTP tests
drive the FastAPI app end to end (``POST /api/fleet/export`` -> job -> files).
"""

from __future__ import annotations

import csv
import io
import math
import re
import sqlite3
import time
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bpi_vif_manager.webapp import exporter, i18n
from bpi_vif_manager.webapp import monitor as monitor_module
from bpi_vif_manager.webapp.app import _iter_export_rows, create_app
from bpi_vif_manager.webapp.devices import DeviceStore
from bpi_vif_manager.webapp.events import EventBus
from bpi_vif_manager.webapp.fleet import FleetManager
from bpi_vif_manager.webapp.jobs import Job, JobManager
from bpi_vif_manager.webapp.monitor import SAMPLE_COLUMNS, MonitorSampler, MonitorStore

# The summary is "per (device_id, client_type, index)" plus the six metrics
# named in the task brief.
SUMMARY_HEADER = [
    "device_id",
    "client_type",
    "index",
    "samples",
    "avg_rx_bps",
    "avg_tx_bps",
    "avg_rssi",
    "disconnect_count",
    "wan_ok_rate",
]
EVENT_HEADER = ["ts", "device_id", "level", "text"]


# ---------------------------------------------------------------------------
# Helpers / fixtures
# ---------------------------------------------------------------------------


def _header(content: str) -> list[str]:
    return next(csv.reader(io.StringIO(content, newline="")))


def _parse_csv(content: str) -> list[dict[str, str]]:
    reader = csv.reader(io.StringIO(content, newline=""))
    header = next(reader)
    return [dict(zip(header, row, strict=True)) for row in reader]


def _sample(device_id: str, ts: float, **overrides) -> dict:
    """A monitor sample row as ``MonitorStore.query`` returns it (subset)."""
    row = {
        "ts": ts,
        "device_id": device_id,
        "device_host": "10.0.0.1",
        "device_name": "router-a",
        "client_type": "wireless",
        "index": 0,
        "iface": "phy1-sta0",
        "mac": "02:00:00:00:00:01",
        "state": "online",
        "ip": "10.0.0.2",
        "rx_bps": None,
        "tx_bps": None,
        "rssi": None,
        "ping_wan_loss": None,
    }
    row.update(overrides)
    return row


def _log(device_id: str, ts: float, text: str, level: str = "INFO") -> dict:
    return {
        "type": "log",
        "ts": ts,
        "device_id": device_id,
        "level": level,
        "text": text,
    }


def _device_store(tmp_path) -> DeviceStore:
    return DeviceStore(
        path=tmp_path / "devices.json",
        encrypt=lambda password: "enc:" + password.encode("utf-8").hex(),
        decrypt=lambda cipher: bytes.fromhex(cipher.removeprefix("enc:")).decode("utf-8"),
    )


def _bare_fleet(tmp_path) -> FleetManager:
    """A real fleet with no monitor attached and a probe that never dials out."""
    events = EventBus()
    return FleetManager(
        events, JobManager(events), _device_store(tmp_path), probe=lambda host: False
    )


def _wait_job(client: TestClient, job_id: str, timeout: float = 5.0) -> dict:
    deadline = time.time() + timeout
    data: dict = {}
    while time.time() < deadline:
        body = client.get(f"/api/jobs/{job_id}").json()
        assert body["ok"], body
        data = body["data"]
        if data["state"] in ("done", "error"):
            return data
        time.sleep(0.01)
    raise AssertionError(f"job {job_id} stuck: {data}")


class ExportApi:
    """Bundle handed to tests: test client + real fleet + attached monitor store."""

    def __init__(
        self,
        client: TestClient,
        fleet: FleetManager,
        monitor_store: MonitorStore,
        device_a: str,
        device_b: str,
        export_dir: Path,
    ) -> None:
        self.client = client
        self.fleet = fleet
        self.monitor_store = monitor_store
        self.device_a = device_a
        self.device_b = device_b
        self.export_dir = export_dir


@pytest.fixture(autouse=True)
def _isolated_export_env(tmp_path, monkeypatch):
    """Never read/write the real user config or ``~/.bpi-fleet/exports``."""
    monkeypatch.setattr(i18n, "config_path", lambda: tmp_path / "bpi-vif-manager.json")
    monkeypatch.setattr(exporter, "EXPORT_DIR", tmp_path / "exports")


@pytest.fixture
def api(tmp_path) -> ExportApi:
    events = EventBus()
    fleet = FleetManager(
        events,
        JobManager(events),
        _device_store(tmp_path),
        probe=lambda host: False,
    )
    monitor_store = MonitorStore(tmp_path / "monitor.sqlite")
    sampler = MonitorSampler(fleet, monitor_store)
    fleet.attach_monitor(monitor_store, sampler)
    client = TestClient(create_app(fleet))
    created = client.post("/api/devices", json={"host": "10.0.0.1", "name": "router-a"}).json()
    assert created["ok"] is True, created
    device_a = created["data"]["id"]
    created = client.post("/api/devices", json={"host": "10.0.0.2", "name": "router-b"}).json()
    assert created["ok"] is True, created
    device_b = created["data"]["id"]
    try:
        yield ExportApi(client, fleet, monitor_store, device_a, device_b, tmp_path / "exports")
    finally:
        sampler.stop()
        monitor_store.close()


def _export(
    api: ExportApi,
    *,
    kind: str = "samples",
    start: float,
    end: float,
    client_type: str = "all",
) -> dict:
    """POST /api/fleet/export and wait for the job; return the finished job."""
    body = api.client.post(
        "/api/fleet/export",
        json={"kind": kind, "from": start, "to": end, "client_type": client_type},
    ).json()
    assert body["ok"] is True, body
    assert set(body["data"]) == {"job_id"}
    return _wait_job(api.client, body["data"]["job_id"])


# ---------------------------------------------------------------------------
# CSV builders (pure functions)
# ---------------------------------------------------------------------------


def test_sample_csv_header_is_stable():
    # SAMPLE_COLUMNS already carries device_name once: the export header is
    # exactly that tuple, never SAMPLE_COLUMNS + ("device_name",).
    assert "device_name" in SAMPLE_COLUMNS

    content = exporter.sample_csv(
        [
            _sample(
                "dev-a",
                1_700_000_000.0,
                device_name="router-a",
                rx_bps=12.5,
                dns_ok=True,
            )
        ]
    )
    header = _header(content)
    assert header == list(SAMPLE_COLUMNS)
    assert header.count("device_name") == 1
    assert len(set(header)) == len(header)
    # BOM belongs to the file encoding, not to the returned CSV text.
    assert not content.startswith("\ufeff")

    rows = _parse_csv(content)
    assert len(rows) == 1
    assert len(rows[0]) == len(SAMPLE_COLUMNS)
    assert rows[0]["ts"] == "1700000000.0"
    assert rows[0]["device_id"] == "dev-a"
    assert rows[0]["device_name"] == "router-a"
    assert rows[0]["rx_bps"] == "12.5"
    assert rows[0]["dns_ok"] == "True"

    # No rows still yields the stable header (and nothing else).
    empty = exporter.sample_csv([])
    assert _header(empty) == list(SAMPLE_COLUMNS)
    assert _parse_csv(empty) == []


def test_sample_csv_escapes_commas():
    content = exporter.sample_csv(
        [_sample("dev-a", 1.0, device_name='lab, "north"', client_type="wireless")]
    )
    # RFC-4180: the field containing a comma is wrapped in quotes and its own
    # quotes are doubled.
    assert '"lab, ""north"""' in content
    assert content.count("\r\n") == 2  # header + one row, no bare LFs/extra lines
    rows = _parse_csv(content)
    assert rows[0]["device_name"] == 'lab, "north"'
    assert rows[0]["client_type"] == "wireless"


def test_summary_groups_by_device_and_client():
    rows = [
        _sample(
            "dev-a",
            1.0,
            client_type="wireless",
            index=0,
            rx_bps=100.0,
            tx_bps=50.0,
            rssi=-40,
            state="online",
            ping_wan_loss=0.0,
        ),
        _sample(
            "dev-a",
            2.0,
            client_type="wireless",
            index=0,
            rx_bps=300.0,
            tx_bps=150.0,
            rssi=-60,
            state="online",
            ping_wan_loss=0.0,
        ),
        # No probe reading / no rates: excluded from the averages, not zero.
        _sample("dev-a", 3.0, client_type="wireless", index=0, state="online"),
        _sample(
            "dev-a",
            4.0,
            client_type="wired",
            index=1,
            rx_bps=10.0,
            state="online",
            ping_wan_loss=0.0,
        ),
        _sample(
            "dev-a",
            5.0,
            client_type="wired",
            index=1,
            rx_bps=30.0,
            state="disconnect",
            ping_wan_loss=1.0,
        ),
        _sample(
            "dev-a",
            6.0,
            client_type="wireless",
            index=1,
            rx_bps=1.0,
            tx_bps=2.0,
            rssi=-70,
            state="offline",
            ping_wan_loss=1.0,
        ),
        _sample(
            "dev-b",
            7.0,
            client_type="wireless",
            index=0,
            rssi=-70,
            state="offline",
            ping_wan_loss=1.0,
        ),
    ]
    content = exporter.summary_csv(rows)
    assert _header(content) == SUMMARY_HEADER
    parsed = _parse_csv(content)
    assert len(parsed) == 4
    groups = {(row["device_id"], row["client_type"], row["index"]): row for row in parsed}
    assert set(groups) == {
        ("dev-a", "wireless", "0"),
        ("dev-a", "wireless", "1"),
        ("dev-a", "wired", "1"),
        ("dev-b", "wireless", "0"),
    }

    # wireless/0: three samples; rates/rssi average only the non-null readings;
    # WAN success rate is 2/2 over samples that actually have a WAN reading.
    group = groups[("dev-a", "wireless", "0")]
    assert group["samples"] == "3"
    assert float(group["avg_rx_bps"]) == pytest.approx(200.0)
    assert float(group["avg_tx_bps"]) == pytest.approx(100.0)
    assert float(group["avg_rssi"]) == pytest.approx(-50.0)
    assert group["disconnect_count"] == "0"
    assert float(group["wan_ok_rate"]) == pytest.approx(1.0)

    # wired/1: two samples, one disconnect, one WAN-ok of two readings.
    group = groups[("dev-a", "wired", "1")]
    assert group["samples"] == "2"
    assert float(group["avg_rx_bps"]) == pytest.approx(20.0)
    assert group["avg_tx_bps"] == ""
    assert group["avg_rssi"] == ""
    assert group["disconnect_count"] == "1"
    assert float(group["wan_ok_rate"]) == pytest.approx(0.5)

    # wireless/1 was never disconnected; dev-b/wireless/0 has no WAN ok reading.
    assert groups[("dev-a", "wireless", "1")]["disconnect_count"] == "0"
    group = groups[("dev-b", "wireless", "0")]
    assert group["samples"] == "1"
    assert group["avg_rx_bps"] == ""
    assert group["avg_tx_bps"] == ""
    assert float(group["avg_rssi"]) == pytest.approx(-70.0)
    assert group["disconnect_count"] == "0"
    assert float(group["wan_ok_rate"]) == pytest.approx(0.0)

    empty = exporter.summary_csv([])
    assert _header(empty) == SUMMARY_HEADER
    assert _parse_csv(empty) == []


def test_summary_weights_rollup_rows_by_time():
    """B4: 60 s rollup rows count as twelve 5 s samples in every summary metric."""
    rows = [
        # index 0: old minute at 50 Mbps + one recent 5 s sample at 100 Mbps.
        _sample(
            "dev-a",
            60.0,
            index=0,
            rx_bps=50.0,
            state="online",
            ping_wan_loss=0.0,
            _bucket_s=60.0,
        ),
        _sample(
            "dev-a",
            120.0,
            index=0,
            rx_bps=100.0,
            state="disconnect",
            ping_wan_loss=1.0,
            _bucket_s=5.0,
        ),
        # index 1: an old disconnected minute (12 weight) + a recent online row.
        _sample(
            "dev-a",
            60.0,
            index=1,
            iface="phy1-sta1",
            rx_bps=0.0,
            state="disconnect",
            ping_wan_loss=None,
            _bucket_s=60.0,
        ),
        _sample(
            "dev-a",
            120.0,
            index=1,
            iface="phy1-sta1",
            rx_bps=10.0,
            state="online",
            ping_wan_loss=0.0,
            _bucket_s=5.0,
        ),
    ]
    parsed = _parse_csv(exporter.summary_csv(rows))
    assert len(parsed) == 2
    group0, group1 = parsed
    assert group0["index"] == "0" and group1["index"] == "1"

    # 12 five-second equivalents for the old minute + 1 for the recent sample.
    assert group0["samples"] == "13"
    assert float(group0["avg_rx_bps"]) == pytest.approx(round((12 * 50.0 + 100.0) / 13.0, 2))
    assert group0["disconnect_count"] == "1"  # only the recent 5 s row
    assert float(group0["wan_ok_rate"]) == pytest.approx(round(12.0 / 13.0, 4))

    assert group1["samples"] == "13"
    assert float(group1["avg_rx_bps"]) == pytest.approx(round(10.0 / 13.0, 2))
    assert group1["disconnect_count"] == "12"  # the old minute weights 12
    # Only the recent row has a WAN reading, so the weighted rate is 1/1.
    assert float(group1["wan_ok_rate"]) == pytest.approx(1.0)

    # Rows without a bucket tag (direct builder callers / old fixtures) still
    # count as one 5 s sample each.
    plain = _parse_csv(exporter.summary_csv([_sample("dev-a", 1.0, rx_bps=50.0)]))[0]
    assert plain["samples"] == "1"


def test_events_csv_formats_columns():
    ts = 1_700_000_000.0
    events = [
        _log("dev-a", ts, 'hello, "world"', level="INFO"),
        _log("dev-b", ts + 1.0, "line1\nline2", level="WARN"),
    ]
    content = exporter.events_csv(events)
    assert _header(content) == EVENT_HEADER
    parsed = _parse_csv(content)
    assert len(parsed) == 2
    assert parsed[0]["ts"] == datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
    assert parsed[0]["device_id"] == "dev-a"
    assert parsed[0]["level"] == "INFO"
    assert parsed[0]["text"] == 'hello, "world"'
    assert parsed[1]["ts"] == datetime.fromtimestamp(ts + 1.0).strftime("%Y-%m-%d %H:%M:%S")
    assert parsed[1]["device_id"] == "dev-b"
    assert parsed[1]["level"] == "WARN"
    assert parsed[1]["text"] == "line1\nline2"
    # Comma/quote text is RFC-4180 quoted; embedded newline stays inside quotes.
    assert '"hello, ""world"""' in content

    empty = exporter.events_csv([])
    assert _header(empty) == EVENT_HEADER
    assert _parse_csv(empty) == []

    # Missing attributes become empty cells; a non-numeric ts is passed through.
    minimal = _parse_csv(
        exporter.events_csv([{"type": "log", "ts": "2026-12-20T00:00:00", "device_id": "dev-a"}])
    )
    assert minimal == [{"ts": "2026-12-20T00:00:00", "device_id": "dev-a", "level": "", "text": ""}]


# ---------------------------------------------------------------------------
# export_to_file
# ---------------------------------------------------------------------------


def test_export_to_file_writes_utf8_bom_and_unique_names(tmp_path, monkeypatch):
    target = tmp_path / "nested" / "exports"
    monkeypatch.setattr(exporter, "EXPORT_DIR", target)

    content = "a,b\r\n1,2\r\n"
    first = exporter.export_to_file("samples", content)
    assert first.parent == target
    assert first.is_file()
    assert re.fullmatch(r"fleet-samples-\d{8}-\d{6}\.csv", first.name)
    raw = first.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM for Excel
    assert raw.decode("utf-8-sig") == content
    # CRLF came from the CSV builder and must not be doubled on Windows.
    assert b"\r\r\n" not in raw
    assert raw.endswith(b"1,2\r\n")

    # A second export in the same second must not overwrite the first file.
    second = exporter.export_to_file("samples", content)
    assert second != first
    assert second.is_file() and first.is_file()
    assert re.fullmatch(r"fleet-samples-\d{8}-\d{6}(-\d+)?\.csv", second.name)
    assert first.read_bytes() == second.read_bytes()

    events = exporter.export_to_file("events", "x,y\r\n")
    assert events.is_file()
    assert re.fullmatch(r"fleet-events-\d{8}-\d{6}(-\d+)?\.csv", events.name)

    # Kind is a filename component: reject anything path-like or empty.
    before = sorted(p.name for p in target.iterdir())
    for bad in ("../escape", "a/b", "a\\b", "", "samples.csv"):
        with pytest.raises(ValueError):
            exporter.export_to_file(bad, "x")
    assert sorted(p.name for p in target.iterdir()) == before


# ---------------------------------------------------------------------------
# Export endpoint: samples
# ---------------------------------------------------------------------------


def test_export_endpoint_writes_file(api, tmp_path, monkeypatch):
    # Recent base: the raw 5 s table covers the last 7 days; using "now" keeps
    # this export in the raw-resolution part of the range.
    t0 = time.time() - 120.0
    api.monitor_store.insert(
        [
            _sample(
                api.device_a,
                t0,
                device_name="sampled-a",
                rx_bps=100.0,
                tx_bps=50.0,
                rssi=-40,
                state="online",
                ping_wan_loss=0.0,
            ),
            _sample(
                api.device_a,
                t0 + 10.0,
                device_name="sampled-a",
                rx_bps=300.0,
                tx_bps=150.0,
                rssi=-60,
                state="disconnect",
                ping_wan_loss=0.0,
            ),
            _sample(
                api.device_a,
                t0 + 5.0,
                device_name="sampled-a",
                client_type="wired",
                index=1,
                iface="wcl1",
                rx_bps=20.0,
                state="offline",
            ),
            _sample(
                api.device_b,
                t0 + 1.0,
                device_name="sampled-b",
                rx_bps=200.0,
                tx_bps=80.0,
                rssi=-60,
                state="online",
                ping_wan_loss=0.0,
            ),
            # Outside [t0, t0 + 10]: never exported.
            _sample(api.device_a, t0 - 0.001, device_name="sampled-a", rx_bps=9999.0),
            _sample(api.device_b, t0 + 10.001, device_name="sampled-b", rx_bps=9999.0),
        ]
    )
    calls: list[tuple] = []
    real_iter = api.monitor_store.iter_query

    def spy(device_ids, start, end, bucket_s=5.0, *, client_type=None, chunk_size=None):
        calls.append((list(device_ids), start, end, bucket_s, client_type, chunk_size))
        return real_iter(
            device_ids, start, end, bucket_s, client_type=client_type, chunk_size=chunk_size
        )

    monkeypatch.setattr(api.monitor_store, "iter_query", spy)

    # Request handled once: only the in-scope ids and the explicit range are
    # handed to MonitorStore.iter_query (default 5 s bucket, raw part only).
    job = _export(api, kind="samples", start=t0, end=t0 + 10.0, client_type="all")
    assert calls == [
        (
            [api.device_a, api.device_b],
            t0,
            t0 + 10.0,
            5.0,
            None,
            monitor_module.EXPORT_CHUNK_SIZE,
        )
    ]
    assert job["state"] == "done", job
    assert job["kind"] == "export"
    assert job["device_id"] == ""
    result = job["result"]
    assert set(result) == {"path", "rows", "summary_path"}
    assert result["rows"] == 4

    detail = Path(result["path"])
    summary = Path(result["summary_path"])
    assert detail.is_file() and summary.is_file()
    assert detail.parent == api.export_dir == tmp_path / "exports"
    assert summary.parent == detail.parent
    assert re.fullmatch(r"fleet-samples-\d{8}-\d{6}(-\d+)?\.csv", detail.name)
    assert summary.name == f"{detail.stem}.summary.csv"

    raw = detail.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    assert _header(text) == list(SAMPLE_COLUMNS)
    rows = _parse_csv(text)
    assert [float(row["ts"]) for row in rows] == pytest.approx([t0, t0 + 1.0, t0 + 5.0, t0 + 10.0])
    assert all(
        row["device_name"] == ("router-a" if row["device_id"] == api.device_a else "router-b")
        for row in rows
    )
    assert {row["device_id"] for row in rows} == {api.device_a, api.device_b}
    assert float(rows[0]["rx_bps"]) == 100.0
    assert rows[0]["state"] == "online"
    assert rows[3]["state"] == "disconnect"
    assert rows[2]["client_type"] == "wired" and rows[2]["iface"] == "wcl1"

    summary_text = summary.read_bytes().decode("utf-8-sig")
    assert summary.read_bytes().startswith(b"\xef\xbb\xbf")
    assert _header(summary_text) == SUMMARY_HEADER
    groups = {
        (row["device_id"], row["client_type"], row["index"]): row
        for row in _parse_csv(summary_text)
    }
    assert set(groups) == {
        (api.device_a, "wireless", "0"),
        (api.device_a, "wired", "1"),
        (api.device_b, "wireless", "0"),
    }
    group = groups[(api.device_a, "wireless", "0")]
    assert group["samples"] == "2"
    assert float(group["avg_rx_bps"]) == pytest.approx(200.0)
    assert float(group["avg_tx_bps"]) == pytest.approx(100.0)
    assert float(group["avg_rssi"]) == pytest.approx(-50.0)
    assert group["disconnect_count"] == "1"
    assert float(group["wan_ok_rate"]) == pytest.approx(1.0)
    group = groups[(api.device_a, "wired", "1")]
    assert group["samples"] == "1"
    assert group["avg_tx_bps"] == ""
    assert group["avg_rssi"] == ""
    assert group["wan_ok_rate"] == ""
    group = groups[(api.device_b, "wireless", "0")]
    assert group["samples"] == "1"
    assert float(group["avg_rx_bps"]) == pytest.approx(200.0)
    assert float(group["wan_ok_rate"]) == pytest.approx(1.0)


def test_export_row_keeps_device_name_snapshot(api):
    t0 = time.time() - 120.0
    api.monitor_store.insert(
        [
            _sample(api.device_a, t0, device_name="name-when-sampled", index=0),
            _sample(
                api.device_a,
                t0 + 5.0,
                device_name="name-when-sampled",
                client_type="wired",
                index=1,
                iface="wcl1",
            ),
        ]
    )
    renamed = api.client.patch(
        f"/api/devices/{api.device_a}", json={"name": "renamed-before-export"}
    ).json()
    assert renamed["ok"] is True, renamed
    assert renamed["data"]["name"] == "renamed-before-export"

    job = _export(api, kind="samples", start=t0 - 1.0, end=t0 + 10.0, client_type="all")
    assert job["state"] == "done", job
    assert job["result"]["rows"] == 2
    rows = _parse_csv(Path(job["result"]["path"]).read_text(encoding="utf-8-sig"))
    # Export-time snapshot: the current name wins over the sampled name, while
    # device_id stays the stable identifier and row order/ts are untouched.
    assert [row["index"] for row in rows] == ["0", "1"]
    assert {row["device_name"] for row in rows} == {"renamed-before-export"}
    assert {row["device_id"] for row in rows} == {api.device_a}
    assert [float(row["ts"]) for row in rows] == pytest.approx([t0, t0 + 5.0])
    # The export must not rewrite persisted samples.
    stored = api.monitor_store.query([api.device_a], t0 - 1.0, t0 + 10.0)
    assert {row["device_name"] for row in stored} == {"name-when-sampled"}


def test_export_endpoint_filters_client_type(api, monkeypatch):
    t0 = time.time() - 120.0
    api.monitor_store.insert(
        [
            _sample(api.device_a, t0, client_type="wireless", index=0, rx_bps=100.0),
            _sample(api.device_a, t0 + 5.0, client_type="wireless", index=0, rx_bps=300.0),
            _sample(
                api.device_a,
                t0 + 1.0,
                client_type="wired",
                index=1,
                iface="wcl1",
                rx_bps=20.0,
            ),
            _sample(
                api.device_b,
                t0 + 2.0,
                client_type="wireless",
                index=0,
                rx_bps=200.0,
                device_name="sampled-b",
            ),
        ]
    )
    pushed_filters: list[str | None] = []
    real_iter = api.monitor_store.iter_query

    def spy(device_ids, start, end, bucket_s=5.0, *, client_type=None, chunk_size=None):
        pushed_filters.append(client_type)
        return real_iter(
            device_ids, start, end, bucket_s, client_type=client_type, chunk_size=chunk_size
        )

    monkeypatch.setattr(api.monitor_store, "iter_query", spy)

    wired = _export(api, kind="samples", start=t0 - 1.0, end=t0 + 10.0, client_type="wired")
    assert wired["state"] == "done", wired
    wired_rows = _parse_csv(Path(wired["result"]["path"]).read_text(encoding="utf-8-sig"))
    assert wired["result"]["rows"] == 1
    assert [(row["client_type"], row["index"]) for row in wired_rows] == [("wired", "1")]
    assert float(wired_rows[0]["rx_bps"]) == 20.0
    wired_groups = _parse_csv(Path(wired["result"]["summary_path"]).read_text(encoding="utf-8-sig"))
    assert {(row["device_id"], row["client_type"], row["index"]) for row in wired_groups} == {
        (api.device_a, "wired", "1")
    }

    wireless = _export(api, kind="samples", start=t0 - 1.0, end=t0 + 10.0, client_type="wireless")
    assert wireless["state"] == "done", wireless
    assert wireless["result"]["rows"] == 3
    assert Path(wireless["result"]["path"]) != Path(wired["result"]["path"])
    wireless_rows = _parse_csv(Path(wireless["result"]["path"]).read_text(encoding="utf-8-sig"))
    assert {row["client_type"] for row in wireless_rows} == {"wireless"}
    assert {row["device_id"] for row in wireless_rows} == {api.device_a, api.device_b}
    wireless_groups = _parse_csv(
        Path(wireless["result"]["summary_path"]).read_text(encoding="utf-8-sig")
    )
    assert {(row["device_id"], row["client_type"], row["index"]) for row in wireless_groups} == {
        (api.device_a, "wireless", "0"),
        (api.device_b, "wireless", "0"),
    }
    assert all(row["client_type"] == "wireless" for row in wireless_groups)
    # The client filter is pushed into SQL, not applied after loading all rows.
    assert pushed_filters == ["wired", "wireless"]


def test_export_uses_scope_snapshot_and_tolerates_removal(api, monkeypatch):
    t0 = time.time() - 120.0
    api.monitor_store.insert(
        [
            _sample(api.device_a, t0, device_name="sampled-a"),
            _sample(api.device_b, t0 + 1.0, device_name="sampled-b", device_host="10.0.0.2"),
        ]
    )
    pending: list[tuple[Job, object]] = []
    real_submit = api.fleet.jobs.submit

    def defer(kind, fn, device_id=""):
        if kind != "export":
            return real_submit(kind, fn, device_id)
        job = Job(kind, device_id=device_id)
        pending.append((job, fn))
        return job

    monkeypatch.setattr(api.fleet.jobs, "submit", defer)
    body = api.client.post(
        "/api/fleet/export",
        json={"kind": "samples", "from": t0 - 1.0, "to": t0 + 10.0, "client_type": "all"},
    ).json()
    assert body["ok"] is True, body
    assert len(pending) == 1
    job, fn = pending[0]
    assert job.id == body["data"]["job_id"]

    # The scope narrows (and device A is removed) after the request was
    # accepted but before the queued job runs.
    removed = api.client.delete(f"/api/devices/{api.device_a}").json()
    assert removed["ok"] is True, removed
    removal = _wait_job(api.client, removed["data"]["job_id"])
    assert removal["state"] == "done", removal
    assert api.client.get("/api/fleet/state").json()["data"]["scope"] == [api.device_b]

    result = fn(job)
    assert result["rows"] == 2
    rows = _parse_csv(Path(result["path"]).read_text(encoding="utf-8-sig"))
    by_device = {row["device_id"]: row for row in rows}
    assert set(by_device) == {api.device_a, api.device_b}
    # A removed device keeps its stored sampled name; the live device gets its
    # current export-time name.
    assert by_device[api.device_a]["device_name"] == "sampled-a"
    assert by_device[api.device_b]["device_name"] == "router-b"


def test_export_empty_scope_writes_header_only(api):
    t0 = 1_700_000_400.0
    api.monitor_store.insert([_sample(api.device_a, t0)])
    api.fleet.events.publish(_log(api.device_a, t0, "should-not-be-exported"))
    assert api.client.post("/api/fleet/scope", json={"ids": []}).json() == {
        "ok": True,
        "data": [],
    }

    samples = _export(api, kind="samples", start=t0 - 5.0, end=t0 + 5.0)
    assert samples["state"] == "done", samples
    assert samples["result"]["rows"] == 0
    detail = Path(samples["result"]["path"])
    summary = Path(samples["result"]["summary_path"])
    assert detail.is_file() and summary.is_file()
    assert _header(detail.read_text(encoding="utf-8-sig")) == list(SAMPLE_COLUMNS)
    assert _parse_csv(detail.read_text(encoding="utf-8-sig")) == []
    assert _header(summary.read_text(encoding="utf-8-sig")) == SUMMARY_HEADER
    assert _parse_csv(summary.read_text(encoding="utf-8-sig")) == []

    events = _export(api, kind="events", start=t0 - 5.0, end=t0 + 5.0)
    assert events["state"] == "done", events
    assert events["result"]["rows"] == 0
    assert events["result"]["summary_path"] is None
    event_path = Path(events["result"]["path"])
    assert _header(event_path.read_text(encoding="utf-8-sig")) == EVENT_HEADER
    assert _parse_csv(event_path.read_text(encoding="utf-8-sig")) == []


# ---------------------------------------------------------------------------
# Export endpoint: events
# ---------------------------------------------------------------------------


def test_events_csv_filters_by_device(api):
    """Events are read from the persisted table and filtered by scope + range."""
    t0 = 1_700_000_500.0
    mixed = [
        _log(api.device_a, t0, "a-boundary-start", level="INFO"),
        _log(api.device_b, t0 + 5.0, "b-not-in-scope", level="WARN"),
        _log(api.device_a, t0 + 6.0, "a-mid", level="ERROR"),
        _log(api.device_a, t0 + 10.0, "a-boundary-end", level="DEBUG"),
        _log(api.device_a, t0 - 0.001, "a-too-early"),
        _log(api.device_a, t0 + 10.001, "a-too-late"),
        _log("ghost", t0 + 1.0, "ghost-out-of-scope"),
        {"type": "monitor", "ts": t0 + 1.0, "device_id": api.device_a, "rows": []},
        {"type": "job", "ts": t0 + 1.0, "device_id": api.device_a, "state": "done"},
        {"type": "log", "ts": "not-a-number", "device_id": api.device_a, "text": "bad-ts"},
    ]
    # A real publish goes through the EventBus log sink into monitor.sqlite
    # (attach_monitor wired it); non-log events and bad timestamps are ignored.
    for event in mixed:
        api.fleet.events.publish(event)
    assert api.client.post("/api/fleet/scope", json={"ids": [api.device_a]}).json() == {
        "ok": True,
        "data": [api.device_a],
    }

    # client_type has no meaning for device-level event logs: it must not
    # suppress the export when the UI sends e.g. "wireless".
    job = _export(api, kind="events", start=t0, end=t0 + 10.0, client_type="wireless")
    assert job["state"] == "done", job
    result = job["result"]
    assert set(result) == {"path", "rows", "summary_path"}
    assert result["summary_path"] is None
    assert result["rows"] == 3
    path = Path(result["path"])
    assert re.fullmatch(r"fleet-events-\d{8}-\d{6}(-\d+)?\.csv", path.name)
    raw = path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    for excluded in (
        b"b-not-in-scope",
        b"a-too-early",
        b"a-too-late",
        b"ghost-out-of-scope",
        b"bad-ts",
    ):
        assert excluded not in raw
    rows = _parse_csv(raw.decode("utf-8-sig"))
    assert [row["text"] for row in rows] == [
        "a-boundary-start",
        "a-mid",
        "a-boundary-end",
    ]
    assert all(row["device_id"] == api.device_a for row in rows)
    assert [row["level"] for row in rows] == ["INFO", "ERROR", "DEBUG"]
    assert rows[0]["ts"] == datetime.fromtimestamp(t0).strftime("%Y-%m-%d %H:%M:%S")
    assert rows[2]["ts"] == datetime.fromtimestamp(t0 + 10.0).strftime("%Y-%m-%d %H:%M:%S")
    # Event exports never write a summary CSV.
    assert list(api.export_dir.glob("*.summary.csv")) == []


def test_events_export_reads_persisted_table_beyond_history_ring(api):
    """The 500-entry in-memory ring is only for SSE replay; export reads DB."""
    t0 = 1_700_000_700.0
    total = 520
    for index in range(total):
        api.fleet.events.publish(_log(api.device_a, t0 + index, f"event-{index}", level="INFO"))
    assert len(api.fleet.events.history()) == 500

    job = _export(api, kind="events", start=t0, end=t0 + total, client_type="all")
    assert job["state"] == "done", job
    assert job["result"]["rows"] == total
    rows = _parse_csv(Path(job["result"]["path"]).read_text(encoding="utf-8-sig"))
    assert [row["text"] for row in rows] == [f"event-{index}" for index in range(total)]
    fmt = "%Y-%m-%d %H:%M:%S"
    assert rows[0]["ts"] == datetime.fromtimestamp(t0).strftime(fmt)
    assert rows[-1]["ts"] == datetime.fromtimestamp(t0 + total - 1).strftime(fmt)


def test_events_export_survives_store_reopen(api, tmp_path):
    """A fresh MonitorStore on the same file (a restart) still exports events."""
    t0 = 1_700_000_760.0
    api.fleet.events.publish(_log(api.device_a, t0, "survives-restart", level="WARN"))
    api.monitor_store.close()

    reopened = MonitorStore(tmp_path / "monitor.sqlite")
    try:
        api.fleet.attach_monitor(reopened, api.fleet.sampler)
        job = _export(api, kind="events", start=t0 - 5.0, end=t0 + 5.0, client_type="all")
        assert job["state"] == "done", job
        assert job["result"]["rows"] == 1
        rows = _parse_csv(Path(job["result"]["path"]).read_text(encoding="utf-8-sig"))
        assert [(row["device_id"], row["text"], row["level"]) for row in rows] == [
            (api.device_a, "survives-restart", "WARN")
        ]
    finally:
        reopened.close()


def test_export_events_reads_persisted_table_in_range(api):
    """Events are exported from the persisted monitor table for the scope/range."""
    t0 = 1_700_000_600.0
    api.fleet.events.publish(_log(api.device_a, t0, "first", level="INFO"))
    api.fleet.events.publish(_log(api.device_b, t0 + 1.0, "second", level="WARN"))
    api.fleet.events.publish({"type": "scope", "ids": [api.device_a]})

    job = _export(api, kind="events", start=t0 - 5.0, end=t0 + 5.0, client_type="all")
    assert job["state"] == "done", job
    assert job["result"]["rows"] == 2
    path = Path(job["result"]["path"])
    rows = _parse_csv(path.read_text(encoding="utf-8-sig"))
    assert [(row["device_id"], row["text"]) for row in rows] == [
        (api.device_a, "first"),
        (api.device_b, "second"),
    ]


# ---------------------------------------------------------------------------
# Error envelopes / constraints
# ---------------------------------------------------------------------------


def test_export_without_monitor(tmp_path):
    fleet = _bare_fleet(tmp_path)
    client = TestClient(create_app(fleet))
    created = client.post("/api/devices", json={"host": "10.0.0.1", "name": "router-a"}).json()
    assert created["ok"] is True, created
    device_id = created["data"]["id"]
    t0 = 1_700_000_700.0
    fleet.events.publish(_log(device_id, t0, "hello-without-monitor"))

    payload = {"kind": "samples", "from": t0 - 5.0, "to": t0 + 5.0, "client_type": "all"}
    body = client.post("/api/fleet/export", json=payload).json()
    assert body["ok"] is False
    assert body["error"]["code"] == "monitor_unavailable"
    assert body["error"]["message"]
    assert fleet.jobs.active_jobs() == []

    # Event logs do not depend on the monitor store.
    events = client.post(
        "/api/fleet/export",
        json={"kind": "events", "from": t0 - 5.0, "to": t0 + 5.0, "client_type": "all"},
    ).json()
    assert events["ok"] is True, events
    job = _wait_job(client, events["data"]["job_id"])
    assert job["state"] == "done", job
    assert job["result"]["rows"] == 1
    assert job["result"]["summary_path"] is None
    path = Path(job["result"]["path"])
    assert path.is_file() and path.parent == tmp_path / "exports"
    assert _parse_csv(path.read_text(encoding="utf-8-sig"))[0]["text"] == "hello-without-monitor"


def test_export_rejects_invalid_kind_and_client_type(api):
    for payload in (
        {"kind": "summary", "from": 0.0, "to": 1.0, "client_type": "all"},
        {"kind": "samples", "from": 0.0, "to": 1.0, "client_type": "bluetooth"},
    ):
        body = api.client.post("/api/fleet/export", json=payload).json()
        assert body["ok"] is False, body
        assert body["error"]["code"] == "invalid_export"
        assert body["error"]["message"]
    assert api.fleet.jobs.active_jobs() == []
    assert not api.export_dir.exists() or not any(api.export_dir.iterdir())


@pytest.mark.parametrize(
    "raw",
    [
        '{"kind": "samples", "from": NaN, "to": 10, "client_type": "all"}',
        '{"kind": "samples", "from": 0, "to": Infinity, "client_type": "all"}',
        '{"kind": "samples", "from": 20, "to": 10, "client_type": "all"}',
        '{"kind": "events", "from": 20, "to": 10, "client_type": "all"}',
    ],
)
def test_export_rejects_invalid_range(api, raw):
    response = api.client.post(
        "/api/fleet/export", content=raw, headers={"content-type": "application/json"}
    )
    body = response.json()
    assert body["ok"] is False, body
    assert body["error"]["code"] == "invalid_export"
    assert body["error"]["message"]
    assert api.fleet.jobs.active_jobs() == []
    assert not api.export_dir.exists() or not any(api.export_dir.iterdir())


def test_export_never_contains_device_password(api):
    secret = "s3cret-export-password"
    created = api.client.post(
        "/api/devices",
        json={
            "host": "10.0.0.99",
            "username": "root",
            "password": secret,
            "name": "secret-router",
        },
    ).json()
    assert created["ok"] is True, created
    device_id = created["data"]["id"]
    t0 = time.time() - 120.0
    api.monitor_store.insert([_sample(device_id, t0, device_name="secret-router", rx_bps=10.0)])
    api.fleet.events.publish(_log(device_id, t0, "connect attempt"))

    paths: list[Path] = []
    for kind in ("samples", "events"):
        job = _export(api, kind=kind, start=t0 - 5.0, end=t0 + 5.0, client_type="all")
        assert job["state"] == "done", job
        result = job["result"]
        paths.append(Path(result["path"]))
        if result["summary_path"] is not None:
            paths.append(Path(result["summary_path"]))
    assert len(paths) == 3
    for path in paths:
        assert path.is_file()
        assert secret.encode("utf-8") not in path.read_bytes()


# ---------------------------------------------------------------------------
# Final fix wave C/F: >7-day range uses the 1-minute rollup; export streams
# ---------------------------------------------------------------------------


def test_export_includes_rollup_older_than_raw_retention(api):
    """A 10-day-old sample (rolled into samples_1m) is in a 14-day export."""
    now = time.time()
    old_ts = now - 10 * 86400.0
    recent_ts = now - 90.0
    api.monitor_store.insert(
        [
            _sample(
                api.device_a,
                old_ts,
                device_name="sampled-old",
                rx_bps=50.0,
                state="online",
                ping_wan_loss=0.0,
            ),
            _sample(
                api.device_a,
                recent_ts,
                device_name="sampled-recent",
                rx_bps=100.0,
                state="online",
                ping_wan_loss=0.0,
            ),
        ]
    )
    # Roll the expired raw row into samples_1m and delete it from raw, exactly
    # like the hourly prune does before this export runs.
    pruned = api.monitor_store.prune(now)
    assert pruned["raw_deleted"] >= 1
    # The expired raw row is gone; the recent raw row is still at 5 s resolution.
    assert api.monitor_store.query([api.device_a], 0.0, old_ts + 5.0, bucket_s=5) == []

    job = _export(
        api,
        kind="samples",
        start=now - 14 * 86400.0,
        end=now,
        client_type="all",
    )
    assert job["state"] == "done", job
    assert job["result"]["rows"] == 2
    rows = _parse_csv(Path(job["result"]["path"]).read_text(encoding="utf-8-sig"))
    raw_floor = now - monitor_module.RAW_RETENTION_S
    old_rows = [row for row in rows if float(row["ts"]) < raw_floor]
    recent_rows = [row for row in rows if float(row["ts"]) >= raw_floor]
    assert len(old_rows) == 1 and len(recent_rows) == 1
    assert float(old_rows[0]["ts"]) == pytest.approx(math.floor(old_ts / 60.0) * 60.0)
    assert float(old_rows[0]["rx_bps"]) == pytest.approx(50.0)
    assert old_rows[0]["client_type"] == "wireless" and old_rows[0]["index"] == "0"
    # The recent part keeps raw 5 s resolution (not rounded to a minute bucket).
    assert float(recent_rows[0]["ts"]) == pytest.approx(recent_ts)
    assert float(recent_rows[0]["rx_bps"]) == pytest.approx(100.0)
    # The summary covers both parts in the same pass, weighted by bucket width:
    # the old minute is 12 five-second equivalents, the recent raw row is 1.
    summary = _parse_csv(Path(job["result"]["summary_path"]).read_text(encoding="utf-8-sig"))
    assert len(summary) == 1
    assert summary[0]["samples"] == "13"
    assert float(summary[0]["avg_rx_bps"]) == pytest.approx(round((12 * 50.0 + 100.0) / 13.0, 2))
    assert float(summary[0]["wan_ok_rate"]) == pytest.approx(1.0)


def test_export_streams_rows_in_chunks_and_accumulates_summary(api, monkeypatch):
    """Chunked cursor iteration feeds both the detail CSV and the summary."""
    t0 = time.time() - 120.0
    api.monitor_store.insert(
        [
            _sample(
                api.device_a,
                t0 + index * 5.0,
                index=0,
                rx_bps=float(index),
                state="online",
                ping_wan_loss=0.0,
            )
            for index in range(11)
        ]
    )
    monkeypatch.setattr(monitor_module, "EXPORT_CHUNK_SIZE", 2)
    chunks: list[int | None] = []
    real_iter = api.monitor_store.iter_query

    def spy(device_ids, start, end, bucket_s=5.0, *, client_type=None, chunk_size=None):
        chunks.append(chunk_size)
        return real_iter(
            device_ids, start, end, bucket_s, client_type=client_type, chunk_size=chunk_size
        )

    monkeypatch.setattr(api.monitor_store, "iter_query", spy)
    job = _export(api, kind="samples", start=t0 - 10.0, end=t0 + 100.0, client_type="all")
    assert job["state"] == "done", job
    assert chunks == [2]  # the whole range is recent -> raw part only
    assert job["result"]["rows"] == 11
    rows = _parse_csv(Path(job["result"]["path"]).read_text(encoding="utf-8-sig"))
    assert [float(row["rx_bps"]) for row in rows] == [float(index) for index in range(11)]
    assert [float(row["ts"]) for row in rows] == pytest.approx(
        [t0 + index * 5.0 for index in range(11)]
    )
    summary = _parse_csv(Path(job["result"]["summary_path"]).read_text(encoding="utf-8-sig"))
    assert summary[0]["samples"] == "11"
    assert float(summary[0]["avg_rx_bps"]) == pytest.approx(5.0)


def test_export_summary_failure_removes_detail_csv(api, monkeypatch):
    """M13: a throwing export_summary must not leave a detail CSV behind."""
    t0 = time.time() - 60.0
    api.monitor_store.insert([_sample(api.device_a, t0, rx_bps=10.0)])

    def boom(detail_path, content):
        raise OSError("disk full writing summary")

    monkeypatch.setattr(exporter, "export_summary", boom)
    job = _export(api, kind="samples", start=t0 - 10.0, end=t0 + 30.0)
    assert job["state"] == "error"
    assert "disk full writing summary" in job["error"]["message"]
    assert list(api.export_dir.glob("fleet-samples-*.csv")) == []


class _RecordingQueryStore:
    """Minimal store stand-in recording each (start, end, bucket) chunk query."""

    def __init__(self, rows: list[dict]) -> None:
        self.rows = rows
        self.calls: list[tuple[float, float, float]] = []

    def iter_query(
        self,
        device_ids,
        start,
        end,
        bucket_s=5.0,
        *,
        client_type=None,
        chunk_size=None,
    ):
        self.calls.append((float(start), float(end), float(bucket_s)))
        for row in self.rows:
            if start <= row["ts"] <= end:
                yield row


def test_export_range_split_is_minute_aligned_without_boundary_overlap():
    """The bucket containing the retention floor is read once, from the rollup."""
    # raw_floor = now - 7d = 30.0, which falls inside the minute bucket [0, 60).
    now = 7 * 86400.0 + 30.0
    rows = [
        _sample("dev-a", 0.0, rx_bps=10.0),
        _sample("dev-a", 30.0, rx_bps=20.0),
        _sample("dev-a", 35.0, rx_bps=30.0),
        _sample("dev-a", 60.0, rx_bps=40.0),
        _sample("dev-a", 65.0, rx_bps=50.0),
    ]
    store = _RecordingQueryStore(rows)

    # 14-day-style range: rollup covers bucket 0, raw starts at minute 1 (60.0).
    rows_out = list(_iter_export_rows(store, ["dev-a"], 0.0, 65.0, "all", now=now))
    assert store.calls == [(0.0, 0.0, 60.0), (60.0, 65.0, 5.0)]
    assert [row["ts"] for row in rows_out] == [0.0, 60.0, 65.0]
    # The 30 s/35 s rows are represented by the whole-minute rollup row only.
    assert 30.0 not in [row["ts"] for row in rows_out]

    # A range that starts at/after the retention floor uses raw resolution
    # only, even when it starts inside the boundary minute (30.0..65.0).
    store.calls.clear()
    raw_only = list(_iter_export_rows(store, ["dev-a"], 30.0, 65.0, "all", now=now))
    assert store.calls == [(30.0, 65.0, 5.0)]
    assert [row["ts"] for row in raw_only] == [30.0, 35.0, 60.0, 65.0]

    # The client_type filter is forwarded to both parts of a straddling range.
    store.calls.clear()
    filters: list[str | None] = []

    def spy_iter(device_ids, start, end, bucket_s=5.0, *, client_type=None, chunk_size=None):
        filters.append(client_type)
        return _RecordingQueryStore(rows).iter_query(
            device_ids, start, end, bucket_s, client_type=client_type, chunk_size=chunk_size
        )

    store.iter_query = spy_iter  # type: ignore[method-assign]
    list(_iter_export_rows(store, ["dev-a"], 0.0, 65.0, "wired", now=now))
    assert filters == ["wired", "wired"]


def test_export_rollup_start_floors_non_aligned_from_and_tags_bucket_width():
    """M1/B4: a from inside a rollup bucket keeps that bucket; rows carry _bucket_s."""
    # raw_floor = now - 7d = 130.0 → the boundary bucket is [120, 180).
    now = 7 * 86400.0 + 130.0
    rows = [_sample("dev-a", 0.0, rx_bps=10.0)]
    store = _RecordingQueryStore(rows)

    # from=50.0 is inside bucket [0, 60): the rollup row is stamped 0.0 and must
    # not be dropped just because 0.0 < 50.0.
    out = list(_iter_export_rows(store, ["dev-a"], 50.0, 65.0, "all", now=now))
    assert store.calls == [(0.0, 65.0, 60.0)]
    assert [row["ts"] for row in out] == [0.0]
    assert out[0]["_bucket_s"] == monitor_module.ROLLUP_BUCKET_S

    # Raw rows are tagged with the raw bucket width for time-weighted summaries.
    raw_store = _RecordingQueryStore([_sample("dev-a", 140.0, rx_bps=20.0)])
    raw_out = list(_iter_export_rows(raw_store, ["dev-a"], 140.0, 150.0, "all", now=now))
    assert raw_store.calls == [(140.0, 150.0, 5.0)]
    assert raw_out[0]["_bucket_s"] == monitor_module.DEFAULT_BUCKET_S


# ---------------------------------------------------------------------------
# Client monitoring Markdown report API
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("explicit_targets", [False, True], ids=["shared-scope", "explicit-scope"])
def test_monitor_report_uses_accepted_scope_and_range(api, monkeypatch, explicit_targets):
    from bpi_vif_manager.webapp import app as app_module
    from bpi_vif_manager.webapp.monitor_report import ReportResult
    from bpi_vif_manager.webapp.report_model import ClientIdentity

    clock = {"now": 2_000_000_000.0}
    monkeypatch.setattr(app_module.time, "time", lambda: clock["now"])
    start = clock["now"] - 100.0
    end = clock["now"]
    initial_scope = api.device_b if explicit_targets else api.device_a
    assert api.client.post("/api/fleet/scope", json={"ids": [initial_scope]}).json()["ok"]
    mount_id = api.monitor_store.observe_mounts(
        api.device_a,
        "wireless",
        [ClientIdentity(0, "02:00:00:00:00:0a", radio="radio0", ssid="lab")],
        observed_at=start,
        source="created",
        complete=False,
    )[0]
    api.monitor_store.insert(
        [
            _sample(
                api.device_a,
                clock["now"] - 30.0,
                device_name="router-a",
                ip="198.51.100.2",
                report_mount_id=mount_id,
                report_observed_at=clock["now"] - 30.0,
            )
        ]
    )

    pending: list[tuple[Job, object]] = []
    real_submit = api.fleet.jobs.submit

    def defer(kind, fn, device_id=""):
        if kind != "monitor_report":
            return real_submit(kind, fn, device_id)
        job = Job(kind, device_id=device_id)
        pending.append((job, fn))
        return job

    monkeypatch.setattr(api.fleet.jobs, "submit", defer)
    payload = {"client_type": "wireless", "from": start, "to": end}
    if explicit_targets:
        payload["device_ids"] = [api.device_a, api.device_a]
    body = api.client.post("/api/fleet/monitor-report", json=payload).json()
    assert body["ok"] is True, body
    assert set(body["data"]) == {"job_id"}
    assert len(pending) == 1
    assert api.fleet.scope() == [initial_scope]
    job, fn = pending[0]
    assert job.id == body["data"]["job_id"]

    # Changes after acceptance cannot affect the queued report.
    assert api.client.post("/api/fleet/scope", json={"ids": [api.device_b]}).json()["ok"]
    assert api.client.patch(f"/api/devices/{api.device_a}", json={"name": "renamed-late"}).json()[
        "ok"
    ]
    clock["now"] = end + 3600.0
    api.monitor_store.insert(
        [
            _sample(
                api.device_a,
                end + 10.0,
                device_name="renamed-late",
                ip="203.0.113.99",
                report_mount_id=mount_id,
                report_observed_at=end + 10.0,
            )
        ]
    )

    result = fn(job)
    ReportResult(**result)
    assert set(result) == {
        "path",
        "mounts",
        "raw_samples",
        "rollup_rows",
        "attempts",
        "report_from",
        "report_to",
        "verdict",
        "passed_clients",
        "failed_clients",
        "inconclusive_clients",
        "dut_verdicts",
        "html_path",
        "readouts",
    }
    assert result["mounts"] == 1 and result["raw_samples"] == 1
    assert result["report_from"] == start and result["report_to"] == end
    text = Path(result["path"]).read_text(encoding="utf-8")
    assert "router-a" in text and "renamed-late" not in text
    assert "router-b" not in text and "203.0.113.99" not in text


def test_monitor_report_validation_and_empty_result(api, tmp_path):
    from bpi_vif_manager.webapp import app as app_module

    now = 2_000_000_000.0
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(app_module.time, "time", lambda: now)
    try:
        assert api.client.post("/api/fleet/scope", json={"ids": []}).json()["ok"]
        empty_scope = api.client.post(
            "/api/fleet/monitor-report", json={"client_type": "all"}
        ).json()
        assert empty_scope["ok"] is False
        assert empty_scope["error"]["code"] == "empty_report_scope"

        partial = api.client.post(
            "/api/fleet/monitor-report", json={"client_type": "all", "from": now - 10}
        ).json()
        assert partial["ok"] is False
        assert partial["error"]["code"] == "invalid_report_range"

        assert api.client.post("/api/fleet/scope", json={"ids": [api.device_a]}).json()["ok"]
        for payload in (
            {"client_type": "all", "from": 200, "to": 100},
            {"client_type": "all", "from": now + 100, "to": now + 200},
            {"client_type": "bluetooth"},
        ):
            body = api.client.post("/api/fleet/monitor-report", json=payload).json()
            assert body["ok"] is False, body
            assert body["error"]["code"] in ("invalid_report_range", "invalid_report_request")

        raw = '{"client_type":"all","from":NaN,"to":200}'
        nan_body = api.client.post(
            "/api/fleet/monitor-report", content=raw, headers={"content-type": "application/json"}
        ).json()
        assert nan_body["ok"] is False
        assert nan_body["error"]["code"] == "invalid_report_range"

        start, end = now - 20.0, now - 10.0
        accepted = api.client.post(
            "/api/fleet/monitor-report",
            json={"client_type": "all", "from": start, "to": end},
        ).json()
        assert accepted["ok"] is True, accepted
        job = _wait_job(api.client, accepted["data"]["job_id"])
        assert job["state"] == "done", job
        assert job["result"]["mounts"] == 0 and job["result"]["raw_samples"] == 0
        assert job["result"]["report_from"] == start and job["result"]["report_to"] == end
        report_path = Path(job["result"]["path"])
        assert report_path.parent == api.export_dir
        assert "暂无可用监控数据" in report_path.read_text(encoding="utf-8")

        bare = _bare_fleet(tmp_path / "bare")
        bare_client = TestClient(create_app(bare))
        created = bare_client.post("/api/devices", json={"host": "10.0.0.1", "name": "bare"}).json()
        assert created["ok"] is True
        unavailable = bare_client.post(
            "/api/fleet/monitor-report", json={"client_type": "all"}
        ).json()
        assert unavailable["ok"] is False
        assert unavailable["error"]["code"] == "monitor_unavailable"

        monkeypatch.setattr(
            api.monitor_store,
            "report_snapshot",
            lambda: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")),
        )
        read_failure = api.client.post(
            "/api/fleet/monitor-report", json={"client_type": "all"}
        ).json()
        assert read_failure["ok"] is False
        assert read_failure["error"]["code"] == "monitor_unavailable"
    finally:
        monkeypatch.undo()


def test_monitor_report_default_includes_history_outside_current_mount(api, monkeypatch):
    from bpi_vif_manager.webapp import app as app_module
    from bpi_vif_manager.webapp.report_model import ClientIdentity

    now = 2_000_000_000.0
    monkeypatch.setattr(app_module.time, "time", lambda: now)
    assert api.client.post("/api/fleet/scope", json={"ids": [api.device_a]}).json()["ok"]
    api.monitor_store.observe_mounts(
        api.device_a,
        "wireless",
        [ClientIdentity(0, "02:00:00:00:00:0a")],
        observed_at=now - 100.0,
        source="created",
        complete=False,
    )
    api.monitor_store.insert(
        [
            _sample(
                api.device_a,
                now - 3600.0,
                device_name="router-a",
                ip="198.51.100.77",
                report_mount_id=None,
                report_observed_at=None,
            )
        ]
    )
    accepted = api.client.post("/api/fleet/monitor-report", json={"client_type": "wireless"}).json()
    assert accepted["ok"] is True, accepted
    job = _wait_job(api.client, accepted["data"]["job_id"])
    assert job["state"] == "done", job
    assert job["result"]["raw_samples"] == 1
    assert job["result"]["report_from"] == now - 30 * 86400.0
    assert job["result"]["report_to"] == now
    text = Path(job["result"]["path"]).read_text(encoding="utf-8")
    assert "198.51.100.77" in text


def test_monitor_report_resolves_default_export_directory(api, tmp_path, monkeypatch):
    from bpi_vif_manager.webapp import app as app_module

    runtime_data = tmp_path / "runtime-data"
    monkeypatch.setattr(exporter, "EXPORT_DIR", None)
    monkeypatch.setattr(exporter, "data_dir", lambda: runtime_data)
    monkeypatch.setattr(app_module.time, "time", lambda: 2_000_000_000.0)
    assert api.client.post("/api/fleet/scope", json={"ids": [api.device_a]}).json()["ok"]
    body = api.client.post(
        "/api/fleet/monitor-report",
        json={"client_type": "all", "from": 1_999_999_980.0, "to": 2_000_000_000.0},
    ).json()
    assert body["ok"] is True, body
    job = _wait_job(api.client, body["data"]["job_id"])
    assert job["state"] == "done", job
    report_path = Path(job["result"]["path"])
    assert report_path.parent == runtime_data / "exports"
    assert report_path.is_file()


def test_monitor_report_freezes_probe_targets_and_range_mode(api, monkeypatch):
    from bpi_vif_manager.webapp import app as app_module
    from bpi_vif_manager.webapp.monitor_report import ReportResult
    from bpi_vif_manager.webapp.probes import ProbeTargets

    accepted_targets = ProbeTargets(
        dut="", wan="198.51.100.1", dns="example.test", http_url="http://example.test/health"
    )
    monkeypatch.setattr(app_module.time, "time", lambda: 2_000_000_000.0)
    api.fleet.set_monitor_config(5.0, accepted_targets)
    assert api.client.post("/api/fleet/scope", json={"ids": [api.device_a]}).json()["ok"]
    pending = []
    real_submit = api.fleet.jobs.submit

    def defer(kind, fn, device_id=""):
        if kind != "monitor_report":
            return real_submit(kind, fn, device_id)
        job = Job(kind, device_id=device_id)
        pending.append((job, fn))
        return job

    captured = {}

    def capture_write(store, request, directory, *, cancelled):
        captured["request"] = request
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / "captured.md"
        path.write_text("captured", encoding="utf-8")
        return ReportResult(
            path=str(path),
            mounts=0,
            raw_samples=0,
            rollup_rows=0,
            attempts=0,
            report_from=request.start,
            report_to=request.end,
        )

    monkeypatch.setattr(api.fleet.jobs, "submit", defer)
    monkeypatch.setattr(app_module, "write_monitor_report", capture_write)
    body = api.client.post(
        "/api/fleet/monitor-report",
        json={"client_type": "all", "from": 1_999_999_900.0, "to": 1_999_999_990.0},
    ).json()
    assert body["ok"] is True, body
    api.fleet.set_monitor_config(
        9.0,
        ProbeTargets(dut="203.0.113.1", wan="203.0.113.2", dns="", http_url=""),
    )
    job, fn = pending[0]
    fn(job)
    request = captured["request"]
    assert request.probe_targets == accepted_targets
    assert request.range_mode == "custom"


def test_monitor_report_job_returns_html_path_and_data_summary(api):
    assert api.client.post("/api/fleet/scope", json={"ids": [api.device_a]}).json()["ok"]
    body = api.client.post("/api/fleet/monitor-report", json={"client_type": "all"}).json()
    assert body["ok"] is True, body
    job = _wait_job(api.client, body["data"]["job_id"])
    assert job["state"] == "done", job
    result = job["result"]
    assert result["verdict"] == "inconclusive"
    assert result["passed_clients"] == 0
    assert result["failed_clients"] == 0
    assert result["inconclusive_clients"] == 0
    assert result["dut_verdicts"] == [
        {
            "device_id": api.device_a,
            "device_name": "router-a",
            "status": "inconclusive",
            "passed": 0,
            "failed": 0,
            "inconclusive": 0,
        }
    ]
    text = Path(result["path"]).read_text(encoding="utf-8")
    assert result["html_path"].endswith(".html")
    assert text.startswith("# 监控报告")
    assert "失败" not in text and "通过" not in text and "待确认" not in text
    assert "failed_clients" in result


def test_open_report_rejects_paths_outside_export_html_allowlist(api, tmp_path, monkeypatch):
    from bpi_vif_manager.webapp import app as app_module

    export_dir = api.export_dir
    export_dir.mkdir(parents=True, exist_ok=True)
    valid = export_dir / "fleet-monitor-report-valid.html"
    valid.write_text("report", encoding="utf-8")
    outside = tmp_path / "outside.html"
    outside.write_text("outside", encoding="utf-8")
    non_html = export_dir / "fleet-monitor-report-valid.md"
    non_html.write_text("markdown", encoding="utf-8")
    opened = []
    monkeypatch.setattr(app_module.localfs, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(app_module.localfs.os, "startfile", lambda path: None)
    real_open = app_module.localfs.open_local_report

    def open_and_record(path):
        result = real_open(path)
        opened.append(str(path))
        return result

    monkeypatch.setattr(app_module, "open_local_report", open_and_record, raising=False)

    invalid_paths = [
        str(outside),
        "fleet-monitor-report-valid.html",
        str(non_html),
        str(export_dir / "fleet-monitor-report-missing.html"),
    ]
    for path in invalid_paths:
        body = api.client.post("/api/fleet/monitor-report/open", json={"path": path}).json()
        assert body["ok"] is False, body
    assert opened == []

    body = api.client.post("/api/fleet/monitor-report/open", json={"path": str(valid)}).json()
    assert body["ok"] is True and body["data"] == {"opened": True}
    assert opened == [str(valid)]


def test_open_report_false_or_browser_error_is_reported(api, tmp_path, monkeypatch):
    from bpi_vif_manager.webapp import app as app_module

    export_dir = api.export_dir
    export_dir.mkdir(parents=True, exist_ok=True)
    valid = export_dir / "fleet-monitor-report-valid.html"
    valid.write_text("report", encoding="utf-8")
    monkeypatch.setattr(app_module.localfs, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(app_module, "open_local_report", lambda path: False, raising=False)
    body = api.client.post("/api/fleet/monitor-report/open", json={"path": str(valid)}).json()
    assert body["ok"] is False

    import webbrowser

    def broken_browser(path):
        raise webbrowser.Error("no browser")

    monkeypatch.setattr(app_module, "open_local_report", broken_browser, raising=False)
    body = api.client.post("/api/fleet/monitor-report/open", json={"path": str(valid)}).json()
    assert body["ok"] is False
