'use strict';

// #32: Box2D never reports kinematic-vs-static contacts, so a bumper pressed
// into a wall used to read 0 on the force sensor. kinematics.bumperTouchesWall
// is the geometric test; RobotSimulator._wallPressImpulse turns it into a
// synthetic impulse for the force-sensor pipeline.

const test   = require('node:test');
const assert = require('node:assert');
const path   = require('node:path');
const k      = require(path.resolve(__dirname, '../../../js/kinematics.js'));
const { createSim } = require('../sim-helper');

const GEOM = {
  bodyW: 160, bodyH: 200, bumperDepth: 10, bumperWidth: 30,
  fieldW: 2362, fieldH: 1143, walls: [],
};
const EAST = 0;                 // heading 0 rad: forward = +x
const NORTH = Math.PI / 2;

test('bumperTouchesWall: false in open field', () => {
  assert.strictEqual(k.bumperTouchesWall({ x: 1000, y: 500, angle: EAST }, GEOM), false);
});

test('bumperTouchesWall: true with the bumper on the east field edge', () => {
  // bumper front edge = x + 100 + 10
  assert.strictEqual(k.bumperTouchesWall({ x: 2362 - 110, y: 500, angle: EAST }, GEOM), true);
});

test('bumperTouchesWall: false when the robot is just short of the edge', () => {
  assert.strictEqual(k.bumperTouchesWall({ x: 2362 - 110 - 5, y: 500, angle: EAST }, GEOM), false);
});

test('bumperTouchesWall: heading north uses the north edge', () => {
  assert.strictEqual(k.bumperTouchesWall({ x: 1000, y: 1143 - 110, angle: NORTH }, GEOM), true);
});

test('bumperTouchesWall: robot reversed against a wall (bumper facing away) is false', () => {
  // Heading west (pi) against the east edge: the BACK of the chassis hits the wall.
  assert.strictEqual(k.bumperTouchesWall({ x: 2362 - 100, y: 500, angle: Math.PI }, GEOM), false);
});

test('bumperTouchesWall: mission wall AABB', () => {
  const geom = { ...GEOM, walls: [{ x: 1500, y: 400, w: 20, h: 300 }] };
  assert.strictEqual(k.bumperTouchesWall({ x: 1500 - 110, y: 500, angle: EAST }, geom), true);
  assert.strictEqual(k.bumperTouchesWall({ x: 1500 - 140, y: 500, angle: EAST }, geom), false);
});

// ── simulator side ──────────────────────────────────────────────────────────

test('_wallPressImpulse: zero when the clamp did not fire', () => {
  const sim = createSim();
  const j = sim._wallPressImpulse({ x: 2252, y: 500, clamped: false }, EAST, GEOM, 1 / 60);
  assert.strictEqual(j, 0);
});

test('_wallPressImpulse: bumper pressed into the wall yields a positive impulse', () => {
  const sim = createSim();
  const dt = 1 / 60;
  const j = sim._wallPressImpulse({ x: 2252, y: 500, clamped: true }, EAST, GEOM, dt);
  assert.ok(j > 0);
  // Converted back to a force the way _applyForceImpulse does: j / dt.
  assert.ok(Math.abs(j / dt - sim._WALL_PRESS_FORCE_N) < 1e-9);
});

test('_wallPressImpulse: clamped by the chassis side (not the bumper) is zero', () => {
  const sim = createSim();
  // Heading north, clamped against the EAST edge: the chassis side touches it
  // but the bumper (pointing north) is nowhere near.
  const j = sim._wallPressImpulse({ x: 2362 - 80, y: 500, clamped: true }, NORTH, GEOM, 1 / 60);
  assert.strictEqual(j, 0);
});

test('wall press force reads as a pressed force sensor after the EMA settles', () => {
  const sim = createSim();
  const dt = 1 / 60;
  const j = sim._wallPressImpulse({ x: 2252, y: 500, clamped: true }, EAST, GEOM, dt);
  for (let i = 0; i < 30; i++) sim._applyForceImpulse(j, dt, true);
  const r = window_forceReadings(sim.robot.sensors.forceN);
  assert.ok(r.pressed, `forceN=${sim.robot.sensors.forceN} should read as pressed`);
});

function window_forceReadings(n) {
  return require(path.resolve(__dirname, '../../../js/force_sensor_logic.js')).forceToReadings(n);
}
