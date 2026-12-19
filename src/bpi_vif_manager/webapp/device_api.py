"""Device-scoped REST routes: everything under ``/api/devices/{device_id}``.

These handlers are the former single-device routes, moved verbatim behind the
device prefix and resolved through the fleet: each handler's first line asks
``fleet.session(device_id)`` for its own :class:`DeviceSession`, so an unknown
id fails with the ``not_found`` envelope before any work starts. Request
bodies and response shapes are unchanged.
"""

from __future__ import annotations

import functools
import inspect
import shutil
import tempfile
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, File, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from bpi_vif_manager.webapp.fleet import DeviceNotFound, FleetManager
from bpi_vif_manager.webapp.session import SessionError
from bpi_vif_manager.webapp.simulation import (
    MAX_CONCURRENT,
    SimulationBusyError,
    SimulationSshError,
    SimulationToolError,
)

# ---------------------------------------------------------------------------
# Request bodies
# ---------------------------------------------------------------------------


class FanBody(BaseModel):
    mode: str


class LanIpBody(BaseModel):
    ip: str


class CreateVifBody(BaseModel):
    radio_name: str
    ssid: str
    bssid: str
    encryption: str = "none"
    key: str = ""
    count: int = 1


class DeleteVifsBody(BaseModel):
    indices: list[int] | None = None
    all: bool = False


class ReconnectBody(BaseModel):
    indices: list[int]


class CreateWiredBody(BaseModel):
    count: int = 1
    vlan_id: int | None = None


class DeleteWiredBody(BaseModel):
    indices: list[int] | None = None
    all: bool = False


class IntervalBody(BaseModel):
    target: str
    seconds: float


class CaptureBand(BaseModel):
    channel: int = 1
    bandwidth: str = "HT20"


class CaptureStartBody(BaseModel):
    save_dir: str = ""
    bands: dict[str, CaptureBand] = {}


class CaptureStopBody(BaseModel):
    iface: str | None = None
    all: bool = False


class SimulationStartBody(BaseModel):
    type: str = "download"
    url: str
    rate_limit_mbps: float = Field(default=1.0, ge=0.1)
    indices: list[int] | Literal["all"] = "all"
    client_type: Literal["wired", "wireless"] = "wired"


class SimulationStopBody(BaseModel):
    client_type: Literal["wired", "wireless"] = "wired"


class RowDeleteBody(BaseModel):
    index: int
    client_type: Literal["wired", "wireless"] = "wired"


# ---------------------------------------------------------------------------
# Envelopes
# ---------------------------------------------------------------------------


def ok(data: Any = None) -> JSONResponse:
    return JSONResponse({"ok": True, "data": data})


def err(message: str, code: str | None = None, status_code: int = 200) -> JSONResponse:
    return JSONResponse(
        {"ok": False, "error": {"message": message, "code": code}},
        status_code=status_code,
    )


def _error_envelope(e: Exception) -> JSONResponse:
    """Map an exception raised by a device route to the error envelope."""
    if isinstance(e, DeviceNotFound):
        return err(str(e), code="not_found")
    if isinstance(e, SessionError):
        return err(str(e))
    return err(str(e) or e.__class__.__name__)


def guarded(fn):
    """Wrap a device handler so failures become envelopes, never bare 500s.

    ``DeviceNotFound`` is checked before ``SessionError`` (and everything
    else): an unknown device id on any route yields
    ``{"ok": false, "error": {"message": ..., "code": "not_found"}}``.
    Both sync handlers and the async upload handler are supported.
    """

    def _handle(e: Exception) -> JSONResponse:
        return _error_envelope(e)

    if inspect.iscoroutinefunction(fn):

        @functools.wraps(fn)
        async def async_wrapper(*args, **kwargs):
            try:
                return await fn(*args, **kwargs)
            except Exception as e:  # noqa: BLE001 - envelope contract: never bare 500
                return _handle(e)

        return async_wrapper

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as e:  # noqa: BLE001 - envelope contract: never bare 500
            return _handle(e)

    return wrapper


def build_device_router(fleet: FleetManager) -> APIRouter:
    """Build the router holding every per-device operation."""
    router = APIRouter(prefix="/api/devices/{device_id}", tags=["devices"])

    # ------------------------------------------------------------------
    # Connection & state
    # ------------------------------------------------------------------

    @router.post("/connect")
    @guarded
    def connect(device_id: str) -> JSONResponse:
        _s = fleet.session(device_id)  # validate first; credentials come from the store
        job = fleet.connect_device(device_id)
        return ok({"job_id": job.id})

    @router.post("/disconnect")
    @guarded
    def disconnect(device_id: str) -> JSONResponse:
        _s = fleet.session(device_id)
        fleet.disconnect_device(device_id)
        return ok(None)

    @router.get("/state")
    @guarded
    def state(device_id: str) -> JSONResponse:
        s = fleet.session(device_id)
        return ok(s.state_snapshot())

    # ------------------------------------------------------------------
    # System
    # ------------------------------------------------------------------

    @router.get("/system/info")
    @guarded
    def system_info(device_id: str) -> JSONResponse:
        s = fleet.session(device_id)
        return ok(s.get_system_info())

    @router.post("/system/fan")
    @guarded
    def fan(device_id: str, body: FanBody) -> JSONResponse:
        s = fleet.session(device_id)
        return ok(s.set_fan_mode(body.mode))

    @router.post("/system/lan-ip")
    @guarded
    def lan_ip(device_id: str, body: LanIpBody) -> JSONResponse:
        s = fleet.session(device_id)
        try:
            job = s.apply_lan_ip(body.ip.strip())
        except SessionError as e:
            return err(str(e))
        return ok({"job_id": job.id})

    @router.post("/system/packages")
    @guarded
    async def packages(device_id: str, files: list[UploadFile] = File(...)) -> JSONResponse:
        s = fleet.session(device_id)
        tmpdir = Path(tempfile.mkdtemp(prefix="bpi-apks-"))
        paths: list[Path] = []
        for uf in files:
            name = Path(uf.filename or "pkg.apk").name
            dest = tmpdir / name
            with dest.open("wb") as f:
                shutil.copyfileobj(uf.file, f)
            paths.append(dest)

        def _run(job):
            try:
                return s._job_install_packages(job, paths)  # noqa: SLF001
            finally:
                shutil.rmtree(tmpdir, ignore_errors=True)

        job = s.jobs.submit("install_packages", _run, device_id=s.device_id)
        return ok({"job_id": job.id, "files": [p.name for p in paths]})

    # ------------------------------------------------------------------
    # Scan & wireless VIFs
    # ------------------------------------------------------------------

    @router.get("/scan")
    @guarded
    def scan(device_id: str, radio: str) -> JSONResponse:
        s = fleet.session(device_id)
        job = s.scan(radio)
        return ok({"job_id": job.id})

    @router.post("/vifs")
    @guarded
    def create_vifs(device_id: str, body: CreateVifBody) -> JSONResponse:
        s = fleet.session(device_id)
        try:
            job = s.create_vifs(
                body.radio_name,
                body.ssid,
                body.bssid,
                body.encryption,
                body.key,
                max(1, body.count),
            )
        except SessionError as e:
            return err(str(e))
        return ok({"job_id": job.id})

    @router.post("/vifs/delete")
    @guarded
    def delete_vifs(device_id: str, body: DeleteVifsBody) -> JSONResponse:
        s = fleet.session(device_id)
        if body.all:
            job = s.delete_all_vifs()
        elif body.indices:
            job = s.delete_vifs(body.indices)
        else:
            return err("no VIFs selected", code="bad_request")
        return ok({"job_id": job.id})

    @router.post("/vifs/reconnect")
    @guarded
    def reconnect_vifs(device_id: str, body: ReconnectBody) -> JSONResponse:
        s = fleet.session(device_id)
        if not body.indices:
            return err("no VIFs selected", code="bad_request")
        job = s.reconnect_vifs(body.indices)
        return ok({"job_id": job.id})

    @router.post("/vifs/refresh")
    @guarded
    def refresh_vifs(device_id: str) -> JSONResponse:
        s = fleet.session(device_id)
        return ok(s.refresh_clients())

    @router.get("/vifs/status")
    @guarded
    def vif_statuses(device_id: str) -> JSONResponse:
        s = fleet.session(device_id)
        return ok(s.cached_vif_statuses())

    # ------------------------------------------------------------------
    # Virtual wired clients
    # ------------------------------------------------------------------

    @router.post("/wired")
    @guarded
    def create_wired(device_id: str, body: CreateWiredBody) -> JSONResponse:
        s = fleet.session(device_id)
        vlan_text = "" if body.vlan_id is None else str(body.vlan_id)
        job = s.create_wired(max(1, body.count), vlan_text)
        return ok({"job_id": job.id})

    @router.post("/wired/delete")
    @guarded
    def delete_wired(device_id: str, body: DeleteWiredBody) -> JSONResponse:
        s = fleet.session(device_id)
        if body.all:
            job = s.delete_all_wired()
        elif body.indices:
            job = s.delete_wired(body.indices)
        else:
            return err("no wired clients selected", code="bad_request")
        return ok({"job_id": job.id})

    @router.post("/wired/refresh")
    @guarded
    def refresh_wired(device_id: str) -> JSONResponse:
        s = fleet.session(device_id)
        return ok(s.refresh_wired())

    @router.get("/wired/status")
    @guarded
    def wired_statuses(device_id: str) -> JSONResponse:
        s = fleet.session(device_id)
        return ok(s.cached_wired_statuses())

    @router.post("/poll/interval")
    @guarded
    def poll_interval(device_id: str, body: IntervalBody) -> JSONResponse:
        s = fleet.session(device_id)
        s.set_poll_interval(body.target, body.seconds)
        return ok(s.state_snapshot()["poll"])

    # ------------------------------------------------------------------
    # Capture
    # ------------------------------------------------------------------

    @router.post("/capture/start")
    @guarded
    def capture_start(device_id: str, body: CaptureStartBody) -> JSONResponse:
        s = fleet.session(device_id)
        bands = {name: band.model_dump() for name, band in body.bands.items()}
        return ok(s.capture_start(body.save_dir, bands))

    @router.post("/capture/stop")
    @guarded
    def capture_stop(device_id: str, body: CaptureStopBody) -> JSONResponse:
        s = fleet.session(device_id)
        return ok(s.capture_stop(body.iface, body.all))

    @router.get("/capture/status")
    @guarded
    def capture_status(device_id: str) -> JSONResponse:
        s = fleet.session(device_id)
        return ok(s.capture_statuses())

    # ------------------------------------------------------------------
    # Business simulation (large-file download)
    # ------------------------------------------------------------------

    @router.post("/simulation/start")
    @guarded
    def simulation_start(device_id: str, body: SimulationStartBody) -> JSONResponse:
        s = fleet.session(device_id)
        if body.type != "download":
            return err(s.tr("sim_unknown_type", type=body.type), code="sim_unknown_type")
        if s._lan_ip_change_in_progress():  # noqa: SLF001 - session guard check
            return err(s.tr("lan_ip_busy"))
        sim = s.simulations.get(body.client_type)
        if sim is None:
            return err(s.tr("not_connected"))
        # Pre-flight policy routes for THIS client type (spec §5.4): wired
        # uses WiredManager's 1000+N tables, wireless the wireless manager's
        # 2000+N. A failure only warns — it never blocks the start.
        preflight = s.wired_manager if body.client_type == "wired" else s.manager
        if preflight is not None:
            try:
                preflight.ensure_policy_routes()
            except Exception as e:  # noqa: BLE001 - pre-flight must not block the start
                s.log("WARN", "policy_route_failed", error=e)
        try:
            targets = s.sim_targets(body.client_type, body.indices)
            result = sim.start(targets, body.url, body.rate_limit_mbps)
        except SimulationBusyError:
            s.log("WARN", "sim_busy")
            return err(s.tr("sim_busy"), code="sim_busy")
        except SimulationToolError:
            s.log("ERROR", "sim_tool_missing")
            return err(s.tr("sim_tool_missing"), code="sim_tool_missing")
        except SimulationSshError:
            s.log("ERROR", "sim_ssh_unreachable")
            return err(s.tr("sim_ssh_unreachable"), code="sim_ssh_unreachable")
        except SessionError as e:
            return err(str(e))
        except Exception as e:  # noqa: BLE001 - envelope contract: never bare 500
            return err(str(e) or e.__class__.__name__)
        s.log("INFO", "sim_started", count=result["started"], url=body.url)
        if result["queued"]:
            s.log("INFO", "sim_queued", count=result["queued"], cap=MAX_CONCURRENT)
        return ok(result)

    @router.post("/simulation/stop")
    @guarded
    def simulation_stop(device_id: str, body: SimulationStopBody | None = None) -> JSONResponse:
        s = fleet.session(device_id)
        # Optional body: old clients post with no payload at all (wired).
        client_type = "wired" if body is None else body.client_type
        sim = s.simulations.get(client_type)
        if sim is None:
            return ok({"stopped": 0})
        result = sim.stop()
        if result["stopped"]:
            s.log("INFO", "sim_stopped", count=result["stopped"])
        return ok(result)

    @router.get("/simulation/status")
    @guarded
    def simulation_status(
        device_id: str, client_type: Literal["wired", "wireless"] = "wired"
    ) -> JSONResponse:
        s = fleet.session(device_id)
        sim = s.simulations.get(client_type)
        return ok({"running": bool(sim and sim.running), "rows": sim.rows() if sim else []})

    @router.post("/simulation/row/delete")
    @guarded
    def simulation_row_delete(device_id: str, body: RowDeleteBody) -> JSONResponse:
        s = fleet.session(device_id)
        sim = s.simulations.get(body.client_type)
        if sim is None:
            return ok({"deleted": False})
        return ok({"deleted": sim.remove_row(body.index)})

    return router
