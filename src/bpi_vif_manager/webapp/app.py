"""FastAPI application: REST commands/queries + SSE event stream + static UI.

Every response is enveloped as ``{"ok": true, "data": ...}`` or
``{"ok": false, "error": {"message": ..., "code": ...}}``. Long operations
return ``{"job_id": ...}`` and report through ``/api/events``.
"""

from __future__ import annotations

import asyncio
import shutil
import tempfile
import threading
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, File, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from bpi_vif_manager.webapp import localfs
from bpi_vif_manager.webapp.session import DeviceSession, SessionError
from bpi_vif_manager.webapp.shutdown_guard import ShutdownGuard
from bpi_vif_manager.webapp.simulation import (
    MAX_CONCURRENT,
    SimulationBusyError,
    SimulationSshError,
    SimulationToolError,
)
from bpi_vif_manager.webapp.single_instance import APP_ID

# ---------------------------------------------------------------------------
# Request bodies
# ---------------------------------------------------------------------------


class ConnectBody(BaseModel):
    host: str
    username: str = "root"
    password: str = ""


class LanguageBody(BaseModel):
    lang: str


class FanBody(BaseModel):
    mode: str


class LanIpBody(BaseModel):
    ip: str


class ScanQuery(BaseModel):
    radio: str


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


def create_app(session: DeviceSession) -> FastAPI:
    app = FastAPI(title="BPi VIF Manager Web", docs_url=None, redoc_url=None)
    app.state.session = session
    app.state.on_shutdown_hook = None  # set by the launcher to stop uvicorn

    def guarded(fn, *args, **kwargs):
        """Run a session call, mapping SessionError to the error envelope."""
        try:
            return ok(fn(*args, **kwargs))
        except SessionError as e:
            return err(str(e))
        except Exception as e:  # noqa: BLE001
            return err(str(e) or e.__class__.__name__)

    # ------------------------------------------------------------------
    # Connection & state
    # ------------------------------------------------------------------

    @app.post("/api/connect")
    def connect(body: ConnectBody) -> JSONResponse:
        job = session.connect(body.host.strip(), body.username.strip(), body.password)
        return ok({"job_id": job.id})

    @app.post("/api/disconnect")
    def disconnect() -> JSONResponse:
        return guarded(session.disconnect)

    @app.get("/api/state")
    def state() -> JSONResponse:
        return ok(session.state_snapshot())

    @app.post("/api/language")
    def language(body: LanguageBody) -> JSONResponse:
        session.set_language(body.lang)
        return ok({"language": session.language})

    @app.get("/api/jobs/{job_id}")
    def job_status(job_id: str) -> JSONResponse:
        job = session.jobs.get(job_id)
        if job is None:
            return err("unknown job", code="not_found")
        return ok(job.snapshot())

    # ------------------------------------------------------------------
    # System
    # ------------------------------------------------------------------

    @app.get("/api/system/info")
    def system_info() -> JSONResponse:
        return guarded(session.get_system_info)

    @app.post("/api/system/fan")
    def fan(body: FanBody) -> JSONResponse:
        return guarded(session.set_fan_mode, body.mode)

    @app.post("/api/system/lan-ip")
    def lan_ip(body: LanIpBody) -> JSONResponse:
        try:
            job = session.apply_lan_ip(body.ip.strip())
        except SessionError as e:
            return err(str(e))
        return ok({"job_id": job.id})

    @app.post("/api/system/packages")
    async def packages(files: list[UploadFile] = File(...)) -> JSONResponse:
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
                return session._job_install_packages(job, paths)  # noqa: SLF001
            finally:
                shutil.rmtree(tmpdir, ignore_errors=True)

        job = session.jobs.submit("install_packages", _run)
        return ok({"job_id": job.id, "files": [p.name for p in paths]})

    # ------------------------------------------------------------------
    # Scan & wireless VIFs
    # ------------------------------------------------------------------

    @app.get("/api/scan")
    def scan(radio: str) -> JSONResponse:
        job = session.scan(radio)
        return ok({"job_id": job.id})

    @app.post("/api/vifs")
    def create_vifs(body: CreateVifBody) -> JSONResponse:
        try:
            job = session.create_vifs(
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

    @app.post("/api/vifs/delete")
    def delete_vifs(body: DeleteVifsBody) -> JSONResponse:
        if body.all:
            job = session.delete_all_vifs()
        elif body.indices:
            job = session.delete_vifs(body.indices)
        else:
            return err("no VIFs selected", code="bad_request")
        return ok({"job_id": job.id})

    @app.post("/api/vifs/reconnect")
    def reconnect_vifs(body: ReconnectBody) -> JSONResponse:
        if not body.indices:
            return err("no VIFs selected", code="bad_request")
        job = session.reconnect_vifs(body.indices)
        return ok({"job_id": job.id})

    @app.post("/api/vifs/refresh")
    def refresh_vifs() -> JSONResponse:
        return guarded(session.refresh_clients)

    @app.get("/api/vifs/status")
    def vif_statuses() -> JSONResponse:
        return ok(session.cached_vif_statuses())

    # ------------------------------------------------------------------
    # Virtual wired clients
    # ------------------------------------------------------------------

    @app.post("/api/wired")
    def create_wired(body: CreateWiredBody) -> JSONResponse:
        vlan_text = "" if body.vlan_id is None else str(body.vlan_id)
        job = session.create_wired(max(1, body.count), vlan_text)
        return ok({"job_id": job.id})

    @app.post("/api/wired/delete")
    def delete_wired(body: DeleteWiredBody) -> JSONResponse:
        if body.all:
            job = session.delete_all_wired()
        elif body.indices:
            job = session.delete_wired(body.indices)
        else:
            return err("no wired clients selected", code="bad_request")
        return ok({"job_id": job.id})

    @app.post("/api/wired/refresh")
    def refresh_wired() -> JSONResponse:
        return guarded(session.refresh_wired)

    @app.get("/api/wired/status")
    def wired_statuses() -> JSONResponse:
        return ok(session.cached_wired_statuses())

    @app.post("/api/poll/interval")
    def poll_interval(body: IntervalBody) -> JSONResponse:
        session.set_poll_interval(body.target, body.seconds)
        return ok(session.state_snapshot()["poll"])

    # ------------------------------------------------------------------
    # Capture
    # ------------------------------------------------------------------

    @app.post("/api/capture/start")
    def capture_start(body: CaptureStartBody) -> JSONResponse:
        bands = {name: band.model_dump() for name, band in body.bands.items()}
        return guarded(session.capture_start, body.save_dir, bands)

    @app.post("/api/capture/stop")
    def capture_stop(body: CaptureStopBody) -> JSONResponse:
        return guarded(session.capture_stop, body.iface, body.all)

    @app.get("/api/capture/status")
    def capture_status() -> JSONResponse:
        return ok(session.capture_statuses())

    @app.get("/api/fs/dirs")
    def fs_dirs(path: str | None = None) -> JSONResponse:
        if path is None or not path.strip():
            return ok({"roots": localfs.list_roots()})
        try:
            return ok(localfs.list_dirs(path.strip()))
        except OSError as e:
            return err(str(e) or e.__class__.__name__, code="fs_dirs", status_code=404)

    # ------------------------------------------------------------------
    # Business simulation (large-file download)
    # ------------------------------------------------------------------

    @app.post("/api/simulation/start")
    def simulation_start(body: SimulationStartBody) -> JSONResponse:
        if body.type != "download":
            return err(session.tr("sim_unknown_type", type=body.type), code="sim_unknown_type")
        if session._lan_ip_change_in_progress():  # noqa: SLF001 - session guard check
            return err(session.tr("lan_ip_busy"))
        sim = session.simulations.get(body.client_type)
        if sim is None:
            return err(session.tr("not_connected"))
        # Pre-flight policy routes for THIS client type (spec §5.4): wired
        # uses WiredManager's 1000+N tables, wireless the wireless manager's
        # 2000+N. A failure only warns — it never blocks the start.
        preflight = session.wired_manager if body.client_type == "wired" else session.manager
        if preflight is not None:
            try:
                preflight.ensure_policy_routes()
            except Exception as e:  # noqa: BLE001 - pre-flight must not block the start
                session.log("WARN", "policy_route_failed", error=e)
        try:
            targets = session.sim_targets(body.client_type, body.indices)
            result = sim.start(targets, body.url, body.rate_limit_mbps)
        except SimulationBusyError:
            session.log("WARN", "sim_busy")
            return err(session.tr("sim_busy"), code="sim_busy")
        except SimulationToolError:
            session.log("ERROR", "sim_tool_missing")
            return err(session.tr("sim_tool_missing"), code="sim_tool_missing")
        except SimulationSshError:
            session.log("ERROR", "sim_ssh_unreachable")
            return err(session.tr("sim_ssh_unreachable"), code="sim_ssh_unreachable")
        except SessionError as e:
            return err(str(e))
        except Exception as e:  # noqa: BLE001 - envelope contract: never bare 500
            return err(str(e) or e.__class__.__name__)
        session.log("INFO", "sim_started", count=result["started"], url=body.url)
        if result["queued"]:
            session.log("INFO", "sim_queued", count=result["queued"], cap=MAX_CONCURRENT)
        return ok(result)

    @app.post("/api/simulation/stop")
    def simulation_stop(body: SimulationStopBody | None = None) -> JSONResponse:
        # Optional body: old clients post with no payload at all (wired).
        client_type = "wired" if body is None else body.client_type
        sim = session.simulations.get(client_type)
        if sim is None:
            return ok({"stopped": 0})
        result = sim.stop()
        if result["stopped"]:
            session.log("INFO", "sim_stopped", count=result["stopped"])
        return ok(result)

    @app.get("/api/simulation/status")
    def simulation_status(client_type: Literal["wired", "wireless"] = "wired") -> JSONResponse:
        sim = session.simulations.get(client_type)
        return ok({"running": bool(sim and sim.running), "rows": sim.rows() if sim else []})

    @app.post("/api/simulation/row/delete")
    def simulation_row_delete(body: RowDeleteBody) -> JSONResponse:
        sim = session.simulations.get(body.client_type)
        if sim is None:
            return ok({"deleted": False})
        return ok({"deleted": sim.remove_row(body.index)})

    # ------------------------------------------------------------------
    # Shutdown lifecycle (explicit exit + tab-close goodbye guard)
    # ------------------------------------------------------------------

    def _cleanup_and_stop() -> None:
        # Device cleanup can block on network I/O and must never hang the
        # request or the graceful-shutdown sequence (callers run this in a
        # background thread). Mark stopping first: a double-click probing
        # /api/ping during cleanup must not reuse this dying instance.
        app.state.shutdown_guard.begin_stopping()
        try:
            session.shutdown()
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
    # SSE event stream
    # ------------------------------------------------------------------

    @app.get("/api/events")
    async def events() -> StreamingResponse:
        q = session.events.subscribe()
        guard = app.state.shutdown_guard

        async def gen():
            guard.client_connected()
            try:
                for past in session.events.history():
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
                session.events.unsubscribe(q)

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
