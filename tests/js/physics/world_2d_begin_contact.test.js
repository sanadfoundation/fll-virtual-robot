'use strict';

// BeginContact -> simulator obstacle-contact dispatch (#52).
//
// World2D hands the registered handler the two BODY pointers of every new
// touching pair; RobotSimulator._onBeginContact turns "robot vs. a tracked
// obstacle" into onObstacleContact() notifications carrying the obstacle's
// label. Stubs Box2D the same way world_2d_force_listener.test.js does.

const test   = require('node:test');
const assert = require('node:assert');
const { createSim } = require('../sim-helper');

function makeStub() {
  let listener = null;
  let nextPtr = 1000;
  const ptrToObj = new Map();
  const objToPtr = new WeakMap();
  const track = (o) => { const p = nextPtr++; ptrToObj.set(p, o); objToPtr.set(o, p); return o; };
  class JSContactListener {}
  class b2World {
    SetContactListener(l) { listener = l; }
    CreateBody() { return track({}); }
    Step() {}
  }
  class b2Vec2 { constructor(x, y) { this.x = x; this.y = y; } }
  return {
    stub: {
      b2World, b2Vec2, JSContactListener,
      b2Contact: 'b2Contact', b2ContactImpulse: 'b2ContactImpulse',
      destroy() {},
      wrapPointer: (p) => ptrToObj.get(p) || null,
      getPointer:  (o) => (o ? objToPtr.get(o) || 0 : 0),
    },
    getListener: () => listener,
    track,
  };
}

async function makeWorld() {
  const { World2D } = await import('../../../js/world_2d.js');
  const { stub, getListener, track } = makeStub();
  const world = new World2D();
  await world.init(stub);
  return { world, getListener, track, stub };
}

function contactBetween(track, stub, bodyA, bodyB) {
  const fa = track({ GetBody: () => bodyA });
  const fb = track({ GetBody: () => bodyB });
  const contact = track({ GetFixtureA: () => fa, GetFixtureB: () => fb });
  return stub.getPointer(contact);
}

test('World2D BeginContact: reports both body pointers to the handler', async () => {
  const { world, getListener, track, stub } = await makeWorld();
  const a = track({}), b = track({});
  const seen = [];
  world.setBeginContactHandler((pa, pb) => seen.push([pa, pb]));
  getListener().BeginContact(contactBetween(track, stub, a, b));
  assert.deepStrictEqual(seen, [[stub.getPointer(a), stub.getPointer(b)]]);
});

test('World2D BeginContact: no handler registered is a safe no-op', async () => {
  const { getListener, track, stub } = await makeWorld();
  getListener().BeginContact(contactBetween(track, stub, track({}), track({})));
});

test('World2D BeginContact: handler can be cleared', async () => {
  const { world, getListener, track, stub } = await makeWorld();
  const seen = [];
  world.setBeginContactHandler(() => seen.push(1));
  world.setBeginContactHandler(null);
  getListener().BeginContact(contactBetween(track, stub, track({}), track({})));
  assert.strictEqual(seen.length, 0);
});

// ── Simulator side ──────────────────────────────────────────────────────────

function simWithBodies() {
  const sim = createSim();
  const robot = {}, obsA = {}, obsB = {}, wall = {};
  const ptrs = new Map([[robot, 1], [obsA, 2], [obsB, 3], [wall, 4]]);
  sim.physics = { bodyPointer: (b) => ptrs.get(b) || 0 };
  sim.robotBody = robot;
  sim._obstacles = [
    { cfg: { label: 'crate' }, body: obsA },
    { cfg: { label: 'barrel' }, body: obsB },
  ];
  const seen = [];
  sim.onObstacleContact((id) => seen.push(id));
  return { sim, seen };
}

test('_onBeginContact: robot touching an obstacle notifies subscribers with its label', () => {
  const { sim, seen } = simWithBodies();
  sim._onBeginContact(1, 2);
  sim._onBeginContact(3, 1);   // pair order must not matter
  assert.deepStrictEqual(seen, ['crate', 'barrel']);
});

test('_onBeginContact: obstacle-vs-obstacle and robot-vs-wall do not notify', () => {
  const { sim, seen } = simWithBodies();
  sim._onBeginContact(2, 3);   // two obstacles
  sim._onBeginContact(1, 4);   // robot vs. untracked body (wall)
  assert.deepStrictEqual(seen, []);
});

test('_onBeginContact: safe before physics is ready', () => {
  const sim = createSim();
  sim.physics = null;
  sim._onBeginContact(1, 2);
});
