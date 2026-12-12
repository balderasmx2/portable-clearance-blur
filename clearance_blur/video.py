"""ffmpeg/ffprobe helpers: probe a clip, sample frames, stream every frame, write the blurred clip."""

from __future__ import annotations

import json
import subprocess
from fractions import Fraction
from pathlib import Path
from typing import Iterator

import numpy as np


def _ffprobe(args: list[str]) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", *args], capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip() or "ffprobe failed")
    return json.loads(out.stdout or "{}")


def probe(path: str | Path) -> dict:
    """Size, frame rate, duration, start timecode and audio presence of a clip."""
    d = _ffprobe(["-show_format", "-show_streams", str(path)])
    streams = d.get("streams") or []
    vids = [s for s in streams if s.get("codec_type") == "video"]
    if not vids:
        raise RuntimeError(f"no video stream in {path}")
    v = vids[0]
    rate = v.get("r_frame_rate") or v.get("avg_frame_rate") or "24/1"
    try:
        fps = Fraction(rate)
    except (ValueError, ZeroDivisionError):
        fps = Fraction(24)
    if fps <= 0 or fps > 240:
        fps = Fraction(v.get("avg_frame_rate") or "24/1") or Fraction(24)
    tags = {k.lower(): val for k, val in (d.get("format", {}).get("tags") or {}).items()}
    for s in streams:
        tags.update({k.lower(): val for k, val in (s.get("tags") or {}).items() if k.lower() == "timecode"})
    duration = float(d.get("format", {}).get("duration", 0) or v.get("duration") or 0)
    frames = int(v.get("nb_frames") or 0) or int(round(duration * float(fps)))
    return {
        "path": str(path),
        "width": int(v["width"]),
        "height": int(v["height"]),
        "fps": fps,
        "fps_label": f"{float(fps):.3f}".rstrip("0").rstrip("."),
        "codec": v.get("codec_name", ""),
        "timecode": tags.get("timecode", ""),
        "duration": duration,
        "frames": frames,
        "has_audio": any(s.get("codec_type") == "audio" for s in streams),
    }


def sample(path: str | Path, every_s: float, fps: float, width: int, height: int, max_width: int = 1024):
    """Pick one frame every `every_s` seconds. Returns [(time in seconds, PIL image)], each time exact
    (frame number / fps), so boxes line up with the frames they were found in."""
    from PIL import Image

    sw = min(max_width, width)
    sh = max(2, int(round(height * sw / width / 2)) * 2)
    step = max(1, int(round(every_s * fps)))
    out = []
    cmd = ["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0", "-vf", f"scale={sw}:{sh}:flags=area",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    size = sw * sh * 3
    n = 0
    try:
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            if n % step == 0:
                out.append((n / fps, Image.frombytes("RGB", (sw, sh), buf)))
            n += 1
    finally:
        proc.stdout.close()
        proc.kill()
        proc.wait()
    return out, step / fps


def read_frames(path: str | Path, width: int, height: int) -> Iterator[np.ndarray]:
    """Yield every frame as uint8 (H, W, 3) RGB, one per output frame at the clip's own rate."""
    cmd = ["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    size = width * height * 3
    try:
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            yield np.frombuffer(buf, np.uint8).reshape(height, width, 3)
    finally:
        proc.stdout.close()
        proc.kill()
        proc.wait()


CODECS = {
    "h264": ["-c:v", "libx264", "-crf", "14", "-preset", "medium", "-pix_fmt", "yuv420p"],
    "prores": ["-c:v", "prores_ks", "-profile:v", "3", "-pix_fmt", "yuv422p10le", "-vendor", "apl0"],
}


class Writer:
    """Pipe RGB frames into ffmpeg at the source frame rate; the source audio is copied across untouched."""

    def __init__(self, path: Path, width: int, height: int, fps: Fraction, codec: str, source: Path,
                 has_audio: bool, timecode: str = ""):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}",
               "-r", f"{fps.numerator}/{fps.denominator}", "-i", "-"]
        if has_audio:
            cmd += ["-i", str(source), "-map", "0:v", "-map", "1:a?"]
        cmd += [*CODECS[codec]]
        if width % 2 or height % 2:
            cmd += ["-vf", "crop=trunc(iw/2)*2:trunc(ih/2)*2"]
        if has_audio:
            cmd += ["-c:a", "aac" if codec == "h264" else "pcm_s24le", "-shortest"]
        if timecode:
            cmd += ["-timecode", timecode]
        if self.path.suffix.lower() == ".mp4":
            cmd += ["-movflags", "+faststart"]
        cmd.append(str(self.path))
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        self.count = 0

    def write(self, frame: np.ndarray) -> None:
        self.proc.stdin.write(np.ascontiguousarray(frame, dtype=np.uint8).tobytes())
        self.count += 1

    def close(self) -> None:
        self.proc.stdin.close()
        err = self.proc.stderr.read().decode(errors="replace")
        if self.proc.wait() != 0:
            raise RuntimeError(f"ffmpeg failed writing {self.path}: {err.strip()}")


def preview(src: Path, dst: Path, max_width: int = 1280) -> Path:
    """Small H.264 copy for the browser's before/after view (ProRes and MXF do not play in browsers)."""
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(src), "-map", "0:v:0", "-vf",
           f"scale='min({max_width},iw)':-2", "-c:v", "libx264", "-crf", "20", "-preset", "veryfast",
           "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart", str(dst)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg preview failed: {r.stderr.strip()}")
    return dst
