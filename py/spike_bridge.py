import json
import sys
import math
import builtins
import js

# ── Phase 1: JS-side messaging shim ──────────────────────────────────────────
# Installed in worker globalThis. Python calls these JS functions instead of
# js.postMessage(...) directly — polyscript intercepts Python-side postMessage
# and triggers a 'runEvent' error, but JS-side self.postMessage is fine.
js.eval(
    "(function(){"
    "  var pending={}, nextId=0;"
    "  globalThis.bridgeSend=function(cmdJson){"
    "    return new Promise(function(resolve){"
    "      var id=++nextId;"
    "      pending[id]=resolve;"
    "      self.postMessage({type:'cmd',id:id,cmd:JSON.parse(cmdJson)});"
    "    });"
    "  };"
    "  globalThis.signalDone =function(){self.postMessage({type:'done'});};"
    "  globalThis.signalError=function(msg){self.postMessage({type:'error',message:msg});};"
    "  self.addEventListener('message',function(e){"
    "    var d=e.data;"
    "    if(d&&d.type==='cmd_result'){"
    "      var r=pending[d.id]; delete pending[d.id];"
    "      if(r) r(JSON.stringify(d.result));"
    "    }"
    "  });"
    "})();"
)

# ── Phase 2: Bridge call ─────────────────────────────────────────────────────
def _default_state():
    return {
        'x': 350, 'y': 163, 'heading': 90,
        'color': 'none', 'distance_mm': 300,
        'yaw_dDeg': 0,
        'motors': {'A': 0, 'B': 0, 'C': 0, 'D': 0, 'E': 0, 'F': 0},
        'force_dn': 0, 'force_pressed': False, 'force_raw': 0,
        'buttons': {'LEFT': 0, 'RIGHT': 0},
        'stopped': False,
    }

_state = _default_state()

# Tests set this to capture commands without round-tripping through JS.
_test_intercept = None

def _bridge_call(cmd):
    """Send a command, return an awaitable that updates _state on reply."""
    if _test_intercept is not None:
        _test_intercept(cmd)
        return _NoopAwaitable()
    return _await_and_update(js.bridgeSend(json.dumps(cmd)))

class _NoopAwaitable:
    def __iter__(self):  return self
    def __next__(self):  raise StopIteration(None)
    def __await__(self): return self

async def _await_and_update(promise):
    """Awaits the JS Promise, updates _state from its JSON reply."""
    result_str = await promise
    _state.update(json.loads(str(result_str)))
    if _state.get('stopped'):
        raise SystemExit

_COLOR_INT_MAP = {
    'none': -1, 'black': 0, 'magenta': 1, 'purple': 2, 'blue': 3,
    'azure': 4, 'turquoise': 5, 'green': 6, 'yellow': 7,
    'orange': 8, 'red': 9, 'white': 10,
}

# ── Port configuration ───────────────────────────────────────────────────────
# Canonical robot wiring. The simulator's drawn robot has 2 wheels (motors A/B)
# plus a color sensor and distance sensor; ports C and D are unwired in the
# default config. Customization will arrive as a separate feature.
_PORT_CONFIG = {
    'A': 'motor',
    'B': 'motor',
    'C': 'color_sensor',
    'D': 'distance_sensor',
    'E': 'force_sensor',
    'F': 'empty',
}

# ── Phase 3: Spike Prime v3 API ──────────────────────────────────────────────
class color:
    BLACK     = 0
    MAGENTA   = 1
    PURPLE    = 2
    BLUE      = 3
    AZURE     = 4
    TURQUOISE = 5
    GREEN     = 6
    YELLOW    = 7
    ORANGE    = 8
    RED       = 9
    WHITE     = 10
    UNKNOWN   = -1

class port:
    # Integer values match the official LEGO Education docs.
    # The bridge converts to wire letters via _port_id() before posting.
    A = 0; B = 1; C = 2; D = 3; E = 4; F = 5

Port = port

_PORT_LETTERS = ('A', 'B', 'C', 'D', 'E', 'F')

# Last-commanded velocity per motor port (deg/sec). Updated when user code
# issues motor.run_for_* / run / run_to_* / stop, read by motor.velocity().
# Without a real dynamics model the honest answer to "current velocity" is
# whatever was last commanded; motor.stop resets to 0.
_motor_velocities = {p: 0 for p in _PORT_LETTERS}

# Per-port anchor for relative_position. relative_position(port) returns
# `absolute_position(port) - _motor_anchors[port]`. reset_relative_position
# updates the anchor so the reading lands at the requested value. Absolute
# encoder values (in _state['motors']) are NOT affected.
_motor_anchors = {p: 0 for p in _PORT_LETTERS}

def _port_id(p):
    """Normalize a user-supplied port (int 0–5 or string 'A'–'F') to its wire letter."""
    if isinstance(p, int) and 0 <= p < len(_PORT_LETTERS):
        return _PORT_LETTERS[p]
    s = str(p)
    if len(s) == 1 and s in 'ABCDEF':
        return s
    return s  # let downstream surface a useful error


def _require(port, expected_kind, op):
    """Validate that `port` has `expected_kind` plugged in. Raises RuntimeError otherwise.
    `op` is the caller name (e.g. 'motor.run') reserved for future diagnostic logging.
    Returns the wire-letter form of the port for downstream use."""
    letter = _port_id(port)
    actual = _PORT_CONFIG.get(letter, 'empty')
    if actual != expected_kind:
        readable = expected_kind.replace('_', ' ')
        raise RuntimeError(
            "port " + letter + " has no " + readable +
            " (configured: " + actual + ")"
        )
    return letter


class motor:
    """Individual-motor API for the SPIKE Prime Technic Angular Motors.

    Hardware reference (LEGO tech specs):
    - Rotation sensor: 360 counts/rev (1° resolution), ±3° accuracy, 100 Hz update.
    - No-load speed: 185 RPM (Medium) / 175 RPM (Large) — ≈1110 / 1050 deg/sec.
    - Max-efficiency speed (rated): 135 RPM ≈ 810 deg/sec at 3.5 Ncm (Medium) / 8 Ncm (Large).
    - Stall torque: 18 Ncm (Medium) / 25 Ncm (Large).
    - `velocity` arguments are degrees per second; negative reverses direction.
    """
    # Stop-mode constants
    COAST       = 0
    BRAKE       = 1
    HOLD        = 2
    CONTINUE    = 3
    SMART_COAST = 4
    SMART_BRAKE = 5
    # Direction constants
    CLOCKWISE        = 0
    COUNTERCLOCKWISE = 1
    SHORTEST_PATH    = 2
    LONGEST_PATH     = 3
    # Status constants
    READY        = 0
    RUNNING      = 1
    STALLED      = 2
    CANCELLED    = 3
    ERROR        = 4
    DISCONNECTED = 5

    @staticmethod
    def run_for_degrees(port, degrees, velocity=360, *, stop=1, acceleration=1000, deceleration=1000):
        letter = _require(port, 'motor', 'motor.run_for_degrees')
        _motor_velocities[letter] = int(velocity)
        return _bridge_call({'type': 'motor_degrees', 'port': letter, 'degrees': degrees, 'velocity': velocity,
                             'stop': stop, 'acceleration': acceleration, 'deceleration': deceleration})

    @staticmethod
    def run_for_time(port, duration, velocity=360, *, stop=1, acceleration=1000, deceleration=1000):
        letter = _require(port, 'motor', 'motor.run_for_time')
        _motor_velocities[letter] = int(velocity)
        return _bridge_call({'type': 'motor_time', 'port': letter, 'time_ms': duration, 'velocity': velocity,
                             'stop': stop, 'acceleration': acceleration, 'deceleration': deceleration})

    @staticmethod
    def run_to_absolute_position(port, position, velocity=360, *, direction=2, stop=1, acceleration=1000, deceleration=1000):
        letter = _require(port, 'motor', 'motor.run_to_absolute_position')
        _motor_velocities[letter] = int(velocity)
        # The simulator's accumulator is unbounded (mm of total wheel rotation),
        # but `absolute_position` is defined on [-180, 179]. Wrap both current
        # and target into that range before computing the rotational delta —
        # then resolve `direction` to a signed delta in [-360, 360] that the
        # simulator can execute as a plain `motor_degrees` rotation.
        raw     = int((_state.get('motors') or {}).get(letter, 0))
        current = ((raw + 180) % 360) - 180
        target  = ((int(position) + 180) % 360) - 180
        cw      = (target - current) % 360       # always in [0, 360)
        if direction == 0:                       # CLOCKWISE
            delta = cw
        elif direction == 1:                     # COUNTERCLOCKWISE
            delta = -180 if cw == 180 else (cw - 360 if cw else 0)
        elif direction == 3:                     # LONGEST_PATH
            delta = 0 if cw == 0 else (cw if cw > 180 else cw - 360)
        else:                                    # SHORTEST_PATH (default)
            delta = cw if cw <= 180 else cw - 360
        return _bridge_call({'type': 'motor_degrees', 'port': letter,
                             'degrees': delta, 'velocity': velocity,
                             'direction': int(direction),
                             'stop': stop, 'acceleration': acceleration, 'deceleration': deceleration})

    @staticmethod
    def run_to_relative_position(port, position, velocity=360, *, stop=1, acceleration=1000, deceleration=1000):
        letter = _require(port, 'motor', 'motor.run_to_relative_position')
        _motor_velocities[letter] = int(velocity)
        # relative_position = absolute - anchor. To land at requested relative
        # position, rotate by (target - current_relative) degrees.
        current_abs = int((_state.get('motors') or {}).get(letter, 0))
        current_rel = current_abs - _motor_anchors.get(letter, 0)
        delta = int(position) - current_rel
        return _bridge_call({'type': 'motor_degrees', 'port': letter,
                             'degrees': delta, 'velocity': velocity})

    @staticmethod
    def run(port, velocity=360, *, acceleration=1000):
        letter = _require(port, 'motor', 'motor.run')
        _motor_velocities[letter] = int(velocity)
        return _bridge_call({'type': 'motor_run', 'port': letter, 'velocity': velocity,
                             'acceleration': acceleration})

    @staticmethod
    def stop(port, *, stop=1):
        letter = _require(port, 'motor', 'motor.stop')
        _motor_velocities[letter] = 0
        return _bridge_call({'type': 'motor_stop', 'port': letter})

    @staticmethod
    def velocity(port):
        letter = _require(port, 'motor', 'motor.velocity')
        return int(_motor_velocities.get(letter, 0))

    @staticmethod
    def absolute_position(port):
        letter = _require(port, 'motor', 'motor.absolute_position')
        # LEGO docs: absolute_position reports the shaft angle in [-180, 179].
        # The sim's encoder accumulator is unbounded (signed degrees since
        # boot), so wrap into the documented range at the boundary. The raw
        # accumulator stays unwrapped — relative_position needs it, and
        # run_to_absolute_position wraps locally for its own direction math.
        raw = int((_state.get('motors') or {}).get(letter, 0))
        return ((raw + 180) % 360) - 180

    @staticmethod
    def relative_position(port):
        letter = _require(port, 'motor', 'motor.relative_position')
        absolute = int((_state.get('motors') or {}).get(letter, 0))
        return absolute - _motor_anchors.get(letter, 0)

    @staticmethod
    def reset_relative_position(port, position=0):
        letter = _require(port, 'motor', 'motor.reset_relative_position')
        # Anchor such that relative_position(port) == position immediately.
        # relative = absolute - anchor ⇒ anchor = absolute - target_relative.
        absolute = int((_state.get('motors') or {}).get(letter, 0))
        _motor_anchors[letter] = absolute - int(position)
        return _NoopAwaitable()

    @staticmethod
    def get_duty_cycle(port):
        _require(port, 'motor', 'motor.get_duty_cycle')
        return 0

    @staticmethod
    def set_duty_cycle(port, pwm):
        _require(port, 'motor', 'motor.set_duty_cycle')
        return _NoopAwaitable()


class motor_pair:
    PAIR_1 = 0; PAIR_2 = 1; PAIR_3 = 2

    @staticmethod
    def pair(pair, left_motor, right_motor):
        left_letter  = _require(left_motor,  'motor', 'motor_pair.pair')
        right_letter = _require(right_motor, 'motor', 'motor_pair.pair')
        return _bridge_call({'type': 'pair', 'pair_id': pair,
                             'left': left_letter, 'right': right_letter})

    @staticmethod
    def unpair(pair):
        return _NoopAwaitable()

    @staticmethod
    def move(pair, steering, *, velocity=360, acceleration=1000):
        return _bridge_call({'type': 'start', 'pair_id': pair, 'steering': steering, 'speed': velocity,
                             'acceleration': acceleration})

    @staticmethod
    def move_for_degrees(pair, degrees, steering=0, *, velocity=360, stop=1, acceleration=1000, deceleration=1000):
        return _bridge_call({'type': 'move', 'pair_id': pair, 'steering': steering,
                             'speed': velocity, 'amount': degrees, 'unit': 'degrees',
                             'stop': stop, 'acceleration': acceleration, 'deceleration': deceleration})

    @staticmethod
    def move_for_time(pair, duration, steering=0, *, velocity=360, stop=1, acceleration=1000, deceleration=1000):
        degrees = velocity * (duration / 1000.0)
        return _bridge_call({'type': 'move', 'pair_id': pair, 'steering': steering,
                             'speed': velocity, 'amount': degrees, 'unit': 'degrees',
                             'duration_ms': duration,
                             'stop': stop, 'acceleration': acceleration, 'deceleration': deceleration})

    @staticmethod
    def move_tank(pair, left_velocity, right_velocity, *, acceleration=1000):
        return _bridge_call({'type': 'start_tank', 'pair_id': pair,
                             'left_speed': left_velocity, 'right_speed': right_velocity,
                             'acceleration': acceleration})

    @staticmethod
    def move_tank_for_degrees(pair, degrees, left_velocity, right_velocity,
                              *, stop=1, acceleration=1000, deceleration=1000):
        return _bridge_call({'type': 'move_tank', 'pair_id': pair,
                             'left_speed': left_velocity, 'right_speed': right_velocity,
                             'amount': degrees, 'unit': 'degrees',
                             'stop': stop, 'acceleration': acceleration, 'deceleration': deceleration})

    @staticmethod
    def move_tank_for_time(pair, left_velocity, right_velocity, duration,
                           *, stop=1, acceleration=1000, deceleration=1000):
        max_v = max(abs(left_velocity), abs(right_velocity), 1)
        degrees = max_v * (duration / 1000.0)
        return _bridge_call({'type': 'move_tank', 'pair_id': pair,
                             'left_speed': left_velocity, 'right_speed': right_velocity,
                             'amount': degrees, 'unit': 'degrees',
                             'duration_ms': duration,
                             'stop': stop, 'acceleration': acceleration, 'deceleration': deceleration})

    @staticmethod
    def stop(pair, *, stop=1):
        return _bridge_call({'type': 'stop', 'pair_id': pair})


class color_sensor:
    """Technic Color Sensor API.

    Hardware reference (LEGO tech specs):
    - 100 Hz sample rate, optimal reading distance ~16 mm.
    - Reflectivity: 0 (non-reflective) – 100 (very reflective).
    - Ambient light: 0 (dark) – 100 (bright).
    - Hardware reliably distinguishes 8 LEGO-classified colors (white, blue,
      black, green, yellow, red, medium azur, bright reddish violet); the API
      reports the wider 12-value `color.*` palette.
    - LED output: 3 white LEDs (4000 K), 0–100% in 1% steps. Cannot be driven
      while the sensor is in color or light-sensing mode.
    """
    @staticmethod
    def color(port):
        _require(port, 'color_sensor', 'color_sensor.color')
        return int(_COLOR_INT_MAP.get(str(_state.get('color', 'none')), -1))

    @staticmethod
    def reflection(port):
        _require(port, 'color_sensor', 'color_sensor.reflection')
        return int(_state.get('reflection', 50))

    @staticmethod
    def rgbi(port):
        _require(port, 'color_sensor', 'color_sensor.rgbi')
        raw = _state.get('rgb', [128, 128, 128])
        return (int(raw[0]), int(raw[1]), int(raw[2]), 0)


class distance_sensor:
    """Technic Distance Sensor API.

    Hardware reference (LEGO tech specs):
    - Ultrasonic; 100 Hz sample rate.
    - Distance range: 50–2000 mm ±20 mm, 1 mm resolution.
    - Fast-distance mode: 50–300 mm ±15 mm.
    - Entrance (beam) angle: ±35° (varies with distance).
    - Four white LED segments (4000 K) around the "eyes," individually 0–100%.
    - Below the 50 mm blind zone the sensor reports no object (returns -1 here).
    """
    @staticmethod
    def distance(port):
        _require(port, 'distance_sensor', 'distance_sensor.distance')
        v = int(_state.get('distance_mm', 300))
        # Tech spec: 50–2000 mm range; below 50 mm is the ultrasonic blind
        # zone (the simulator returns the OOR sentinel 9999 in both cases).
        return v if v < 9999 else -1

    @staticmethod
    def clear(port):
        _require(port, 'distance_sensor', 'distance_sensor.clear')

    @staticmethod
    def get_pixel(port, x, y):
        _require(port, 'distance_sensor', 'distance_sensor.get_pixel')
        return 0

    @staticmethod
    def set_pixel(port, x, y, intensity):
        _require(port, 'distance_sensor', 'distance_sensor.set_pixel')

    @staticmethod
    def show(port, pixels):
        _require(port, 'distance_sensor', 'distance_sensor.show')


class force_sensor:
    """Technic Force Sensor API. Port E is wired to 'force_sensor' in the
    canonical config; calls on other ports raise via _require().

    Hardware reference (LEGO tech specs):
    - Touch sensing: 0.5–1.0 N activation force, activation depth 0–2 mm
      (binary output).
    - Tap sensing: 0–3 output covering single tap, quick tap, press-and-hold.
    - Force sensing: 2.5–10 N range, 0.1 N steps, ±0.65 N accuracy; output
      capped at 10 N. Activation depth 2–8 mm.
    - 100 Hz sample rate (internal peak / force-filter mode runs at 1 kHz).
    """

    @staticmethod
    def force(port):
        _require(port, 'force_sensor', 'force_sensor.force')
        return int(_state.get('force_dn', 0))

    @staticmethod
    def pressed(port):
        _require(port, 'force_sensor', 'force_sensor.pressed')
        return bool(_state.get('force_pressed', False))

    @staticmethod
    def raw(port):
        _require(port, 'force_sensor', 'force_sensor.raw')
        return int(_state.get('force_raw', 0))


class _LightMatrix:
    # Built-in IMAGE_* constants — values match the official LEGO docs.
    IMAGE_HEART=1; IMAGE_HEART_SMALL=2; IMAGE_HAPPY=3; IMAGE_SMILE=4
    IMAGE_SAD=5; IMAGE_CONFUSED=6; IMAGE_ANGRY=7; IMAGE_ASLEEP=8
    IMAGE_SURPRISED=9; IMAGE_SILLY=10; IMAGE_FABULOUS=11; IMAGE_MEH=12
    IMAGE_YES=13; IMAGE_NO=14
    IMAGE_CLOCK12=15; IMAGE_CLOCK1=16; IMAGE_CLOCK2=17; IMAGE_CLOCK3=18
    IMAGE_CLOCK4=19; IMAGE_CLOCK5=20; IMAGE_CLOCK6=21; IMAGE_CLOCK7=22
    IMAGE_CLOCK8=23; IMAGE_CLOCK9=24; IMAGE_CLOCK10=25; IMAGE_CLOCK11=26
    IMAGE_ARROW_N=27; IMAGE_ARROW_NE=28; IMAGE_ARROW_E=29; IMAGE_ARROW_SE=30
    IMAGE_ARROW_S=31; IMAGE_ARROW_SW=32; IMAGE_ARROW_W=33; IMAGE_ARROW_NW=34
    IMAGE_GO_RIGHT=35; IMAGE_GO_LEFT=36; IMAGE_GO_UP=37; IMAGE_GO_DOWN=38
    IMAGE_TRIANGLE=39; IMAGE_TRIANGLE_LEFT=40; IMAGE_CHESSBOARD=41
    IMAGE_DIAMOND=42; IMAGE_DIAMOND_SMALL=43; IMAGE_SQUARE=44; IMAGE_SQUARE_SMALL=45
    IMAGE_RABBIT=46; IMAGE_COW=47
    IMAGE_MUSIC_CROTCHET=48; IMAGE_MUSIC_QUAVER=49; IMAGE_MUSIC_QUAVERS=50
    IMAGE_PITCHFORK=51; IMAGE_XMAS=52; IMAGE_PACMAN=53; IMAGE_TARGET=54
    IMAGE_TSHIRT=55; IMAGE_ROLLERSKATE=56; IMAGE_DUCK=57; IMAGE_HOUSE=58
    IMAGE_TORTOISE=59; IMAGE_BUTTERFLY=60; IMAGE_STICKFIGURE=61
    IMAGE_GHOST=62; IMAGE_SWORD=63; IMAGE_GIRAFFE=64; IMAGE_SKULL=65
    IMAGE_UMBRELLA=66; IMAGE_SNAKE=67

    def write(self, text, intensity=100, time_per_character=500):
        return _bridge_call({'type': 'hub_display', 'text': str(text)})

    def show(self, pixels):
        return _bridge_call({'type': 'hub_image', 'image': 'CUSTOM'})

    def show_image(self, image):
        return _bridge_call({'type': 'hub_image', 'image': str(image)})

    def set_pixel(self, x, y, intensity=100):
        return _bridge_call({'type': 'hub_pixel', 'x': x, 'y': y, 'brightness': intensity})

    def get_pixel(self, x, y):
        return 0

    def clear(self):
        return _bridge_call({'type': 'hub_display_off'})

    def off(self):
        return _bridge_call({'type': 'hub_display_off'})

    def get_orientation(self):
        # Mirrors _state['orientation'] which is kept in sync locally by
        # set_orientation (so the call returns synchronously per LEGO docs).
        return int(_state.get('orientation', 0))

    def set_orientation(self, top):
        # Per LEGO docs this is synchronous and returns the *previous*
        # orientation int. We update local _state immediately so a subsequent
        # get_orientation() reflects the change without a bridge round-trip;
        # the bridge call itself is dispatched eagerly inside _bridge_call
        # (its side effect — js.bridgeSend — runs even if the returned
        # coroutine is never awaited).
        prev = int(_state.get('orientation', 0))
        _state['orientation'] = int(top) % 4
        _bridge_call({'type': 'hub_orientation', 'mode': 'set', 'top': int(top)})
        return prev


class _Speaker:
    # Channel + waveform constants (match official docs).
    ANY              = -2
    DEFAULT          = -1
    WAVEFORM_SINE    = 1
    WAVEFORM_SQUARE  = 2
    WAVEFORM_SAWTOOTH = 3
    WAVEFORM_TRIANGLE = 1   # docs publish 1; simulator ignores it

    def beep(self, freq=440, duration=500, volume=100, *,
             attack=0, decay=0, sustain=100, release=0, transition=10,
             waveform=1, channel=-1):
        # Convert Hz → MIDI note for the simulator's audio engine
        note = round(69 + 12 * math.log2(freq / 440)) if freq > 0 else 69
        return _bridge_call({'type': 'beep', 'note': note, 'duration': duration / 1000.0})

    def stop(self):
        return _NoopAwaitable()

    def volume(self, volume):
        return _NoopAwaitable()


class _MotionSensor:
    TAPPED        = 0
    DOUBLE_TAPPED = 1
    SHAKEN        = 2
    FALLING       = 3
    UNKNOWN       = -1
    TOP    = 0; FRONT  = 1; RIGHT  = 2
    BOTTOM = 3; BACK   = 4; LEFT   = 5

    def tilt_angles(self):
        # Returns (yaw, pitch, roll) in decidegrees per LEGO convention.
        # Top-down sim has no third axis, so pitch and roll are always 0.
        return (_state.get('yaw_dDeg', 0), 0, 0)
    def angular_velocity(self, raw_unfiltered=False): return (0, 0, 0)
    def acceleration(self, raw_unfiltered=False):     return (0, 0, 981)
    def reset_yaw(self, angle=0):
        # angle is in degrees per LEGO docs; the bridge command carries decidegrees.
        return _bridge_call({'type': 'reset_yaw', 'angle_dDeg': int(angle) * 10})
    def gesture(self):                                return self.UNKNOWN
    def stable(self):                                 return True
    def up_face(self):                                return self.TOP
    def quaternion(self):                             return (1.0, 0.0, 0.0, 0.0)
    def tap_count(self):                              return 0
    def reset_tap_count(self):                        pass
    def get_yaw_face(self):                           return self.TOP
    def set_yaw_face(self, up):                       return True


class _Button:
    LEFT  = 1
    RIGHT = 2

    # _BUTTON_NAMES maps int constants to the keys used in _state['buttons'].
    # The sim writes 'LEFT' / 'RIGHT' (matching the LEGO constant names).
    _BUTTON_NAMES = {1: 'LEFT', 2: 'RIGHT'}

    def pressed(self, button):
        # Per LEGO docs: returns ms-held duration (0 if not currently held).
        # Sim populates _state['buttons'][name] from the UI (or test seeding).
        name = self._BUTTON_NAMES.get(int(button))
        if name is None:
            return 0
        buttons = _state.get('buttons') or {}
        return int(buttons.get(name, 0))


class _Light:
    # `light` argument constants per LEGO docs:
    #   hub.light.POWER   — the centre power-button RGB LED.
    #   hub.light.CONNECT — the small Bluetooth pairing indicator.
    POWER   = 0
    CONNECT = 1

    def color(self, light, c):
        # `c` is an int from the `color` module (0..10, plus -1 = UNKNOWN).
        # The simulator's `_execCmd('hub_light')` clamps unknown values to 0,
        # so the bridge can pass them through untouched.
        return _bridge_call({
            'type':  'hub_light',
            'light': int(light),
            'color': int(c),
        })


class _Hub:
    """SPIKE Prime Technic Large Hub.

    Hardware reference (LEGO tech specs):
    - 6 LPF2 input/output ports A–F (E and F prepared for "high-speed").
    - 5×5 white LED matrix; each LED individually dimmable in 10 steps.
    - Six-axis IMU: three-axis accelerometer + three-axis gyroscope.
    - Three-button interface: Center (power + program select + RGB LED), Left, Right.
    - Speaker: 12-bit, 16 kHz mono.
    - Bluetooth 4.2 Classic + BLE, USB.
    - 100 MHz Cortex-M4, 320 KB RAM, 1 MB flash, 32 MB storage.
    - 88 × 56 × 32 mm, 63 g (without battery).
    """
    def __init__(self):
        self.light_matrix  = _LightMatrix()
        self.sound         = _Speaker()
        # `hub.speaker` is a simulator-only alias kept for older student code;
        # the official LEGO API only documents `hub.sound`.
        self.speaker       = self.sound
        self.motion_sensor = _MotionSensor()
        self.button        = _Button()
        self.light         = _Light()
        self.port          = port

    def device_uuid(self): return 'simulator'
    def hardware_id(self): return 'simulator'
    def power_off(self):   return 0
    def temperature(self): return 250


hub = _Hub()

# Stores the user's coroutine from runloop.run() so _handle_run can await it.
_user_coro = None

class runloop:
    @staticmethod
    def run(*funcs):
        global _user_coro
        if _test_intercept is not None:
            # Test mode: drive synchronously — _NoopAwaitable terminates
            # immediately, so commands captured by _test_intercept are
            # recorded in order.
            for coro in funcs:
                try:
                    while True:
                        coro.send(None)
                except StopIteration:
                    pass
        else:
            # Production: store coroutine(s) for _handle_run to await on the
            # asyncio loop (where JS Promises actually resolve).
            if len(funcs) == 1:
                _user_coro = funcs[0]
            else:
                # Real Spike runs the functions as concurrent tasks;
                # asyncio.gather mirrors that — each task is scheduled
                # independently and interleaves at its own await points.
                async def _all():
                    await asyncio.gather(*funcs)
                _user_coro = _all()

    @staticmethod
    def sleep_ms(duration):
        return _bridge_call({'type': 'wait', 'ms': int(duration)})

    @staticmethod
    def until(function, timeout=0):
        return _NoopAwaitable()


def wait(ms):
    return _bridge_call({'type': 'wait', 'ms': int(ms)})


# ── Phase 4: print override ──────────────────────────────────────────────────
_orig_print = builtins.print

def _py_print(*args, **kwargs):
    text = kwargs.get('sep', ' ').join(str(a) for a in args)
    _bridge_call({'type': 'print', 'text': text})
    _orig_print(*args, **kwargs)

builtins.print = _py_print


# ── Phase 5: SPIKE3 stub modules ─────────────────────────────────────────────
class orientation:
    UP = 0; RIGHT = 1; DOWN = 2; LEFT = 3


class device:
    @staticmethod
    def data(port):                       return ()
    @staticmethod
    def id(port):                         return 0
    @staticmethod
    def ready(port):                      return False
    @staticmethod
    def get_duty_cycle(port):             return 0
    @staticmethod
    def set_duty_cycle(port, duty_cycle): pass


class color_matrix:
    @staticmethod
    def clear(port):                  pass
    @staticmethod
    def get_pixel(port, x, y):        return (0, 0)
    @staticmethod
    def set_pixel(port, x, y, pixel): pass
    @staticmethod
    def show(port, pixels):           pass


class _AppSound:
    @staticmethod
    def play(sound_name, volume=100, pitch=0, pan=0): return _NoopAwaitable()
    @staticmethod
    def stop():                                       return _NoopAwaitable()
    @staticmethod
    def set_attributes(volume, pitch, pan):           pass


class _AppMusic:
    DRUM_SNARE=1; DRUM_BASS=2; DRUM_SIDE_STICK=3; DRUM_CRASH_CYMBAL=4
    DRUM_OPEN_HI_HAT=5; DRUM_CLOSED_HI_HAT=6; DRUM_TAMBOURINE=7
    DRUM_HAND_CLAP=8; DRUM_CLAVES=9; DRUM_WOOD_BLOCK=10; DRUM_COWBELL=11
    DRUM_TRIANGLE=12; DRUM_BONGO=13; DRUM_CONGA=14; DRUM_CABASA=15
    DRUM_GUIRO=16; DRUM_VIBRASLAP=17; DRUM_CUICA=18
    INSTRUMENT_PIANO=1; INSTRUMENT_ELECTRIC_PIANO=2; INSTRUMENT_ORGAN=3
    INSTRUMENT_GUITAR=4; INSTRUMENT_ELECTRIC_GUITAR=5; INSTRUMENT_BASS=6
    INSTRUMENT_PIZZICATO=7; INSTRUMENT_CELLO=8; INSTRUMENT_TROMBONE=9
    INSTRUMENT_CLARINET=10; INSTRUMENT_SAXOPHONE=11; INSTRUMENT_FLUTE=12
    INSTRUMENT_WOODEN_FLUTE=13; INSTRUMENT_BASSOON=14; INSTRUMENT_CHOIR=15
    INSTRUMENT_VIBRAPHONE=16; INSTRUMENT_MUSIC_BOX=17; INSTRUMENT_STEEL_DRUM=18
    INSTRUMENT_MARIMBA=19; INSTRUMENT_SYNTH_LEAD=20; INSTRUMENT_SYNTH_PAD=21

    @staticmethod
    def play_drum(drum):                             pass
    @staticmethod
    def play_instrument(instrument, note, duration): pass


class _AppDisplay:
    IMAGE_ROBOT_1=1; IMAGE_ROBOT_2=2; IMAGE_ROBOT_3=3; IMAGE_ROBOT_4=4; IMAGE_ROBOT_5=5
    IMAGE_HUB_1=6; IMAGE_HUB_2=7; IMAGE_HUB_3=8; IMAGE_HUB_4=9
    IMAGE_AMUSEMENT_PARK=10; IMAGE_BEACH=11; IMAGE_HAUNTED_HOUSE=12; IMAGE_CARNIVAL=13
    IMAGE_BOOKSHELF=14; IMAGE_PLAYGROUND=15; IMAGE_MOON=16; IMAGE_CAVE=17
    IMAGE_OCEAN=18; IMAGE_POLAR_BEAR=19; IMAGE_PARK=20; IMAGE_RANDOM=21

    @staticmethod
    def show(fullscreen=False): pass
    @staticmethod
    def hide():                 pass
    @staticmethod
    def image(image):           pass
    @staticmethod
    def text(text):             pass


class _AppBarGraph:
    @staticmethod
    def show(fullscreen=False):  pass
    @staticmethod
    def hide():                  pass
    @staticmethod
    def set_value(color, value): pass
    @staticmethod
    def change(color, value):    pass
    @staticmethod
    def get_value(color):        return _NoopAwaitable()
    @staticmethod
    def clear_all():             pass


class _AppLineGraph:
    @staticmethod
    def show(fullscreen=False): pass
    @staticmethod
    def hide():                 pass
    @staticmethod
    def plot(color, x, y):      pass
    @staticmethod
    def clear(color):           pass
    @staticmethod
    def clear_all():            pass
    @staticmethod
    def get_last(color):        return _NoopAwaitable()
    @staticmethod
    def get_average(color):     return _NoopAwaitable()
    @staticmethod
    def get_min(color):         return _NoopAwaitable()
    @staticmethod
    def get_max(color):         return _NoopAwaitable()


class _App:
    sound     = _AppSound()
    music     = _AppMusic()
    display   = _AppDisplay()
    bargraph  = _AppBarGraph()
    linegraph = _AppLineGraph()


app = _App()


# ── Phase 6: Module injection ────────────────────────────────────────────────
class _HubModule:
    light_matrix  = hub.light_matrix
    speaker       = hub.speaker
    sound         = hub.speaker
    motion_sensor = hub.motion_sensor
    button        = hub.button
    light         = hub.light
    port          = port

    def device_uuid(self): return hub.device_uuid()
    def hardware_id(self): return hub.hardware_id()
    def power_off(self):   return hub.power_off()
    def temperature(self): return hub.temperature()


# ── sim: simulator-only helpers ──────────────────────────────────────────────
# This module is NOT in the official Spike Prime API; it's exposed by the
# simulator so kids can push values to the live watch panel directly. v1 has
# one function: watch(name, value) or watch(name=value, ...).
class _Sim:
    @staticmethod
    def watch(name=None, value=None, **kwargs):
        last = None
        if name is not None:
            last = _bridge_call({'type': 'var_update',
                                 'name': str(name), 'value': value})
        for k, v in kwargs.items():
            last = _bridge_call({'type': 'var_update',
                                 'name': k, 'value': v})
        return last

sim = _Sim()

sys.modules['hub']             = _HubModule()
sys.modules['app']             = app
sys.modules['motor']           = motor
sys.modules['motor_pair']      = motor_pair
sys.modules['runloop']         = runloop
sys.modules['color_sensor']    = color_sensor
sys.modules['distance_sensor'] = distance_sensor
sys.modules['force_sensor']    = force_sensor
sys.modules['color']           = color
sys.modules['orientation']     = orientation
sys.modules['device']          = device
sys.modules['color_matrix']    = color_matrix
sys.modules['sim']             = sim


# ── Phase 7: Worker message handler ──────────────────────────────────────────
async def _handle_run(code):
    global _user_coro
    _user_coro = None
    # Reset cached sensor _state to spawn defaults so a re-run's first
    # sensor reads don't return the previous run's final values.
    _state.clear()
    _state.update(_default_state())
    # Reset per-port relative-position anchors so the new run sees
    # relative_position == absolute_position until reset_relative_position
    # is called.
    for p in _PORT_LETTERS:
        _motor_anchors[p] = 0
        _motor_velocities[p] = 0
    # Sync once before user code so sensor reads issued before any motion
    # command reflect the simulator's live state (placed pose, current zone)
    # rather than the spawn defaults.
    await _bridge_call({'type': 'read_sensors'})
    try:
        exec(code, {})
        if _user_coro is not None:
            await _user_coro
        js.signalDone()
    except SystemExit:
        js.signalDone()
    except Exception as e:
        msg = str(type(e).__name__) + ': ' + str(e)
        js.signalError(msg)

try:
    import asyncio
except ImportError:
    import uasyncio as asyncio

def _on_message(event):
    msg_type = str(event.data.type)
    if msg_type == 'run':
        asyncio.create_task(_handle_run(str(event.data.code)))

# Main thread uses xworker.ready Promise to detect worker readiness,
# so we don't post a 'ready' message here — that would trigger polyscript's
# internal one-shot RPC listener and fire a runEvent console error.
js.addEventListener('message', _on_message)
