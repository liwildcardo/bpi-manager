# Wireless Client Business Simulation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the same large-file-download business simulation to virtual wireless clients as virtual wired clients, with consistent UI and independent wired/wireless runs.

**Architecture:** Keep the existing download protocol and runner, but split simulation state into independent wired and wireless sessions. Add wireless target resolution and real-netdev RX parsing, scope API/SSE by client type, and reuse one `SimPanel` with a `kind` prop.

**Tech Stack:** Python 3.10+, FastAPI, pytest, React, TypeScript, Ant Design, Vite.

**Spec:** `docs/superpowers/specs/2026-12-18-wireless-simulation-design.md`

## Global Constraints

- Do not add device-side dependencies; `curl` is installed by `firmware/setup.sh`.
- Do not require netns; all downloads run in the BPi default network namespace.
- Do not hardcode wireless netdev names; resolve them from `network.interface.dump`.
- Do not share `/tmp` status files, PID files, or SSE progress scope between wired and wireless.
- Do not let wired operations stop wireless simulation, or wireless operations stop wired simulation.
- Keep the existing 200-concurrent-download cap per client type.
- Keep `session.simulation` as a wired-session compatibility alias.
- Do not add automatic retry, resume, HTTP-status validation, or per-client DNS.
- Do not mix wired and wireless targets in one simulation run.

## Review Focus

- Wireless target resolution must require association, IPv4, and a real netdev.
- RX parsing must support `phyN-staM` and preserve wired `wclN` behavior.
- Independent sessions must not overwrite each other's `/tmp` files or stop each other's PIDs.
- API/SSE must carry `client_type` so both mounted panels do not cross-talk.
- Disruptive operations must stop only the affected client type's simulation.

## File Structure

- `src/bpi_vif_manager/simulation.py` — generic download protocol and RX parsing.
- `src/bpi_vif_manager/webapp/simulation.py` — per-session runner, state paths, event scope.
- `src/bpi_vif_manager/wireless_manager.py` — wireless netdev discovery.
- `src/bpi_vif_manager/webapp/session.py` — independent sessions, target resolution, lifecycle.
- `src/bpi_vif_manager/webapp/app.py` — client-type API and preflight.
- `webui/src/components/SimPanel.tsx` — shared simulation panel.
- `webui/src/components/WiredTab.tsx` — wired panel wiring.
- `webui/src/components/WirelessTab.tsx` — wireless panel wiring.
- `webui/src/components/ClientTable.tsx` — expose wireless selection/rows.
- `webui/src/api.ts` — client-type API calls.
- `webui/src/events.ts` — client-type SSE event.
- `tests/test_simulation.py` — protocol/parser tests.
- `tests/test_web_simulation.py` — runner/session isolation tests.
- `tests/test_web_sim_routes.py` — API/lifecycle tests.
- `tests/test_wireless_manager.py` — netdev discovery tests.
- `tests/test_web_session.py` — independent-session lifecycle tests.
- `README.md` — user-facing behavior.

## Interfaces

### `src/bpi_vif_manager/simulation.py`

```python
def parse_rx_bytes(
    proc_net_dev_text: str,
    ifaces: list[str] | None = None,
) -> dict[str, int]:
    """Parse RX bytes. With ifaces=None, preserve legacy wcl-only behavior."""
```

### `src/bpi_vif_manager/webapp/simulation.py`

```python
class SimulationSession:
    def __init__(
        self,
        host: str,
        username: str,
        events: EventBus,
        poll_interval: float = _POLL_INTERVAL_S,
        log=None,
        status_path: str = _STATUS_PATH,
        pid_path: str = _PID_PATH,
        client_type: str = "wired",
    ) -> None: ...
```

### `src/bpi_vif_manager/wireless_manager.py`

```python
def get_vif_netdevs(self) -> dict[int, str]:
    """Map VIF index to the real netdev from network.interface.dump."""
```

### `src/bpi_vif_manager/webapp/session.py`

```python
def sim_targets(
    self,
    client_type: str,
    indices: list[int] | str,
) -> list[DownloadTarget]: ...
```

## Tasks

### Task 1: Generalize protocol parsing and per-session state

**Files:**
- Modify: `src/bpi_vif_manager/simulation.py`
- Modify: `src/bpi_vif_manager/webapp/simulation.py`
- Test: `tests/test_simulation.py`
- Test: `tests/test_web_simulation.py`

**Interfaces:**
- Consumes: existing `DownloadTarget`, `build_start_command`, `build_stop_command`, `build_poll_command`.
- Produces: `parse_rx_bytes(..., ifaces=...)`, `SimulationSession(..., status_path=..., pid_path=..., client_type=...)`.

- [ ] **Step 1: Write failing parser tests**

Add tests proving:

- `parse_rx_bytes(text, ["phy1-sta0"])` returns only `phy1-sta0`.
- `parse_rx_bytes(text)` still returns only `wclN`.
- `build_poll_command` accepts wireless interface names.

- [ ] **Step 2: Run parser tests and confirm failure**

Run:

```powershell
& .\.build-venv\Scripts\python.exe -m pytest tests/test_simulation.py -q
```

- [ ] **Step 3: Implement parser and session state paths**

Implement the interfaces above. `SimulationSession` must use its own `status_path` and `pid_path` for start, stop, and polling. `_publish` must include `client_type`.

- [ ] **Step 4: Run parser and runner tests**

Run:

```powershell
& .\.build-venv\Scripts\python.exe -m pytest tests/test_simulation.py tests/test_web_simulation.py -q
```

- [ ] **Step 5: Commit**

```powershell
git add src/bpi_vif_manager/simulation.py src/bpi_vif_manager/webapp/simulation.py tests/test_simulation.py tests/test_web_simulation.py
git commit -m "feat(sim): support wireless netdev parsing and scoped state"
```

### Task 2: Add wireless target resolution and netdev discovery

**Files:**
- Modify: `src/bpi_vif_manager/wireless_manager.py`
- Modify: `src/bpi_vif_manager/webapp/session.py`
- Test: `tests/test_wireless_manager.py`
- Test: `tests/test_web_sim_routes.py`

**Interfaces:**
- Consumes: `WirelessManager.get_vif_status`, `get_interface_statuses`, `get_associated_states`, `get_vif_network_name`.
- Produces: `WirelessManager.get_vif_netdevs()`, `DeviceSession.sim_targets(client_type, indices)`.

- [ ] **Step 1: Write failing wireless target tests**

Add tests proving:

- `get_vif_netdevs()` maps `vif3_net` to `phy1-sta0`.
- `sim_targets("wireless", "all")` returns only associated clients with IP and netdev.
- Unassociated or no-IP wireless clients are skipped.
- Wired target resolution remains unchanged.

- [ ] **Step 2: Run tests and confirm failure**

Run:

```powershell
& .\.build-venv\Scripts\python.exe -m pytest tests/test_wireless_manager.py tests/test_web_sim_routes.py -q
```

- [ ] **Step 3: Implement wireless target resolution**

Implement `get_vif_netdevs()` and the wireless branch of `sim_targets()`. Keep wired behavior unchanged.

- [ ] **Step 4: Run tests**

Run:

```powershell
& .\.build-venv\Scripts\python.exe -m pytest tests/test_wireless_manager.py tests/test_web_sim_routes.py -q
```

- [ ] **Step 5: Commit**

```powershell
git add src/bpi_vif_manager/wireless_manager.py src/bpi_vif_manager/webapp/session.py tests/test_wireless_manager.py tests/test_web_sim_routes.py
git commit -m "feat(sim): resolve wireless download targets"
```

### Task 3: Split sessions and scope API/SSE

**Files:**
- Modify: `src/bpi_vif_manager/webapp/session.py`
- Modify: `src/bpi_vif_manager/webapp/app.py`
- Test: `tests/test_web_sim_routes.py`
- Test: `tests/test_web_session.py`

**Interfaces:**
- Consumes: `SimulationSession`, `DeviceSession.sim_targets`.
- Produces: independent `wired_simulation` and `wireless_simulation`, client-type API, scoped SSE.

- [ ] **Step 1: Write failing isolation tests**

Add tests proving:

- Wired and wireless sessions use different state/PID paths.
- Stopping wired does not stop wireless.
- Starting wireless does not stop wired.
- `sim-progress` events carry `client_type`.
- `apply_lan_ip` is refused while either session runs.
- Deleting/reconnecting/creating a client stops only that type's simulation.

- [ ] **Step 2: Run tests and confirm failure**

Run:

```powershell
& .\.build-venv\Scripts\python.exe -m pytest tests/test_web_sim_routes.py tests/test_web_session.py -q
```

- [ ] **Step 3: Implement independent sessions and API scope**

Implement:

- `DeviceSession.simulations` dictionary.
- `session.simulation` wired compatibility alias.
- `session.wireless_simulation`.
- `client_type` on start/stop/status/delete.
- Per-type policy-route preflight.
- Per-type lifecycle stop guards.

- [ ] **Step 4: Run tests**

Run:

```powershell
& .\.build-venv\Scripts\python.exe -m pytest tests/test_web_sim_routes.py tests/test_web_session.py -q
```

- [ ] **Step 5: Commit**

```powershell
git add src/bpi_vif_manager/webapp/session.py src/bpi_vif_manager/webapp/app.py tests/test_web_sim_routes.py tests/test_web_session.py
git commit -m "feat(sim): isolate wired and wireless simulation sessions"
```

### Task 4: Reuse the simulation panel in the wireless tab

**Files:**
- Modify: `webui/src/components/SimPanel.tsx`
- Modify: `webui/src/components/WiredTab.tsx`
- Modify: `webui/src/components/WirelessTab.tsx`
- Modify: `webui/src/components/ClientTable.tsx`
- Modify: `webui/src/api.ts`
- Modify: `webui/src/events.ts`

**Interfaces:**
- Consumes: client-type API and scoped SSE.
- Produces: `SimPanel` with `kind: "wired" | "wireless"`, wireless selection wiring.

- [ ] **Step 1: Add client-type API and event types**

Update `api.ts` and `events.ts` so every simulation call and event carries `client_type`.

- [ ] **Step 2: Parameterize `SimPanel`**

Add `kind` prop. Use it for API calls, SSE filtering, and lock semantics.

- [ ] **Step 3: Wire wireless selection**

Expose `ClientTable` selected indices and all rows to `WirelessTab`, then pass them to `SimPanel`.

- [ ] **Step 4: Mount the panel**

Mount `SimPanel kind="wireless"` in `WirelessTab`; keep `SimPanel kind="wired"` in `WiredTab`.

- [ ] **Step 5: Run frontend checks**

Run:

```powershell
pnpm --dir webui typecheck
pnpm --dir webui build
```

- [ ] **Step 6: Commit**

```powershell
git add webui/src/components/SimPanel.tsx webui/src/components/WiredTab.tsx webui/src/components/WirelessTab.tsx webui/src/components/ClientTable.tsx webui/src/api.ts webui/src/events.ts
git commit -m "feat(web): add wireless business simulation panel"
```

### Task 5: Tests, documentation, and final verification

**Files:**
- Modify: `README.md`
- Modify: `docs/superpowers/specs/2026-12-18-wireless-simulation-design.md`
- Test: `tests/test_simulation.py`
- Test: `tests/test_web_simulation.py`
- Test: `tests/test_web_sim_routes.py`
- Test: `tests/test_wireless_manager.py`
- Test: `tests/test_web_session.py`

- [ ] **Step 1: Update README**

Document that wired and wireless clients both support large-file-download simulation and can run independently.

- [ ] **Step 2: Update design status**

Mark the design as approved and implemented.

- [ ] **Step 3: Run full backend tests**

Run:

```powershell
& .\.build-venv\Scripts\python.exe -m pytest tests/ -q
```

- [ ] **Step 4: Run static checks**

Run:

```powershell
& .\.build-venv\Scripts\python.exe -m ruff check src/ tests/
& .\.build-venv\Scripts\python.exe -m ruff format --check src/ tests/
& .\.build-venv\Scripts\python.exe -m pyright src/
```

- [ ] **Step 5: Run frontend checks**

Run:

```powershell
pnpm --dir webui typecheck
pnpm --dir webui build
```

- [ ] **Step 6: Commit**

```powershell
git add README.md docs/superpowers/specs/2026-12-18-wireless-simulation-design.md
git commit -m "docs: document wireless business simulation"
```
