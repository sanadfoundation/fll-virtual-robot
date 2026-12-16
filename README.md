# FLL Virtual Robot Simulator

A browser-based simulator for FIRST LEGO League (FLL) robots using the Spike Prime v3 Python API. Write and run robot programs entirely in the browser — no hardware required.

![Spike Prime v3 API](https://img.shields.io/badge/Spike_Prime-v3_API-fbbf24) ![MicroPython](https://img.shields.io/badge/Runtime-MicroPython_WASM-3b82f6) ![No build step](https://img.shields.io/badge/Build-none-22c55e)

## Features

- **Python editor** (Monaco) with syntax highlighting, Spike Prime v3 autocomplete, and hover docs
- **Blockly drag-and-drop** programming for beginners, including My Blocks (custom procedures)
- **2D top-down simulation** of a differential-drive robot on an FLL-scale mat (2362 × 1143 mm), with Box2D physics for walls and obstacles
- **Spike Prime v3 API** — `motor_pair`, `motor`, `color_sensor`, `distance_sensor`, `force_sensor`, `hub` (light matrix, sound, motion sensor, buttons), `runloop`, and more
- **Missions** — scored challenges with zones, sensors, and contacts, plus an in-browser mission editor
- **Open and save `.llsp3` files** from the official LEGO Spike app (Python and Word Blocks)
- **Live panels** — position and heading readout, live variable watch, console, and a canvas ruler
- **No build step** — plain HTML/CSS/JS served by any static file server

## Architecture

```mermaid
flowchart LR
  Blocks["<b>Blockly blocks</b><br/>drag-and-drop programs"]
  Python["<b>Python worker</b><br/>Spike Prime v3 API<br/>(MicroPython in the browser)"]
  Sim["<b>Simulator</b><br/>turns commands into robot<br/>motion and sensor readings"]
  Physics["<b>Physics engine</b><br/>Box2D: collisions,<br/>obstacles, walls"]
  UI["<b>UI renderer</b><br/>canvas field, robot,<br/>telemetry"]

  Blocks -- "direct calls" --> Sim
  Python <-- "commands and<br/>sensor values<br/>(message bridge)" --> Sim
  Sim <-- "wheel speeds /<br/>position, contacts" --> Physics
  Sim -- "robot state" --> UI
```

**Two ways to program, one simulator.** Blocks call the simulator directly; Python runs in a browser-side worker and talks to it over a message bridge. Both end up in the same command layer, so the two modes behave identically. Details: [docs/architecture.md](docs/architecture.md), [docs/constraints.md](docs/constraints.md).

## Getting Started

```bash
# Clone the repo
git clone https://github.com/sanadfoundation/fll-virtual-robot.git
cd fll-virtual-robot

# Serve locally (PyScript requires HTTP, not file://)
python3 -m http.server 8787
```

Then open [http://localhost:8787](http://localhost:8787) in Chrome or Firefox.

> **Note:** The first load downloads the MicroPython WASM runtime (~170 KB). Subsequent loads use the browser cache.

## Usage

Create a project with the **New** button in the header (🐍 Python or 🧱 Blocks). A project is one or the other; it doesn't switch between modes.

### Python mode

Write standard Spike Prime v3 Python: import the modules you need, put your code in an `async def main()`, and start it with `runloop.run(main())`. Motion and timing calls are awaited.

```python
from hub import port
import motor_pair
import color_sensor
import runloop

async def main():
    # Pair the drive motors
    motor_pair.pair(motor_pair.PAIR_1, port.A, port.B)

    # Drive forward 1000 degrees of wheel rotation
    await motor_pair.move_for_degrees(motor_pair.PAIR_1, 1000, 0, velocity=720)

    # Pivot right
    await motor_pair.move_tank_for_time(motor_pair.PAIR_1, 360, -360, 500)

    print('Color:', color_sensor.color(port.C))

runloop.run(main())
```

Press **Run** or `Ctrl+Enter` to execute. Type `.` after any module for autocomplete, or press `Ctrl+Space` for global completions. Hover any API name for its signature and docs.

### Blockly mode

The toolbox follows the Spike app's Word Blocks categories: Movement, Motors, Sensors, Light, Sound, Events, Control, Operators, Variables, and My Blocks, plus extra motor, movement, and sensor blocks. See [docs/myblocks.md](docs/myblocks.md) for custom blocks.

### Controls

| Control | Action |
|---------|--------|
| `Ctrl+Enter` / `Cmd+Enter` | Run program (Python) |
| **Run** button | Run program |
| **Stop** button | Stop the program mid-run |
| **Start over** button | Reset the robot to its start position |
| **Settings** | Theme and position units (cm, mm, in) |

### Save / Load

Use **📂 Open** and **💾 Save** in the header to round-trip projects with the
official LEGO Spike Prime app. Both Python and Word-Blocks `.llsp3` files are
supported.

- A Python project saves as a Python `.llsp3`; a Blocks project saves as a Word-Blocks `.llsp3`.
- Opening a file creates a project of the matching type.
- The project-name input sets the download filename.

## API Reference

The simulator implements the Spike Prime v3 Python API. The in-editor hover docs (`SPIKE_API` in `js/monaco_config.js`) are the source of truth for signatures; this is only a map of what's available:

| Module | Covers |
|--------|--------|
| `motor_pair` | Pair two drive motors; `move`, `move_for_degrees`, `move_for_time`, `move_tank*`, `stop` |
| `motor` | `run`, `run_for_degrees`, `run_for_time`, `run_to_*_position`, `stop`, position and velocity reads |
| `color_sensor` | `color`, `reflection`, `rgbi` |
| `distance_sensor` | `distance` (50 mm blind zone, as on hardware) |
| `force_sensor` | `force`, `pressed`, `raw` |
| `hub` | `light_matrix`, `sound`, `motion_sensor`, `button`, `light` |
| `runloop` | `run`, `sleep_ms`, `until` |
| `color`, `port`, `orientation` | Constants, e.g. `port.A`–`port.F` |
| `app`, `device`, `color_matrix` | Spike app widgets and device-level access (partly stubbed) |
| `sim` | Simulator-only extras, e.g. `from sim import watch` to show a variable in the Variables panel |

Hardware numbers the simulator models are listed in [docs/hardware-specs.md](docs/hardware-specs.md).

## Project Structure

```
index.html              — App shell
css/                    — Styles
js/
  main.js               — UI controller: bootstrap, Run/Stop/Reset, project-type routing
  simulator.js          — RobotSimulator: command dispatch, motion, sensors, canvas rendering
  world_2d.js           — Box2D-WASM physics world (robot, obstacles, walls)
  kinematics.js         — Differential-drive and steering maths
  blockly_config.js     — Blockly block definitions and JS generators
  monaco_config.js      — Monaco editor completions and hover docs for the Spike API
  llsp3_*.js            — Import/export of LEGO Spike app (.llsp3) files
  mission_*.js          — Missions: engine, library, and editor
py/
  spike_bridge.py       — Spike Prime v3 API (runs in MicroPython WASM via PyScript)
missions/               — Bundled mission definitions (JSON)
tests/                  — JS and Python test suites
docs/                   — Architecture, constraints, and extension guides
```

## How It Works

Both programming modes drive the same simulator, in real time:

- **Python** runs in a PyScript worker. Each API call (`motor_pair.move`, `color_sensor.color`, `wait`, ...) sends a JSON command to the page through `js.bridgeSend` and awaits the reply. The simulator executes the command as a time-stepped animation and replies when it finishes, with the current robot state attached.
- **Blockly** generates JavaScript that calls the simulator directly, with no worker or message round-trip.

Because every call waits for the simulator, sensor reads (`color_sensor.color()`, `distance_sensor.distance()`) reflect the robot's state at that moment of the animation, as on a real hub. Each tick, the simulator hands wheel speeds to the Box2D physics world, reads back the robot's pose and contacts, and updates the sensors and the canvas.

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Python runtime | PyScript (MicroPython WASM) |
| Physics | Box2D-WASM |
| Rendering | HTML5 Canvas 2D API |
| Code editor | Monaco |
| Visual programming | Blockly 10.x |
| Project files | JSZip (`.llsp3` import/export) |
| Fonts | Exo 2 + JetBrains Mono (Google Fonts) |
| Audio | Web Audio API |
| Build tooling | None (libraries load from CDNs) |

### Tests

```bash
npm ci
npm test                   # Python (MicroPython WASM) + JavaScript suites
npm run test:py:cpython    # Python suite under CPython
```

## License

[MIT](LICENSE) © 2026 Sanad Foundation
