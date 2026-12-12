"""SMPTE timecode <-> frame numbers (non-drop and 29.97/59.94 drop-frame)."""

from __future__ import annotations

from fractions import Fraction


def _base(fps: Fraction) -> int:
    return int(round(float(fps)))


def _is_df(tc: str, fps: Fraction) -> bool:
    return (";" in tc or "," in tc) and _base(fps) in (30, 60)


def tc_to_frames(tc: str, fps: Fraction) -> int:
    if not tc:
        return 0
    sep = tc.replace(";", ":").replace(",", ":").replace(".", ":")
    h, m, s, f = (int(x) for x in sep.split(":"))
    base = _base(fps)
    total = ((h * 60 + m) * 60 + s) * base + f
    if _is_df(tc, fps):
        drop = 2 if base == 30 else 4
        mins = h * 60 + m
        total -= drop * (mins - mins // 10)
    return total


def frames_to_tc(n: int, fps: Fraction, df: bool = False) -> str:
    base = _base(fps)
    if df and base in (30, 60):
        drop = 2 if base == 30 else 4
        per10 = base * 600 - drop * 9
        per1 = base * 60 - drop
        d, m = divmod(n, per10)
        n += drop * 9 * d + (drop * ((m - drop) // per1) if m > drop else 0)
    f = n % base
    s = (n // base) % 60
    mi = (n // (base * 60)) % 60
    h = n // (base * 3600)
    sep = ";" if df else ":"
    return f"{h:02d}:{mi:02d}:{s:02d}{sep}{f:02d}"


class Clock:
    """Frame index -> timecode string for one clip."""

    def __init__(self, fps: Fraction, start_tc: str = ""):
        self.fps = fps
        self.df = _is_df(start_tc, fps)
        self.start = tc_to_frames(start_tc, fps) if start_tc else 0

    def tc(self, index: int) -> str:
        return frames_to_tc(self.start + index, self.fps, self.df)
