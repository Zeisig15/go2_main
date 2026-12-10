"""Exercise 3.3: draw into the camera image before it goes to the VLM.

YOUR PART. The image arrives as an OpenCV image (numpy array, BGR, shape
(height, width, 3)). Draw on a copy and return it. The VLM sees exactly what
you return here, and run logs save it as NNN_sent.jpg so you can check it.

Useful OpenCV calls:
    cv2.arrowedLine(img, (x0, y0), (x1, y1), (0, 255, 0), thickness=3, tipLength=0.2)
    cv2.putText(img, "1", (x, y), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (255, 255, 255), 3)
    cv2.line(img, (x0, y0), (x1, y1), (0, 0, 255), 2)
    cv2.circle(img, (x, y), radius=18, color=(0, 0, 0), thickness=-1)  # filled
Colours are (B, G, R). (0, 0) is the top-left corner.
"""

from __future__ import annotations

import cv2
import numpy as np


def draw_none(img: np.ndarray) -> np.ndarray:
    """3.1 / 3.2: send the image unchanged."""
    return img


def draw_arrows(img: np.ndarray) -> np.ndarray:
    """3.3: numbered candidate directions, drawn from the bottom centre."""
    out = img.copy()
    h, w = out.shape[:2]

    # TODO 3.3: draw your numbered arrows (or columns, or a grid) here.
    #  - Where does the dog stand in the image? (bottom centre)
    #  - How many options? Each number needs a row in decide.CHOICES.
    #  - Make the numbers big and high-contrast: the VLM has to read them.
    raise NotImplementedError("TODO 3.3: draw_arrows() in go2_vlm/overlay.py")

    return out


# --overlay <name> picks one of these.
OVERLAYS = {
    "none": draw_none,
    "arrows": draw_arrows,
}
