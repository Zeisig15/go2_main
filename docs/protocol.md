# Go2 Bridge — JSON Protocol

The bridge (`python -m go2_bridge`) exposes two ZeroMQ sockets:

| Socket | Pattern | Default port | Env var |
|--------|---------|--------------|---------|
| Commands | REQ/REP | 5555 | `GO2_ZMQ_CMD_PORT` |
| Streams | PUB/SUB | 5556 | `GO2_ZMQ_PUB_PORT` |

Clients connect to `tcp://<GO2_BRIDGE_HOST>:<port>`.

## Command channel (REQ/REP)

Every request gets exactly one reply (strict REQ/REP lockstep).

**Request**

```json
{"cmd": "<command>", "params": { ... }}
```

`params` is optional; missing params fall back to the defaults listed below.

**Reply**

```json
{"ok": true, "msg": "human-readable text", "data": null}
```

- `ok` — `false` on unknown command/action, SDK exception, or non-zero SDK code (for `light`).
- `msg` — description or error text.
- `data` — command-specific payload or `null`.

### Commands

| `cmd` | `params` (default) | `data` on success | Notes |
|-------|--------------------|-------------------|-------|
| `action` | `name`: string (required) | `{"code": <int>}` — SDK return code | Blocking SDK call. `name` must be in `list_actions`. `ok` is `true` even if `code != 0`; check `code`. |
| `move` | `vx`, `vy`, `vyaw`: float (`0.0`) | `null` | Sets target velocity only (m/s, m/s, rad/s). Re-sent by the bridge at `GO2_MOVE_HZ` (20 Hz); **reset to zero if no new `move` arrives within `GO2_MOVE_TIMEOUT_MS` (250 ms)**. Clients must keep sending to keep moving. No velocity clamping in the bridge. |
| `stop` | — | `null` | Zeros the target velocity and sends one immediate `Move(0, 0, 0)`. |
| `obstacle_avoidance` | `enabled`: bool (`true`) | `null` | Switches movement between `ObstaclesAvoidClient.Move` (on) and `SportClient.Move` (off). |
| `speed_level` | `level`: int (`1`) | `null` | Clamped to 1–3; `msg` reports the applied level. |
| `light` | `on`: bool (`true`) | `{"code": <int>}` | Head light at max brightness or off. |
| `list_actions` | — | `{"actions": [<string>, ...]}` | |
| `status` | — | `{"obstacle_avoidance": bool, "speed_level": int, "light_on": bool}` | |

Unknown `cmd` → `{"ok": false, "msg": "unknown command: <cmd>", "data": null}`.

Use JSON booleans for `enabled` / `on`. The bridge applies Python `bool()`, so a string such as `"false"` would be treated as `true`.

### Actions (`action.name`)

Defined in `ACTION_REGISTRY` (`go2_bridge/protocol.py`), each mapped to a `SportClient` method:

| Name | SDK method | | Name | SDK method |
|------|-----------|-|------|-----------|
| `stand_up` | `StandUp()` | | `dance2` | `Dance2()` |
| `stand_down` | `StandDown()` | | `heart` | `Heart()` |
| `balance_stand` | `BalanceStand()` | | `front_flip` | `FrontFlip()` |
| `recovery_stand` | `RecoveryStand()` | | `front_jump` | `FrontJump()` |
| `sit` | `Sit()` | | `back_flip` | `BackFlip()` |
| `hello` | `Hello()` | | `left_flip` | `LeftFlip()` |
| `stretch` | `Stretch()` | | `hand_stand` | `HandStand(True)` |
| `dance1` | `Dance1()` | | `damp` | `Damp()` |
| | | | `stop_move` | `StopMove()` |

Safety-relevant: `stop` (bridge command) zeros velocity; `damp` puts all motors into damping mode (soft emergency stop — the robot sinks down); `stop_move` stops the current SDK motion.

## Stream channel (PUB/SUB)

| Topic | Frame format | Rate |
|-------|--------------|------|
| `camera` | multipart `[b"camera", <JPEG bytes>]` | `GO2_CAMERA_FPS` (10) |

Subscribe with the topic filter `b"camera"`. No other topics are published.

## Examples

```json
{"cmd": "status"}
{"cmd": "action", "params": {"name": "stand_up"}}
{"cmd": "move", "params": {"vx": 0.2, "vy": 0.0, "vyaw": 0.0}}
{"cmd": "stop"}
{"cmd": "action", "params": {"name": "damp"}}
```

```python
import zmq

ctx = zmq.Context()
req = ctx.socket(zmq.REQ)
req.connect("tcp://localhost:5555")
req.send_json({"cmd": "status"})
print(req.recv_json())

sub = ctx.socket(zmq.SUB)
sub.connect("tcp://localhost:5556")
sub.subscribe(b"camera")
topic, jpeg = sub.recv_multipart()
```
