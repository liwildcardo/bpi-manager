"""FastAPI application: fleet/global REST routes, SSE event stream, static UI.

Per-device operations live in :mod:`bpi_vif_manager.webapp.device_api` and are
mounted under ``/api/devices/{device_id}``; this module keeps the fleet-level
and global routes. Every response is enveloped as ``{"ok": true, "data": ...}``
or ``{"ok": false, "error": {"message": ..., "code": ...}}``. Long operations
return ``{"job_id": ...}`` and report through ``/api/events``.
"""

from __future__ import annotations

import asyncio
import math
import threading
import time
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, Query
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from bpi_vif_manager.webapp import exporter, localfs
from bpi_vif_manager.webapp.device_api import build_device_router, err, ok
from bpi_vif_manager.webapp.devices import DeviceRecord
from bpi_vif_manager.webapp.fleet import (
    DEFAULT_MONITOR_INTERVAL_S,
    DeviceNotFound,
    FleetManager,
)
from bpi_vif_manager.webapp.probes import ProbeTargets
from bpi_vif_manager.webapp.session import SessionError
from bpi_vif_manager.webapp.shutdown_guard import ShutdownGuard
from bpi_vif_manager.webapp.single_instance import APP_ID

MONITOR_DEFAULT_WINDOW_S = 300.0
MONITOR_DEFAULT_BUCKET_S = 5.0

# ---------------------------------------------------------------------------
# Request bodies (fleet-level routes)
# ---------------------------------------------------------------------------


class LanguageBody(BaseModel):
    lang: str


class ScopeBody(BaseModel):
    ids: list[str]


class DeviceCreateBody(BaseModel):
    host: str
    username: str = "root"
    password: str = ""
    name: str = ""


class DeviceUpdateBody(BaseModel):
    host: str | None = None
    username: str | None = None
    password: str | None = None
    name: str | None = None


class DeviceTestBody(BaseModel):
    host: str
    username: str = "root"
    password: str = ""


_PROBE_TARGET_DEFAULTS = ProbeTargets()


class MonitorTargetsBody(BaseModel):
    """Probe targets; defaults mirror probes.ProbeTargets() exactly.

    ``dns`` is a domain name resolved through the router's default resolver,
    not a DNS server address.
    """

    dut: str = _PROBE_TARGET_DEFAULTS.dut
    wan: str = _PROBE_TARGET_DEFAULTS.wan
    dns: str = _PROBE_TARGET_DEFAULTS.dns
    http_url: str = _PROBE_TARGET_DEFAULTS.http_url


class MonitorConfigBody(BaseModel):
    interval_s: float = DEFAULT_MONITOR_INTERVAL_S
    targets: MonitorTargetsBody = Field(default_factory=MonitorTargetsBody)


class FleetExportBody(BaseModel):
    """Body of ``POST /api/fleet/export``: one scope-wide CSV export."""

    kind: str
    from_: float = Field(alias="from")
    to: float
    client_type: str = "all"


class FleetSimStartBody(BaseModel):
    """Body of ``POST /api/fleet/sim/start``: fan out one simulation start."""

    client_type: Literal["wired", "wireless"] = "wired"
    url: str
    rate_limit_mbps: float = Field(default=1.0, ge=0.1)
    indices: list[int] | Literal["all"] = "all"


class FleetSimStopBody(BaseModel):
    """Body of ``POST /api/fleet/sim/stop``: one client type across the scope."""

    client_type: Literal["wired", "wireless"] = "wired"


# ---------------------------------------------------------------------------
# Inventory views
# ---------------------------------------------------------------------------


def _device_view(fleet: FleetManager, rec: DeviceRecord) -> dict:
    """Device row returned by the inventory routes (never includes the password).

    ``online`` is read from the fleet's probe cache (kept warm by the launcher),
    so listing devices never blocks on a socket.
    """
    return {
        "id": rec.id,
        "host": rec.host,
        "username": rec.username,
        "name": rec.name,
        "online": fleet.online_cached(rec.id),
    }


def _export_samples(
    fleet: FleetManager,
    store: Any,
    device_ids: list[str],
    start: float,
    end: float,
    client_type: str,
) -> dict:
    """Build the sample CSV + summary CSV for one export; return the job result."""
    rows = store.query(device_ids, start, end)
    if client_type != "all":
        rows = [row for row in rows if row.get("client_type") == client_type]
    # Export-time name snapshot: device_id stays the stable key, while the
    # device_name column shows the device's CURRENT name rather than the name
    # that was stored with the sample when it was recorded. Look each name up
    # once per export so all rows of a device agree.
    names: dict[str, str] = {}
    for device_id in device_ids:
        try:
            names[device_id] = fleet.get(device_id).name
        except DeviceNotFound:
            continue  # removed since the request snapshot: keep the stored name
    exported: list[dict] = []
    for row in rows:
        item = dict(row)
        stored_name = item.get("device_name", "")
        item["device_name"] = names.get(str(item.get("device_id", "")), stored_name)
        exported.append(item)
    path = exporter.export_to_file("samples", exporter.sample_csv(exported))
    summary_path = exporter.export_summary(path, exporter.summary_csv(exported))
    return {"path": str(path), "rows": len(exported), "summary_path": str(summary_path)}


def _export_events(
    fleet: FleetManager,
    device_ids: list[str],
    start: float,
    end: float,
) -> dict:
    """Filter the log history to the export scope + range and write the events CSV."""
    scope = set(device_ids)
    selected: list[dict] = []
    for event in fleet.events.history():
        if event.get("type") != "log" or event.get("device_id") not in scope:
            continue
        try:
            ts = float(event.get("ts"))
        except (TypeError, ValueError):
            continue
        if start <= ts <= end:
            selected.append(event)
    path = exporter.export_to_file("events", exporter.events_csv(selected))
    return {"path": str(path), "rows": len(selected), "summary_path": None}


def create_app(fleet: FleetManager) -> FastAPI:
    app = FastAPI(title="BPi VIF Manager Web", docs_url=None, redoc_url=None)
    app.state.fleet = fleet
    app.state.on_shutdown_hook = None  # set by the launcher to stop uvicorn

    def guarded(fn, *args, **kwargs):
        """Run a fleet call, mapping expected failures to the error envelope."""
        try:
            return ok(fn(*args, **kwargs))
        except DeviceNotFound as e:
            return err(str(e), code="not_found")
        except SessionError as e:
            return err(str(e))
        except Exception as e:  # noqa: BLE001
            return err(str(e) or e.__class__.__name__)

    # ------------------------------------------------------------------
    # Fleet state, scope & language
    # ------------------------------------------------------------------

    @app.get("/api/fleet/state")
    def fleet_state() -> JSONResponse:
        return guarded(fleet.state_snapshot)

    @app.post("/api/fleet/scope")
    def fleet_scope(body: ScopeBody) -> JSONResponse:
        return guarded(fleet.set_scope, body.ids)

    @app.post("/api/language")
    def language(body: LanguageBody) -> JSONResponse:
        fleet.set_language(body.lang)
        return ok({"language": fleet.language})

    @app.get("/api/jobs/{job_id}")
    def job_status(job_id: str) -> JSONResponse:
        job = fleet.jobs.get(job_id)
        if job is None:
            return err("unknown job", code="not_found")
        return ok(job.snapshot())

    # ------------------------------------------------------------------
    # Device inventory
    # ------------------------------------------------------------------

    def _list_devices() -> list[dict]:
        return [_device_view(fleet, rec) for rec in fleet.records()]

    def _add_device(body: DeviceCreateBody) -> dict:
        rec = fleet.add_device(
            host=body.host.strip(),
            username=body.username.strip(),
            password=body.password,
            name=body.name,
        )
        return _device_view(fleet, rec)

    def _update_device(device_id: str, changes: dict[str, Any]) -> dict:
        rec = fleet.update_device(device_id, **changes)
        return _device_view(fleet, rec)

    def _remove_device(device_id: str) -> dict:
        return {"job_id": fleet.remove_device(device_id).id}

    def _test_device(body: DeviceTestBody) -> dict:
        job = fleet.test_connection(body.host.strip(), body.username.strip(), body.password)
        return {"job_id": job.id}

    @app.get("/api/devices")
    def list_devices() -> JSONResponse:
        return guarded(_list_devices)

    @app.post("/api/devices")
    def create_device(body: DeviceCreateBody) -> JSONResponse:
        return guarded(_add_device, body)

    @app.post("/api/devices/test")
    def test_device(body: DeviceTestBody) -> JSONResponse:
        return guarded(_test_device, body)

    @app.patch("/api/devices/{device_id}")
    def update_device(device_id: str, body: DeviceUpdateBody) -> JSONResponse:
        changes = body.model_dump(exclude_unset=True)
        # Keep the old connect form's trimming for the stored credentials too.
        for key in ("host", "username"):
            if changes.get(key) is not None:
                changes[key] = changes[key].strip()
        return guarded(_update_device, device_id, changes)

    @app.delete("/api/devices/{device_id}")
    def delete_device(device_id: str) -> JSONResponse:
        return guarded(_remove_device, device_id)

    # ------------------------------------------------------------------
    # Per-device operations (mounted under /api/devices/{device_id})
    # ------------------------------------------------------------------

    app.include_router(build_device_router(fleet))

    # ------------------------------------------------------------------
    # Scope action: fleet-wide simulation fan-out (bounded at four devices)
    # ------------------------------------------------------------------

    @app.post("/api/fleet/sim/start")
    def fleet_sim_start(body: FleetSimStartBody) -> JSONResponse:
        def _start() -> dict:
            job = fleet.fanout(
                "fleet_sim_start",
                lambda s: {
                    **s.simulation_start(
                        body.client_type, body.url, body.rate_limit_mbps, body.indices
                    ),
                    "started_at": time.time(),
                },
            )
            return {"job_id": job.id}

        return guarded(_start)

    @app.post("/api/fleet/sim/stop")
    def fleet_sim_stop(body: FleetSimStopBody) -> JSONResponse:
        def _stop() -> dict:
            job = fleet.fanout(
                "fleet_sim_stop",
                lambda s: s.simulation_stop(body.client_type),
            )
            return {"job_id": job.id}

        return guarded(_stop)

    # ------------------------------------------------------------------
    # Fleet-level monitor: config + historical samples
    # ------------------------------------------------------------------

    def _monitor_unavailable() -> JSONResponse:
        return err("monitor is not available", code="monitor_unavailable")

    @app.get("/api/monitor/config")
    def get_monitor_config() -> JSONResponse:
        return guarded(lambda: fleet.monitor_config)

    @app.post("/api/monitor/config")
    def post_monitor_config(body: MonitorConfigBody) -> JSONResponse:
        if fleet.monitor_store is None or fleet.sampler is None:
            return _monitor_unavailable()
        if not math.isfinite(body.interval_s):
            return err("interval_s must be a finite number", code="invalid_config")
        targets = ProbeTargets(
            dut=body.targets.dut.strip(),
            wan=body.targets.wan.strip(),
            dns=body.targets.dns.strip(),
            http_url=body.targets.http_url.strip(),
        )
        # fleet clamps interval_s to >= 1 s, persists it and applies it live.
        return guarded(fleet.set_monitor_config, body.interval_s, targets)

    @app.get("/api/monitor/samples")
    def monitor_samples(
        devices: str = "",
        from_: float | None = Query(default=None, alias="from"),
        to: float | None = None,
        bucket: float = MONITOR_DEFAULT_BUCKET_S,
    ) -> JSONResponse:
        store = fleet.monitor_store
        if store is None:
            return _monitor_unavailable()
        known_ids = {rec.id for rec in fleet.records()}
        requested: list[str] = []
        for raw in devices.split(","):
            device_id = raw.strip()
            if device_id and device_id in known_ids and device_id not in requested:
                requested.append(device_id)
        if not requested:
            # Never fall back to "all devices": an explicit, known device list
            # is required so one request can never read every sample point.
            return ok([])
        now = time.time()
        start = now - MONITOR_DEFAULT_WINDOW_S if from_ is None else from_
        end = now if to is None else to
        if not (math.isfinite(start) and math.isfinite(end) and math.isfinite(bucket)):
            return err("from, to and bucket must be finite numbers", code="invalid_query")
        try:
            rows = store.query(requested, start, end, bucket)
        except Exception as e:  # noqa: BLE001
            return err(str(e) or e.__class__.__name__)
        return ok(rows)

    # ------------------------------------------------------------------
    # Unified export (scope action): samples CSV + summary CSV, events CSV
    # ------------------------------------------------------------------

    @app.post("/api/fleet/export")
    def fleet_export(body: FleetExportBody) -> JSONResponse:
        if body.kind not in ("samples", "events"):
            return err("kind must be 'samples' or 'events'", code="invalid_export")
        if body.client_type not in ("all", "wired", "wireless"):
            return err(
                "client_type must be 'all', 'wired' or 'wireless'", code="invalid_export"
            )
        start = float(body.from_)
        end = float(body.to)
        if not (math.isfinite(start) and math.isfinite(end)):
            return err("from and to must be finite numbers", code="invalid_export")
        if start > end:
            return err("from must not be greater than to", code="invalid_export")
        # Scope is snapshotted once, while handling the request: a later scope
        # change must not alter an export whose job was already accepted.
        device_ids = fleet.scope()
        kind = body.kind
        client_type = body.client_type
        store = fleet.monitor_store if kind == "samples" else None
        if kind == "samples" and store is None:
            return _monitor_unavailable()

        def _submit_export() -> dict:
            if kind == "samples":
                job = fleet.jobs.submit(
                    "export",
                    lambda _job: _export_samples(
                        fleet, store, device_ids, start, end, client_type
                    ),
                )
            else:
                job = fleet.jobs.submit(
                    "export",
                    lambda _job: _export_events(fleet, device_ids, start, end),
                )
            return {"job_id": job.id}

        return guarded(_submit_export)

    # ------------------------------------------------------------------
    # Local filesystem browsing (global)
    # ------------------------------------------------------------------

    @app.get("/api/fs/dirs")
    def fs_dirs(path: str | None = None) -> JSONResponse:
        if path is None or not path.strip():
            return ok({"roots": localfs.list_roots()})
        try:
            return ok(localfs.list_dirs(path.strip()))
        except OSError as e:
            return err(str(e) or e.__class__.__name__, code="fs_dirs", status_code=404)

    # ------------------------------------------------------------------
    # Shutdown lifecycle (explicit exit + tab-close goodbye guard)
    # ------------------------------------------------------------------

    def _cleanup_and_stop() -> None:
        # Device cleanup can block on network I/O and must never hang the
        # request or the graceful-shutdown sequence (callers run this in a
        # background thread). Mark stopping first: a double-click probing
        # /api/ping during cleanup must not reuse this dying instance.
        app.state.shutdown_guard.begin_stopping()
        sampler = fleet.sampler
        if sampler is not None:
            try:
                sampler.stop()
            except Exception:  # noqa: BLE001 - cleanup must continue
                pass
        try:
            fleet.shutdown_all()
        finally:
            hook = getattr(app.state, "on_shutdown_hook", None)
            if hook is not None:
                hook()

    app.state.shutdown_guard = ShutdownGuard(_cleanup_and_stop)

    @app.post("/api/shutdown")
    def shutdown() -> JSONResponse:
        threading.Thread(target=_cleanup_and_stop, daemon=True).start()
        return ok({"stopping": True})

    @app.get("/api/ping")
    def ping() -> JSONResponse:
        # Instance discovery (launcher reuse check) and a (re)loading page
        # both mean "this instance is wanted": abort any pending auto-shutdown.
        guard = app.state.shutdown_guard
        guard.cancel()
        return ok({"app": APP_ID, "stopping": guard.stopping})

    @app.post("/api/hello")
    def hello() -> JSONResponse:
        app.state.shutdown_guard.cancel()
        return ok({"hello": True})

    @app.post("/api/goodbye")
    def goodbye() -> JSONResponse:
        app.state.shutdown_guard.schedule()
        return ok({"scheduled": True})

    # ------------------------------------------------------------------
    # SSE event stream (one aggregated stream for the whole fleet)
    # ------------------------------------------------------------------

    @app.get("/api/events")
    async def events() -> StreamingResponse:
        q = fleet.events.subscribe()
        guard = app.state.shutdown_guard

        async def gen():
            guard.client_connected()
            try:
                for past in fleet.events.history():
                    yield f"data: {json_dumps(past)}\n\n"
                while True:
                    try:
                        item = await asyncio.wait_for(q.get(), timeout=15)
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
                        continue
                    yield f"data: {json_dumps(item)}\n\n"
            finally:
                # GeneratorExit (client disconnect) or server stop lands here.
                guard.client_disconnected()
                fleet.events.unsubscribe(q)

        return StreamingResponse(
            gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # ------------------------------------------------------------------
    # Static frontend (mounted last so /api routes win)
    # ------------------------------------------------------------------

    static_dir = Path(__file__).parent / "static"
    if (static_dir / "index.html").is_file():
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")
    else:

        @app.get("/", response_class=HTMLResponse)
        def index() -> str:
            return (
                "<html><body style='font-family:sans-serif;padding:2em'>"
                "<h2>BPi VIF Manager Web</h2>"
                "<p>Frontend bundle missing: build <code>webui/</code> "
                "(<code>pnpm build</code>) into "
                "<code>src/bpi_vif_manager/webapp/static/</code>.</p>"
                "</body></html>"
            )

    return app


def json_dumps(obj: Any) -> str:
    import json

    return json.dumps(obj, ensure_ascii=False, default=str)
