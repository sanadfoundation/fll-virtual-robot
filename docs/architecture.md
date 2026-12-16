# Architecture

## Execution paths

**Python path:** user code runs in a PyScript worker (MicroPython WASM). Each API call in `py/spike_bridge.py` goes through `_bridge_call` → `js.bridgeSend(...)`, which posts `{type:'cmd', id, cmd}` to the page. `js/main.js` receives it, runs `sim.executeCommand(cmd)` (which calls `_execCmd()` and returns the new state) in `js/simulator.js`, and posts the result back as `cmd_result`. The worker's `await` resolves with the updated robot state.
Never use `js.postMessage()` — Polyscript intercepts it and fires `runEvent` errors on every reply.

**Blockly path:** generators emit JS that calls `window.sim` directly via `AsyncFunction` — no worker, no postMessage round-trip. `sim.isRunning = true` must be set before Blockly code runs (`js/main.js:runBlockly`).

**No SharedArrayBuffer / `Atomics.wait` / COOP-COEP** — that path was tried and abandoned. The postMessage round-trip is the design.

Both paths end in the same simulator methods, so a motion bug or fix applies to both.

## Per-tick flow

`RobotSimulator._animateTank` (and `_animateSingleMotor`) advance time in steps. Each step converts wheel velocities to a robot velocity (`js/kinematics.js`), hands it to the Box2D world (`js/world_2d.js`), reads back pose and contacts, clamps the robot to the field walls, updates sensors, and redraws the canvas. See [physics.md](physics.md).

## Key files

| File | Purpose |
|------|---------|
| `py/spike_bridge.py` | Spike Prime v3 API as MicroPython classes, registered in `sys.modules` (`motor`, `motor_pair`, `hub`, `runloop`, ...). Each call must be `await`ed for sensor state to track animation. |
| `js/simulator.js` | `RobotSimulator`: `_execCmd()` dispatch, motion (`_animateTank`), sensors, canvas rendering. |
| `js/world_2d.js` | Box2D-WASM world (loaded lazily from a CDN): kinematic robot, dynamic obstacles, static walls. |
| `js/kinematics.js` | Pure differential-drive, steering, and wall-clamp maths (Node-testable). |
| `js/force_sensor_logic.js` | Pure force-sensor pipeline: impulse smoothing and unit conversion. |
| `js/blockly_config.js` | `SPIKE_BLOCKS` definitions, toolbox, and `registerGenerators()`. |
| `js/monaco_config.js` | Monaco completions/hover. `SPIKE_API` is the source of truth for docstrings and signatures. |
| `js/main.js` | App bootstrap, `runBlockly()`, worker message handling, project-type routing. |
| `js/llsp3_*.js` | Import/export of LEGO Spike app (`.llsp3`) files for Python and Word Blocks. |
| `js/myblocks_*.js` | My Blocks (see [myblocks.md](myblocks.md)). |
| `js/mission_*.js` | Missions: schema, loader, library, condition evaluation and scoring engine, and the mission editor. Definitions live in `missions/` (listed in `missions/manifest.json`). |
| `js/watch_panel.js`, `js/ruler.js` | Live variable panel; canvas ruler and hover readout. |
| `js/version_check.js` | Compares `static/version.json` (written at deploy) with the loaded build and shows an update banner. |

## Build and deploy

There is no build step. `.github/workflows/test.yml` runs the tests on PRs; `deploy-pages.yml` runs them again on `main`, stages the site (excluding `prototypes/` and `docs/superpowers/`), writes `static/version.json`, and publishes to GitHub Pages. See [development.md](development.md).
