'use strict';

// angular_velocity() z (#21): the simulator publishes the yaw rate in its
// sensor snapshot, with the same CW-positive sign as yaw, and 0 at rest.

const test   = require('node:test');
const assert = require('node:assert');
const { createSim } = require('../sim-helper');
const { installKinematicPhysics } = require('../kinematic-physics');

test('sensor snapshot exposes a zero yaw rate at rest', () => {
  const sim = createSim();
  assert.strictEqual(sim._sensorState().yaw_rate_dDeg_s, 0);
});

test('yaw rate reflects the turn rate while spinning, and clears when the motion ends', async () => {
  const sim = createSim();
  installKinematicPhysics(sim);
  sim.isRunning = true;
  sim.speedMult = 100;                 // keep the real per-step sleeps short
  let seen = 0;
  const orig = sim._sensorState.bind(sim);
  // Sample the rate from inside the loop, right after each step's heading update.
  const origTrail = sim._appendTrailSegment.bind(sim);
  sim._appendTrailSegment = (...a) => { seen = Math.max(seen, Math.abs(sim._yawRate_dDegS)); return origTrail(...a); };
  await sim._animateTank(0.5, -0.5, 300);   // spin in place
  assert.ok(seen > 0, `expected a non-zero yaw rate during the spin, saw ${seen}`);
  assert.strictEqual(orig().yaw_rate_dDeg_s, 0);
});

test('yaw rate sign matches yaw: a clockwise turn gives a positive rate', async () => {
  const sim = createSim();
  installKinematicPhysics(sim);
  sim.isRunning = true;
  sim.speedMult = 100;
  const rates = [];
  const origTrail = sim._appendTrailSegment.bind(sim);
  sim._appendTrailSegment = (...a) => { rates.push(sim._yawRate_dDegS); return origTrail(...a); };
  const yaw0 = sim.getYaw();
  await sim._animateTank(0.5, -0.5, 300);   // right turn (left fwd, right back)
  const dYaw = sim.getYaw() - yaw0;
  const peak = rates.reduce((m, r) => Math.abs(r) > Math.abs(m) ? r : m, 0);
  assert.ok(Math.sign(peak) === Math.sign(dYaw) && peak !== 0,
    `rate sign (${peak}) should match yaw change (${dYaw})`);
});
