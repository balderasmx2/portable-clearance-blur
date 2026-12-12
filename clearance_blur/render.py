"""Blur (or pixelate, or black out) every tracked box in every frame, with soft edges."""

from __future__ import annotations

import cv2
import numpy as np

from .tracks import PERSON_QS, box_at

STYLES = ("blur", "pixelate", "solid")


def _region(b: dict, w: int, h: int, pad: float):
    bw, bh = b["right"] - b["left"], b["bottom"] - b["top"]
    x0 = int((b["left"] - pad * bw) * w)
    x1 = int(np.ceil((b["right"] + pad * bw) * w))
    y0 = int((b["top"] - 0.6 * pad * bh) * h)
    y1 = int(np.ceil((b["bottom"] + 0.6 * pad * bh) * h))
    return max(0, x0), max(0, y0), min(w, x1), min(h, y1)


def paint(frame: np.ndarray, shown: list[tuple[dict, float]], style: str = "blur", pad: float = 0.12) -> np.ndarray:
    """Return a copy of the frame (H, W, 3 uint8) with every (box, strength) hidden."""
    if not shown:
        return frame
    h, w = frame.shape[:2]
    out = frame.astype(np.float32)
    for b, strength in sorted(shown, key=lambda s: s[1]):
        x0, y0, x1, y1 = _region(b, w, h, pad)
        rw, rh = x1 - x0, y1 - y0
        if rw < 2 or rh < 2 or strength <= 0:
            continue
        # work on a margin around the box so the soft edge has room
        m = max(4, int(0.15 * max(rw, rh)))
        X0, Y0, X1, Y1 = max(0, x0 - m), max(0, y0 - m), min(w, x1 + m), min(h, y1 + m)
        roi = frame[Y0:Y1, X0:X1]
        RH, RW = roi.shape[:2]
        if style == "solid":
            hidden = np.zeros_like(roi, dtype=np.float32)
        elif style == "pixelate":
            cells = max(4, min(rw, rh) // 12)
            small = cv2.resize(roi, (max(1, RW // cells), max(1, RH // cells)), interpolation=cv2.INTER_AREA)
            hidden = cv2.resize(small, (RW, RH), interpolation=cv2.INTER_NEAREST).astype(np.float32)
        else:  # strong blur that does not depend on resolution: shrink hard, blur, grow back
            f = max(8, min(rw, rh) // 6)
            small = cv2.resize(roi, (max(1, RW // f), max(1, RH // f)), interpolation=cv2.INTER_AREA)
            small = cv2.GaussianBlur(small, (0, 0), 1.2)
            hidden = cv2.resize(small, (RW, RH), interpolation=cv2.INTER_CUBIC).astype(np.float32)
            hidden = cv2.GaussianBlur(hidden, (0, 0), max(2.0, f / 2))
        mask = np.zeros((RH, RW), np.float32)
        # the box itself, unpadded: always fully covered, whatever the soft edge does
        bx0, by0 = int(b["left"] * w) - X0, int(b["top"] * h) - Y0
        bx1, by1 = int(np.ceil(b["right"] * w)) - X0, int(np.ceil(b["bottom"] * h)) - Y0
        # rounded corners may only cut into the padding, never into the box
        r = max(2, min(min(rw, rh) // 4, 3 * min(bx0 - (x0 - X0), by0 - (y0 - Y0), 1 << 30)))
        _round_rect(mask, x0 - X0, y0 - Y0, x1 - X0, y1 - Y0, r)
        if style != "solid":
            feather = max(1.5, 0.04 * max(rw, rh))
            mask = cv2.GaussianBlur(mask, (0, 0), feather)
        cv2.rectangle(mask, (max(0, bx0), max(0, by0)), (min(RW, bx1) - 1, min(RH, by1) - 1), 1.0, -1)
        mask = (mask * float(strength))[..., None]
        out[Y0:Y1, X0:X1] = out[Y0:Y1, X0:X1] * (1 - mask) + hidden * mask
    return np.clip(out, 0, 255).astype(np.uint8)


def _round_rect(mask, x0, y0, x1, y1, r):
    r = int(min(r, (x1 - x0) // 2, (y1 - y0) // 2))
    cv2.rectangle(mask, (x0 + r, y0), (x1 - r, y1), 1.0, -1)
    cv2.rectangle(mask, (x0, y0 + r), (x1, y1 - r), 1.0, -1)
    for cx, cy in ((x0 + r, y0 + r), (x1 - r, y0 + r), (x0 + r, y1 - r), (x1 - r, y1 - r)):
        cv2.circle(mask, (cx, cy), r, 1.0, -1)


OBJECT_GROW = 0.15  # logos, screens, plates, documents: model boxes often hug the main mark and miss the small print


def _grow(b: dict, g: float) -> dict:
    gw, gh = g * (b["right"] - b["left"]), g * (b["bottom"] - b["top"])
    return {"left": b["left"] - gw, "right": b["right"] + gw, "top": b["top"] - gh, "bottom": b["bottom"] + gh}


def shown_at(tracks: list[dict], t: float) -> list[tuple[dict, float]]:
    out = []
    for tr in tracks:
        s = box_at(tr, t)
        if not s:
            continue
        qs = tr.get("questions") or []
        if qs and not any(q in PERSON_QS for q in qs):
            s = (_grow(s[0], OBJECT_GROW), s[1])
        out.append(s)
    return out
