'use strict';

const test   = require('node:test');
const assert = require('node:assert');
const path   = require('node:path');
const k      = require(path.resolve(__dirname, '../../../js/kinematics.js'));
const { createSim } = require('../sim-helper');
const { installKinematicPhysics } = require('../kinematic-physics');

const close = (a, b, tol = 1e-6) => Math.abs(a - b) <= tol;

// ── kinematics.speedProfile ─────────────────────────────────────────────────

test('speedProfile: trapezoid — ramp up, cruise, ramp down', () => {
  // 1000 mm at 500 mm/s with 500 mm/s^2 ramps: 1 s up (250 mm), 1 s cruise, 1 s down (250 mm).
  const p = k.speedProfile(1000, 500, 500, 500);
  assert.ok(close(p.duration, 3));
  assert.ok(close(p.factorAt(0.5), 0.5));
  assert.ok(close(p.factorAt(1.5), 1));
  assert.ok(close(p.factorAt(2.5), 0.5));
});

test('speedProfile: ramps that do not fit give a triangular profile below vMax', () => {
  const p = k.speedProfile(100, 500, 500, 500);
  const vPeak = Math.sqrt((2 * 100) / (1 / 500 + 1 / 500));      // ~223.6 mm/s
  assert.ok(close(p.duration, (2 * vPeak) / 500));
  assert.ok(p.factorAt(p.duration / 2 - 1e-9) < 1, 'never reaches full speed');
});

test('speedProfile: covers exactly the requested distance (trapezoid)', () => {
  const p = k.speedProfile(1000, 500, 500, 250);
  const N = 20000, dt = p.duration / N;
  let dist = 0;
  for (let i = 0; i < N; i++) dist += p.factorAt((i + 0.5) * dt) * 500 * dt;
  assert.ok(Math.abs(dist - 1000) < 1, `integrated ${dist}`);
});

test('speedProfile: no ramps behaves like constant speed', () => {
  for (const nope of [null, undefined, 0, Infinity]) {
    const p = k.speedProfile(600, 300, nope, nope);
    assert.ok(close(p.duration, 2));
    assert.strictEqual(p.factorAt(0), 1);
    assert.strictEqual(p.factorAt(1.9), 1);
  }
});

test('speedProfile: continuous move only ramps up', () => {
  const p = k.speedProfile(Infinity, 400, 200, 200);
  assert.strictEqual(p.duration, Infinity);
  assert.ok(close(p.factorAt(1), 0.5));
  assert.strictEqual(p.factorAt(5), 1);
});

// ── stop mode normalisation ─────────────────────────────────────────────────

test('_stopMode maps SPIKE ints, Blockly names and unknowns', () => {
  const sim = createSim();
  assert.deepStrictEqual([0, 1, 2, 3, 4, 5].map((n) => sim._stopMode(n)),
    ['coast', 'brake', 'hold', 'continue', 'coast', 'brake']);
  assert.strictEqual(sim._stopMode('Hold'), 'hold');
  assert.strictEqual(sim._stopMode(undefined), 'brake');
  assert.strictEqual(sim._stopMode(99), 'brake');
  assert.strictEqual(sim._stopMode('nonsense'), 'brake');
});

// ── _animateTank with a profile (kinematic stub, fast clock) ────────────────

function makeSim() {
  const sim = createSim();
  installKinematicPhysics(sim);
  sim.isRunning = true;
  sim.speedMult = 100;
  // Record commanded body speed each step.
  const speeds = [];
  const orig = sim.physics.setKinematicVelocity;
  sim.physics.setKinematicVelocity = (b, vx, vy, w) => { speeds.push(Math.hypot(vx, vy)); return orig(b, vx, vy, w); };
  return { sim, speeds };
}
const travelled = (sim, x0, y0) => Math.hypot(sim.robot.x - x0, sim.robot.y - y0);

test('constant speed without options (unchanged behaviour)', async () => {
  const { sim, speeds } = makeSim();
  sim.speedMult = 1;                     // 1x: one step = one 60 Hz frame
  const x0 = sim.robot.x, y0 = sim.robot.y;
  await sim._animateTank(0.5, 0.5, 300);
  const moving = speeds.filter((v) => v > 0);
  assert.ok(Math.max(...moving) - Math.min(...moving) < 1e-6, 'speed stays constant');
  // The constant-speed path rounds to whole steps (~6 mm per step at this speed).
  assert.ok(Math.abs(travelled(sim, x0, y0) - 300) < 7, `moved ${travelled(sim, x0, y0)}`);
});

test('acceleration / deceleration ramp the speed but preserve the distance (#12)', async () => {
  const { sim, speeds } = makeSim();
  const x0 = sim.robot.x, y0 = sim.robot.y;
  sim.speedMult = 1;                     // fine time resolution for the ramps
  await sim._animateTank(0.5, 0.5, 40, { acceleration: 5000, deceleration: 5000 });
  const moving = speeds.filter((v) => v > 0);
  assert.ok(moving[0] < Math.max(...moving) * 0.5, 'starts well below peak speed');
  assert.ok(moving[moving.length - 1] < Math.max(...moving) * 0.5, 'ends well below peak speed');
  assert.ok(Math.abs(travelled(sim, x0, y0) - 40) < 0.5, `moved ${travelled(sim, x0, y0)}`);
});

test('a gentler acceleration makes the same move take longer (more steps) (#12)', async () => {
  const run = async (acc) => {
    const { sim, speeds } = makeSim();
    sim.speedMult = 1;
    await sim._animateTank(0.5, 0.5, 200, { acceleration: acc, deceleration: acc });
    return speeds.length;
  };
  const fast = await run(5000);
  const slow = await run(50);
  assert.ok(slow > fast, `acc=50 took ${slow} steps vs ${fast} at acc=5000`);
});

test('COAST carries the robot a little past the target; BRAKE does not (#12)', async () => {
  const dist = async (stop) => {
    const { sim } = makeSim();
    sim.speedMult = 1;
    const x0 = sim.robot.x, y0 = sim.robot.y;
    await sim._animateTank(0.5, 0.5, 100, { acceleration: 5000, deceleration: 5000, stop });
    return travelled(sim, x0, y0);
  };
  const brake = await dist(1), coast = await dist(0), hold = await dist(2);
  assert.ok(Math.abs(brake - 100) < 0.5, `brake ${brake}`);
  assert.ok(Math.abs(hold - 100) < 0.5, `hold ${hold}`);
  assert.ok(coast > 100 + 5, `coast ${coast} should overshoot`);
});

test('CONTINUE ends at cruise speed (no deceleration ramp) (#12)', async () => {
  const { sim, speeds } = makeSim();
  sim.speedMult = 1;
  await sim._animateTank(0.5, 0.5, 100, { acceleration: 5000, deceleration: 5000, stop: 3 });
  const moving = speeds.filter((v) => v > 0);
  const peak = Math.max(...moving);
  assert.ok(moving[moving.length - 1] > peak * 0.9, 'still at cruise speed on the last step');
});

test('continuous moves ramp up with acceleration and stay at speed', async () => {
  const { sim, speeds } = makeSim();
  sim.speedMult = 1;
  // The stubbed clock resolves instantly, so abort from inside the loop.
  const orig = sim.physics.setKinematicVelocity;
  sim.physics.setKinematicVelocity = (...a) => {
    orig(...a);
    if (speeds.length >= 90) sim._motionAborted = true;
  };
  await sim._animateTank(0.5, 0.5, Infinity, { acceleration: 3000 });
  const moving = speeds.filter((v) => v > 0);
  assert.ok(moving[0] < Math.max(...moving) * 0.5, 'ramps from a low speed');
  assert.ok(moving[moving.length - 1] > Math.max(...moving) * 0.99, 'reaches full speed');
});

// ── *_for_time: fixed duration, acceleration shortens the distance (#12) ────

test('distanceForDuration: no ramps is vMax * T', () => {
  assert.ok(close(k.distanceForDuration(2, 500, null, null), 1000));
});

test('distanceForDuration: ramps that fit subtract the ramp loss', () => {
  // 500 mm/s, 500 mm/s^2 up and down: loses 0.5 * v * (v/a + v/d) = 500 mm
  // against 3 s of cruise, i.e. 1000 mm (1 s ramp + 1 s cruise + 1 s ramp).
  assert.ok(close(k.distanceForDuration(3, 500, 500, 500), 500 * 3 - 500));
});

test('distanceForDuration: too-gentle ramps give a triangular distance', () => {
  // T = 2 s, a = d = 100 mm/s^2: peak = 100 mm/s, distance = 0.5 * 100 * 2.
  assert.ok(close(k.distanceForDuration(2, 500, 100, 100), 100));
});

test('distanceForDuration matches the duration of speedProfile for that distance', () => {
  for (const [T, v, a, d] of [[3, 500, 500, 500], [2, 500, 100, 100], [5, 300, 200, 800]]) {
    const dist = k.distanceForDuration(T, v, a, d);
    assert.ok(close(k.speedProfile(dist, v, a, d).duration, T, 1e-6), `T=${T}`);
  }
});

test('move with duration_ms and a gentle acceleration travels less than constant speed', async () => {
  const run = async (acceleration) => {
    const { sim } = makeSim();
    sim.speedMult = 1;
    await sim._execCmd({ type: 'pair', pair_id: 0, left: 'A', right: 'B' });
    const x0 = sim.robot.x, y0 = sim.robot.y;
    await sim._execCmd({ type: 'move', pair_id: 0, steering: 0, speed: 500,
                         amount: 180, unit: 'degrees', duration_ms: 1000,
                         acceleration, deceleration: acceleration, stop: 1 });
    return travelled(sim, x0, y0);
  };
  const crisp = await run(100000);
  const gentle = await run(500);
  assert.ok(gentle < crisp * 0.95, `acc=500 went ${gentle} mm, acc=100000 went ${crisp} mm`);
});
