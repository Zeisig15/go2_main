# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Course Context (CAS PAIR, ZHAW — Physical AI & Robotics)

This repo is a course assignment: a reusable interface layer for the Go2 so that clients can drive the robot without knowing the Unitree SDK (ZMQ bridge + JSON protocol for actions, movement, camera streaming).

**Hardware / setup** (placeholders still to be filled in by the user):
- Robot: Unitree Go2 `<Air / Pro / EDU>`
- Connection: Ethernet, PC interface `<e.g. eth0 / enp3s0>` (bridge default is `eno1`, set via `GO2_NETWORK_INTERFACE`)
- IPs: PC `<192.168.123.x>` (INSTALL.md uses `192.168.123.100`), Go2 `192.168.123.161`
- SDK: `unitree_sdk2_python`, version `<…>`
- OS / Python: `<Ubuntu …>`, Python 3.11 (the venv `go2_py311/` is 3.11)

## Rules (must follow)

- **Never run motion commands against the real robot yourself.** Show the exact command (CLI call, ZMQ message, MCP tool call) and wait for the user's explicit OK. This includes `move`, motion actions (`stand_up`, flips, dances, …) and anything that starts the bridge with a robot attached.
- Start with low velocities, and always keep a stop path in the code: `stop` command, `damp` action, and the 250 ms movement timeout.
- Test against a mock/simulator first where possible (`go2_mcp/dummy_server.py` + `dummy_simulator.py`).
- Document the JSON protocol in `docs/protocol.md` and keep it in sync whenever commands, params or topics change.
- Explanations to the user in **German**; code comments in **English**.

## Project Overview

A reusable interface layer for the Unitree Go2 quadruped robot. A ZeroMQ bridge process (`go2_bridge`) is the only component that talks to the Unitree SDK; it exposes a JSON protocol for actions, movement, and camera streaming. Three clients sit on top of it — a CLI (`go2_client/cli_client.py`), a FastAPI web app (`go2_webapp`), and an MCP server (`go2_mcp`) — and can all run at once. `robot_controller.py` is a legacy workshop-demo controller that was ported to talk to the bridge.

User-facing docs: `README.md` (protocol, action list, config table, client usage) and `INSTALL.md` (venv, SDK install, network setup, troubleshooting).

## Environment

- Python **3.11** venv at `go2_py311/` (cyclonedds may not work on 3.12+). `unitree_sdk2_python/` is a separate clone installed with `pip install -e`; neither is committed.
- `pip install -r requirements_bridge.txt` (pyzmq, fastapi, uvicorn, mcp).
- There is no test suite, linter, or build step.

## Running

```bash
source go2_py311/bin/activate

GO2_NETWORK_INTERFACE=eno1 python -m go2_bridge   # needs robot on the network (host IP 192.168.123.100)
python go2_client/cli_client.py status            # also: action <name>, move vx vy vyaw, stop, camera_frame, ...
python -m go2_webapp                              # http://localhost:8080
python -m go2_mcp                                 # MCP over stdio; `mcp dev go2_mcp/server.py` for the inspector
```

**Without a robot:** `python go2_mcp/dummy_server.py` is a drop-in MCP server with the same tool interface as `server.py` that keeps state in memory (no bridge, no SDK) and writes it to `GO2_DUMMY_STATE_FILE` (default `/tmp/go2_dummy_state.json`). Run `python go2_mcp/dummy_simulator.py` in another terminal for a live ASCII view of that state. Keep its tool signatures in sync when changing `server.py`. Only the MCP path has a dummy; the CLI and web app need a real bridge.

## Architecture

- **Bridge** (`go2_bridge/__main__.py`) wires together `Robot` (SDK wrapper in `robot.py`) and three daemon threads: `command_handler` (REQ/REP, port 5555), `movement_loop` (20 Hz), and `camera_publisher` (PUB, port 5556). SIGINT/SIGTERM zeros velocity, calls `UseRemoteCommandFromApi(False)`, and terminates the ZMQ context.
- **Movement safety:** a `move` command only sets the target velocity. The movement loop re-sends it at 20 Hz and zeros it if no new `move` arrives within 250 ms, so clients must keep sending `move` to keep moving (the web app does this while keys are held). Moves go through `ObstaclesAvoidClient.Move` when obstacle avoidance is on, and through `SportClient.Move` when it is off.
- **Protocol:** requests look like `{"cmd", "params"}` and replies like `{"ok", "msg", "data"}` (helpers are in `protocol.py`). The only PUB topic is `camera`, sent as multipart `[b"camera", jpeg_bytes]`. No `state` topic is published.
- **Actions:** `ACTION_REGISTRY` in `protocol.py` maps action names to `SportClient` method names and args. Adding an entry there exposes the action to every client through `list_actions`. `dummy_server.py` has its own hard-coded `ACTIONS` list.
- **Adding a new command** means changing several places: `CommandHandler._dispatch` plus a `_handle_*` method, a `Robot` method if the command touches the SDK, and then each client that should support it (CLI subcommand, web app route/UI in `static/app.js`, `@mcp.tool` in `server.py`, and `dummy_server.py`).
- **Config:** the bridge reads env vars through `go2_bridge/config.py`. The clients do **not** import it; each one reads `GO2_BRIDGE_HOST` / `GO2_ZMQ_CMD_PORT` / `GO2_ZMQ_PUB_PORT` itself. The full variable table is in README.md.
- **Web app** uses `zmq.asyncio`. It proxies HTTP commands to the bridge and relays camera frames over a WebSocket to the browser, which shows them as blob URLs in an `<img>` tag.
- **MCP server** is a thin synchronous ZMQ client. `get_camera_frame` subscribes to the PUB socket, takes one frame, and returns it as base64 JPEG `ImageContent`.

## SDK Gotchas

- `SportClient.Move()` and `ObstaclesAvoidClient.Move()` are fire-and-forget (`_CallNoReply`), so they are safe to call at 20 Hz. All other sport actions are blocking `_Call()` RPCs.
- `VideoClient.GetImageSample()` returns `(code, list_of_ints)`. Convert the list with `bytes(data)`.
- To initialize obstacle avoidance, poll `SwitchGet()` and keep re-sending `SwitchSet(True)` until it is confirmed (the pattern from `unitree_sdk2_python/example/obstacles_avoid/obstacles_avoid_move.py`).
- `UseRemoteCommandFromApi(True)` takes about 500 ms before the first move takes effect. Always call `UseRemoteCommandFromApi(False)` on shutdown.
- The robot ignores move commands unless it is standing (`stand_up`).
- SDK reference files: `unitree_sdk2py/go2/sport/sport_client.py`, `go2/obstacles_avoid/obstacles_avoid_client.py`, `go2/video/video_client.py`.
