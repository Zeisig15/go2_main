"""Talk to the go2_bridge: latest camera frame (SUB) and move/stop commands (REQ)."""

from __future__ import annotations

import os
import threading
import time

import zmq

BRIDGE_HOST = os.getenv("GO2_BRIDGE_HOST", "localhost")
CMD_PORT = int(os.getenv("GO2_ZMQ_CMD_PORT", "5555"))
PUB_PORT = int(os.getenv("GO2_ZMQ_PUB_PORT", "5556"))

REPLY_TIMEOUT_MS = 1000


class FrameGrabber:
    """Keeps only the newest camera frame.

    The bridge publishes ~10 frames/s but the VLM needs 1-3 s per answer, so
    old frames are dropped instead of queued. ZMQ's CONFLATE option cannot be
    used here because the frames are multipart messages.
    """

    def __init__(self, ctx: zmq.Context) -> None:
        self._ctx = ctx
        self._lock = threading.Lock()
        self._frame: bytes | None = None
        self._stamp = 0.0
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True, name="frame-grabber")
        self._thread.start()

    def _loop(self) -> None:
        sub = self._ctx.socket(zmq.SUB)
        sub.setsockopt(zmq.RCVTIMEO, 200)
        sub.setsockopt(zmq.LINGER, 0)
        sub.connect(f"tcp://{BRIDGE_HOST}:{PUB_PORT}")
        sub.subscribe(b"camera")
        while self._running:
            try:
                _topic, data = sub.recv_multipart()
            except zmq.Again:
                continue
            except zmq.ContextTerminated:
                break
            with self._lock:
                self._frame = data
                self._stamp = time.monotonic()
        sub.close()

    def newest(self, newer_than: float = 0.0, wait_s: float = 2.0) -> tuple[bytes, float] | None:
        """Return (jpeg, receive time) of a frame received after `newer_than`, or None."""
        deadline = time.monotonic() + wait_s
        while time.monotonic() < deadline:
            with self._lock:
                if self._frame is not None and self._stamp > newer_than:
                    return self._frame, self._stamp
            time.sleep(0.02)
        return None

    def close(self) -> None:
        self._running = False
        self._thread.join(timeout=1.0)


class BridgeClient:
    """REQ client for move/stop. A REQ socket that misses a reply is unusable,
    so it is rebuilt after every timeout."""

    def __init__(self, ctx: zmq.Context) -> None:
        self._ctx = ctx
        self._sock: zmq.Socket | None = None
        self._connect()

    def _connect(self) -> None:
        if self._sock is not None:
            self._sock.close(linger=0)
        self._sock = self._ctx.socket(zmq.REQ)
        self._sock.setsockopt(zmq.RCVTIMEO, REPLY_TIMEOUT_MS)
        self._sock.setsockopt(zmq.SNDTIMEO, REPLY_TIMEOUT_MS)
        self._sock.setsockopt(zmq.LINGER, 0)
        self._sock.connect(f"tcp://{BRIDGE_HOST}:{CMD_PORT}")

    def request(self, cmd: str, params: dict | None = None) -> dict:
        msg: dict = {"cmd": cmd}
        if params:
            msg["params"] = params
        try:
            self._sock.send_json(msg)
            return self._sock.recv_json()
        except zmq.Again:
            self._connect()
            return {"ok": False, "msg": f"no reply from bridge within {REPLY_TIMEOUT_MS} ms"}

    def move(self, vx: float, vyaw: float) -> dict:
        # vy (sideways) is not used in this exercise.
        return self.request("move", {"vx": vx, "vy": 0.0, "vyaw": vyaw})

    def stop(self) -> bool:
        """Send stop, retrying a few times. Returns True once the bridge confirmed it."""
        for _ in range(3):
            if self.request("stop").get("ok"):
                return True
        return False

    def close(self) -> None:
        if self._sock is not None:
            self._sock.close(linger=0)
            self._sock = None
