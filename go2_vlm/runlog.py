"""Save every step of a run: the image the VLM saw, its answer, and what was sent."""

from __future__ import annotations

import json
import time
from pathlib import Path

RUNS_DIR = Path(__file__).resolve().parent / "runs"


class RunLog:
    def __init__(self, label: str, settings: dict) -> None:
        stamp = time.strftime("%Y%m%d_%H%M%S")
        self.dir = RUNS_DIR / f"{stamp}_{label}"
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "settings.json").write_text(json.dumps(settings, indent=2, ensure_ascii=False))
        self._steps = (self.dir / "steps.jsonl").open("a", encoding="utf-8")

    def step(self, n: int, sent_jpeg: bytes | None, record: dict) -> None:
        if sent_jpeg is not None:
            (self.dir / f"{n:03d}_sent.jpg").write_bytes(sent_jpeg)
        self._steps.write(json.dumps({"step": n, **record}, ensure_ascii=False) + "\n")
        self._steps.flush()

    def close(self) -> None:
        self._steps.close()
