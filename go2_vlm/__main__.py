"""Drive the Go2 with a VLM: stop, look, ask, act, repeat.

Each step:
  1. the dog stands still (no command, or an explicit stop)
  2. grab a fresh camera frame, draw the overlay, send it to the VLM
  3. turn the answer into (vx, vyaw), clamp it to the speed caps
  4. hold that velocity for --act-s seconds (re-sent at 10 Hz, because the
     bridge zeroes the velocity after 250 ms without a command), then stop

Stop-and-think instead of driving while waiting: a VLM answer takes seconds,
and a command based on an image that old would steer into what is in front of
the dog *now*.

Dry run is the default: commands are printed, never sent. --live sends them,
and only works with --source bridge.

    python -m go2_vlm --source webcam                     # dry run, laptop camera
    python -m go2_vlm --source folder --images shots/     # dry run, saved pictures
    python -m go2_vlm --source bridge                     # dry run, the dog's camera
    python -m go2_vlm --source bridge --live              # the dog moves
"""

from __future__ import annotations

import argparse
import signal
import sys
import time
from pathlib import Path

import cv2
import numpy as np

from go2_vlm.decide import SCHEMAS, to_velocity
from go2_vlm.overlay import OVERLAYS
from go2_vlm.runlog import RunLog
from go2_vlm.vlm import AUTH_ERROR, DEFAULT_MODEL, Vlm

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"

# Course limits for development: 0.3 m/s forward, 0.6 rad/s turning.
MAX_VX = 0.3
MAX_VYAW = 0.6
RESEND_PERIOD_S = 0.1          # bridge timeout is 250 ms, resend well inside it
FRAME_WAIT_S = 2.0             # how long to wait for a fresh frame before giving up


# --------------------------------------------------------------------------
# Image sources: each returns JPEG bytes, or None when there is no new image.
# --------------------------------------------------------------------------

class BridgeSource:
    """The dog's front camera, through the go2_bridge PUB socket."""

    def __init__(self, ctx) -> None:
        from go2_vlm.bridge import FrameGrabber
        self._grabber = FrameGrabber(ctx)
        self._last_stamp = 0.0

    def grab(self, newer_than: float) -> bytes | None:
        # Only frames taken after the dog stopped: no motion blur, no stale view.
        got = self._grabber.newest(newer_than=max(newer_than, self._last_stamp), wait_s=FRAME_WAIT_S)
        if got is None:
            return None
        jpeg, self._last_stamp = got
        return jpeg

    def close(self) -> None:
        self._grabber.close()


class WebcamSource:
    """A local camera, for trying prompts at the desk."""

    def __init__(self, index: int) -> None:
        self._cap = cv2.VideoCapture(index)
        if not self._cap.isOpened():
            raise SystemExit(f"cannot open camera {index}")

    def grab(self, newer_than: float) -> bytes | None:
        # Drop buffered frames so the picture is current, then read one.
        for _ in range(4):
            self._cap.grab()
        ok, img = self._cap.read()
        if not ok:
            return None
        ok, buf = cv2.imencode(".jpg", img)
        return buf.tobytes() if ok else None

    def close(self) -> None:
        self._cap.release()


class FolderSource:
    """Saved pictures, one per step, in name order. Repeatable: the same
    images with two prompts give a fair comparison (exercise 3.2)."""

    def __init__(self, folder: Path) -> None:
        exts = {".jpg", ".jpeg", ".png"}
        self._files = sorted(p for p in folder.iterdir() if p.suffix.lower() in exts)
        if not self._files:
            raise SystemExit(f"no .jpg/.png images in {folder}")
        self._i = 0

    def grab(self, newer_than: float) -> bytes | None:
        if self._i >= len(self._files):
            return None
        path = self._files[self._i]
        self._i += 1
        img = cv2.imread(str(path))
        if img is None:
            return None
        ok, buf = cv2.imencode(".jpg", img)
        return buf.tobytes() if ok else None

    def close(self) -> None:
        pass


# --------------------------------------------------------------------------
# Commands: live goes to the bridge, dry run only prints.
# --------------------------------------------------------------------------

class DryRunDriver:
    def move(self, vx: float, vyaw: float) -> dict:
        return {"ok": True, "msg": "dry run"}

    def stop(self) -> bool:
        return True

    def close(self) -> None:
        pass


class LiveDriver:
    def __init__(self, ctx) -> None:
        from go2_vlm.bridge import BridgeClient
        self._client = BridgeClient(ctx)
        reply = self._client.request("status")
        if not reply.get("ok"):
            raise SystemExit(f"bridge not reachable: {reply.get('msg')}")

    def move(self, vx: float, vyaw: float) -> dict:
        return self._client.move(vx, vyaw)

    def stop(self) -> bool:
        return self._client.stop()

    def close(self) -> None:
        self._client.close()


# --------------------------------------------------------------------------

def clamp(v: float, limit: float) -> float:
    return max(-limit, min(limit, v))


def load_prompt(arg: str) -> tuple[str, Path]:
    path = Path(arg)
    if not path.is_file():
        path = PROMPTS_DIR / arg
    if not path.is_file():
        path = PROMPTS_DIR / f"{arg}.txt"
    if not path.is_file():
        names = ", ".join(p.stem for p in sorted(PROMPTS_DIR.glob("*.txt")))
        raise SystemExit(f"prompt not found: {arg}  (in prompts/: {names})")
    text = path.read_text(encoding="utf-8").strip()
    if "TODO" in text:
        raise SystemExit(f"{path.name} still contains a TODO: write your prompt first")
    return text, path


def prepare_image(jpeg: bytes, overlay_name: str, max_width: int) -> bytes:
    """Decode, shrink to max_width, draw the overlay, encode again."""
    img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("frame is not a decodable image")
    h, w = img.shape[:2]
    if w > max_width:
        img = cv2.resize(img, (max_width, round(h * max_width / w)), interpolation=cv2.INTER_AREA)
    img = OVERLAYS[overlay_name](img)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])
    if not ok:
        raise ValueError("could not encode image")
    return buf.tobytes()


def act(driver, vx: float, vyaw: float, duration_s: float) -> str:
    """Hold (vx, vyaw) for duration_s, then stop. Returns an error text or ''."""
    if vx == 0.0 and vyaw == 0.0:
        driver.stop()
        return ""
    end = time.monotonic() + duration_s
    while time.monotonic() < end:
        reply = driver.move(vx, vyaw)
        if not reply.get("ok"):
            driver.stop()
            return f"move refused: {reply.get('msg')}"
        time.sleep(RESEND_PERIOD_S)
    driver.stop()
    return ""


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m go2_vlm", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--source", choices=["bridge", "webcam", "folder"], default="webcam")
    p.add_argument("--camera", type=int, default=0, help="webcam index (--source webcam)")
    p.add_argument("--images", type=Path, help="folder of pictures (--source folder)")
    p.add_argument("--live", action="store_true", help="send commands to the dog (bridge only)")
    p.add_argument("--prompt", default="3_1_velocity", help="file in prompts/ or a path")
    p.add_argument("--answer", choices=sorted(SCHEMAS), default="velocity")
    p.add_argument("--overlay", choices=sorted(OVERLAYS), default="none")
    p.add_argument("--steps", type=int, default=10, help="number of look-ask-act cycles")
    p.add_argument("--act-s", type=float, default=1.0, help="seconds to hold each command")
    p.add_argument("--max-vx", type=float, default=MAX_VX)
    p.add_argument("--max-vyaw", type=float, default=MAX_VYAW)
    p.add_argument("--max-width", type=int, default=1024, help="shrink images wider than this")
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--effort", choices=["low", "medium", "high"], default="low")
    p.add_argument("--label", default="", help="added to the run folder name")
    args = p.parse_args(argv)

    if args.live and args.source != "bridge":
        p.error("--live needs --source bridge: only the dog's own camera may steer the dog")
    if args.source == "folder" and args.images is None:
        p.error("--source folder needs --images DIR")
    if args.max_vx > MAX_VX or args.max_vyaw > MAX_VYAW:
        p.error(f"speed caps above the course limits ({MAX_VX} m/s, {MAX_VYAW} rad/s)")
    if args.act_s <= 0 or args.act_s > 3.0:
        p.error("--act-s must be in (0, 3] seconds")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    prompt, prompt_path = load_prompt(args.prompt)
    schema = SCHEMAS[args.answer]

    # SIGTERM (closed terminal, kill) takes the same path as Ctrl+C: the stop
    # in `finally` still goes out.
    def on_sigterm(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, on_sigterm)

    ctx = None
    if args.source == "bridge" or args.live:
        import zmq
        ctx = zmq.Context()

    source = {
        "bridge": lambda: BridgeSource(ctx),
        "webcam": lambda: WebcamSource(args.camera),
        "folder": lambda: FolderSource(args.images),
    }[args.source]()
    driver = LiveDriver(ctx) if args.live else DryRunDriver()
    vlm = Vlm(model=args.model, effort=args.effort)

    settings = {k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()}
    settings["prompt_file"] = str(prompt_path)
    settings["prompt_text"] = prompt
    label = "_".join(x for x in (args.source, "live" if args.live else "dry", args.label) if x)
    log = RunLog(label, settings)

    mode = "LIVE - the dog moves" if args.live else "dry run - nothing is sent"
    print(f"go2_vlm: {mode}. source={args.source} prompt={prompt_path.name} "
          f"answer={args.answer} overlay={args.overlay}")
    print(f"go2_vlm: logging to {log.dir}")
    if args.live:
        print("go2_vlm: remote in your hand. Ctrl+C stops the dog.")

    stopped_at = time.monotonic()
    try:
        driver.stop()
        for n in range(1, args.steps + 1):
            jpeg = source.grab(newer_than=stopped_at)
            if jpeg is None:
                print(f"[{n:03d}] no new image - stopping the run")
                log.step(n, None, {"error": "no new image"})
                break

            try:
                sent = prepare_image(jpeg, args.overlay, args.max_width)
            except NotImplementedError as e:
                raise SystemExit(str(e))
            except (ValueError, cv2.error) as e:
                print(f"[{n:03d}] image error: {e} - skipping")
                log.step(n, None, {"error": f"image: {e}"})
                continue

            result = vlm.ask(sent, prompt, schema)
            record = {"latency_s": round(result.latency_s, 2), "model": result.model,
                      "answer": result.answer, "usage": result.usage}

            if result.error.startswith(AUTH_ERROR):
                # Every further step would fail the same way.
                raise SystemExit(result.error)
            if result.answer is None:
                # No usable answer means no movement.
                record["error"] = result.error
                record["sent"] = [0.0, 0.0]
                driver.stop()
                print(f"[{n:03d}] {result.latency_s:4.1f}s  VLM error: {result.error} -> stop")
                log.step(n, sent, record)
                stopped_at = time.monotonic()
                continue

            try:
                raw_vx, raw_vyaw = to_velocity(result.answer, args.answer)
            except (NotImplementedError, KeyError, ValueError, TypeError) as e:
                raise SystemExit(f"cannot turn the answer into a velocity: {e}")
            vx, vyaw = clamp(raw_vx, args.max_vx), clamp(raw_vyaw, args.max_vyaw)
            record["raw"] = [raw_vx, raw_vyaw]
            record["sent"] = [vx, vyaw]

            capped = " (capped)" if (vx, vyaw) != (raw_vx, raw_vyaw) else ""
            reason = str(result.answer.get("reason", ""))[:100]
            print(f"[{n:03d}] {result.latency_s:4.1f}s  vx={vx:+.2f} vyaw={vyaw:+.2f}{capped}  {reason}")

            err = act(driver, vx, vyaw, args.act_s)
            if err:
                record["error"] = err
                print(f"[{n:03d}] {err}")
            log.step(n, sent, record)
            stopped_at = time.monotonic()
    except KeyboardInterrupt:
        print("\ngo2_vlm: interrupted")
    finally:
        ok = driver.stop()
        if args.live:
            print("go2_vlm: stop sent" if ok else
                  "go2_vlm: STOP NOT CONFIRMED by the bridge - use the remote (L2+B)")
        log.close()
        source.close()
        driver.close()
        if ctx is not None:
            ctx.term()
    return 0


if __name__ == "__main__":
    sys.exit(main())
