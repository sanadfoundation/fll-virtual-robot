# Development

## Running the app

PyScript requires serving over HTTP (`file://` doesn't work). Start a local server if none is running:

```bash
python3 -m http.server 8787   # any free port works
```

No build step. Runtime dependencies (PyScript, Blockly, Monaco, JSZip, Box2D-WASM) load from CDNs, so the app needs network access. `package.json` exists only for the test tooling.

## Tests

Node-side only — no server needed. Run `npm ci` once first.

```bash
npm ci
npm test                   # Python (MicroPython WASM) + JS
npm run test:js            # JS only (node --test tests/js)
npm run test:py            # MicroPython only (via WebAssembly)
npm run test:py:cpython    # Python suite under CPython
```

Python tests run against `py/spike_bridge.py` with a stubbed JS layer (`tests/py/mock_js.py`). JS tests use stubbed Box2D and canvas helpers (`tests/js/sim-helper.js`, `tests/js/kinematic-physics.js`); real Box2D and the browser are not exercised, so check collision and rendering changes by hand in the browser.

## CI and deploy

- `.github/workflows/test.yml` runs `npm ci`, `npm test`, and `npm run test:py:cpython` on every PR, and is reused as a gate by the deploy workflow.
- `.github/workflows/deploy-pages.yml` publishes to GitHub Pages on push to `main`, only if the tests pass. It stages the site without `prototypes/` and `docs/superpowers/`.
