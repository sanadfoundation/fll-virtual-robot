# Physics and motion model

## Linear speed

`MM_PER_MS_100` in `js/simulator.js` (and `_MM_PER_MS_AT_100` in `js/blockly_config.js`) is derived as:

```
MM_PER_MS_100 = π × WHEEL_DIA_MM / 360
```

This ensures a velocity command of 1000 deg/sec yields physically honest linear motion. Don't replace the derivation with a hardcoded number — it must track wheel diameter.

## Wheel diameter

Default `WHEEL_DIA_MM = 56` (Spike "small" / Technic 56×28 mm, LEGO part 32019).

The kit also ships an 88×26 mm balloon wheel (LEGO part 49295). To switch:

1. Set `WHEEL_DIA_MM = 88, WHEEL_WIDTH_MM = 26` in `js/simulator.js`
2. Set `_WHEEL_DIA_MM = 88` in `js/blockly_config.js`

Everything downstream (linear speed, deg↔mm conversions, wheel visual in `_drawRobot`, Blockly `_moveRotMM` preamble) derives from those constants. With 88 mm wheels, full-speed linear motion is ~768 mm/s instead of ~488 mm/s.

## Steering

SPIKE 3 semantics (`window.kinematics.steeringToWheels`). The outside wheel always runs at `spd`; the inside wheel ramps linearly from `spd` through 0 to `-spd`:

```
steer 0      → straight          (both wheels at spd)
steer ±50    → pivot             (inside wheel stationary)
steer ±100   → spin in place     (wheels opposite, equal speed)
```

`> 0` = right turn (right wheel is the inside one). Negative `spd` reverses both wheels.

Same convention in `_execCmd('move')`, Blockly generators, and the `motor_pair.move` docstring.

## Physics world (Box2D)

`js/world_2d.js` wraps a Box2D-WASM world (loaded on demand from a CDN). The public API is in millimetres and radians; the engine itself runs in metres so its tolerances behave as designed.

- **Robot:** a kinematic body driven by velocity. It pushes dynamic bodies but is never pushed back.
- **Obstacles:** dynamic bodies with zero gravity (top-down view), so they move only when pushed.
- **Walls:** a static perimeter.
- **Robot vs. walls:** Box2D v2.4 reports no kinematic-vs-static contacts, so `clampRobotPose` in `js/kinematics.js` keeps the robot inside the field instead.
- **Stepping:** steps are capped at 1/60 s and sub-stepped at high simulation speed for stability.
- **Tests** use a stubbed Box2D (`tests/js/kinematic-physics.js`), so verify contact behaviour in the browser.
