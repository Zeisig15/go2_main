"""Turn the VLM's answer into a velocity (vx, vyaw).

The answer format (JSON schema) is enforced by the API, so the answer always
has the fields below. Whatever comes out of here is still limited by the
speed caps in __main__.py before it reaches the dog.
"""

from __future__ import annotations

# --answer <name> picks one of these schemas.
SCHEMAS = {
    # 3.1 / 3.2: the VLM gives the numbers itself.
    "velocity": {
        "type": "object",
        "properties": {
            "vx": {"type": "number"},     # forward speed, m/s
            "vyaw": {"type": "number"},   # turn rate, rad/s, + = left
            "reason": {"type": "string"},
        },
        "required": ["vx", "vyaw", "reason"],
        "additionalProperties": False,
    },
    # 3.3: the VLM picks a number drawn into the image.
    "choice": {
        "type": "object",
        "properties": {
            "choice": {"type": "integer"},
            "reason": {"type": "string"},
        },
        "required": ["choice", "reason"],
        "additionalProperties": False,
    },
}


# TODO 3.3: one entry per number you draw in overlay.draw_arrows(),
# number -> (vx in m/s, vyaw in rad/s). Add one that means "stop", and tell
# the VLM in your prompt which number that is. Example shape:
#     1: (0.1, 0.5),
CHOICES: dict[int, tuple[float, float]] = {
}


def to_velocity(answer: dict, kind: str) -> tuple[float, float]:
    if kind == "velocity":
        return float(answer["vx"]), float(answer["vyaw"])
    if kind == "choice":
        if not CHOICES:
            raise NotImplementedError("TODO 3.3: fill CHOICES in go2_vlm/decide.py")
        # An unknown number means stop.
        return CHOICES.get(int(answer["choice"]), (0.0, 0.0))
    raise ValueError(f"unknown answer kind: {kind}")
