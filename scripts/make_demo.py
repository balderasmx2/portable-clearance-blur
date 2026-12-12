"""Make a synthetic test clip plus the boxes a finder 'would' return, for tests and dry runs without a model.

    python scripts/make_demo.py OUT_DIR

Writes OUT_DIR/demo.mp4 (4 s, 1280x720, 25 fps, timecode 01:00:00:00, with a tone) and OUT_DIR/demo_boxes.json
for `clearance-blur run OUT_DIR/demo.mp4 --backend replay:OUT_DIR/demo_boxes.json --preset faces --preset logos`.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np

W, H, FPS, SECONDS = 1280, 720, 25, 4.0
EVERY = 0.2


def objects(t: float):
    """Two moving 'faces' and one fixed 'logo', as pixel boxes (x0, y0, x1, y1)."""
    a = (int(100 + 150 * t), 200, int(100 + 150 * t) + 160, 400)
    b = (int(900 - 60 * t), 260, int(900 - 60 * t) + 120, 410)
    logo = (560, 560, 720, 640)
    return {"blur_faces": [a, b], "blur_logos": [logo]}


def frame(t: float, rng) -> np.ndarray:
    y, x = np.mgrid[0:H, 0:W]
    img = np.stack([(x / W * 120 + 40), (y / H * 120 + 50), np.full_like(x, 90.0)], -1)
    for boxes in objects(t).values():
        for (x0, y0, x1, y1) in boxes:
            yy, xx = np.mgrid[y0:y1, x0:x1]
            img[y0:y1, x0:x1] = (((xx // 8 + yy // 8) % 2) * 255)[..., None]  # checkerboard: easy to see blur
    return np.clip(img + rng.normal(0, 3, img.shape), 0, 255).astype(np.uint8)


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(0)
    clip = out / "demo.mp4"
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
           "-i", "-", "-f", "lavfi", "-i", f"sine=frequency=440:duration={SECONDS}", "-c:v", "libx264", "-crf", "16",
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", "-timecode", "01:00:00:00", str(clip)]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for i in range(int(SECONDS * FPS)):
        p.stdin.write(frame(i / FPS, rng).tobytes())
    p.stdin.close()
    assert p.wait() == 0
    samples = []
    for k in range(int(SECONDS / EVERY)):
        t = k * EVERY
        f = {q: [{"left": x0 / W, "top": y0 / H, "right": x1 / W, "bottom": y1 / H, "conf": 0.8}
                 for (x0, y0, x1, y1) in boxes] for q, boxes in objects(t).items()}
        if k == 7:  # the finder misses face A once: the track must bridge the gap
            f["blur_faces"] = f["blur_faces"][1:]
        if k == 12:  # one-off false positive in the corner
            f["blur_faces"].append({"left": 0.9, "top": 0.05, "right": 0.97, "bottom": 0.15, "conf": 0.31})
        samples.append(f)
    (out / "demo_boxes.json").write_text(json.dumps(samples))
    print(json.dumps({"clip": str(clip), "boxes": str(out / "demo_boxes.json")}))


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "demo"))
