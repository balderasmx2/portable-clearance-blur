"""Turn per-sample boxes into tracks: one track per person or object, with a box at any moment in the clip.

Approach (same idea as Liquid AI's cookbook video-blur example, written fresh here): pick the boxes to blur in
each sampled frame, link them across samples by overlap and motion, drop one-off flickers, smooth, and
interpolate between samples. Blurs start a little before the first sighting and end a little after the last,
because a missed blur is worse than an extra one.
"""

from __future__ import annotations

EDGES = ("left", "top", "right", "bottom")
PERSON_QS = {"blur_faces", "blur_minors", "blur_people", "blur_minors-body"}
FACE_QS = {"blur_faces", "blur_minors"}


def area(b) -> float:
    return max(0.0, b["right"] - b["left"]) * max(0.0, b["bottom"] - b["top"])


def inter(a, b) -> float:
    w = min(a["right"], b["right"]) - max(a["left"], b["left"])
    h = min(a["bottom"], b["bottom"]) - max(a["top"], b["top"])
    return w * h if w > 0 and h > 0 else 0.0


def iou(a, b) -> float:
    i = inter(a, b)
    return i / (area(a) + area(b) - i) if i else 0.0


def cxcywh(b):
    return (b["left"] + b["right"]) / 2, (b["top"] + b["bottom"]) / 2, b["right"] - b["left"], b["bottom"] - b["top"]


def from_cxcywh(cx, cy, w, h) -> dict:
    return {"left": cx - w / 2, "top": cy - h / 2, "right": cx + w / 2, "bottom": cy + h / 2}


def choose(answers: dict, size: tuple[int, int], min_px: int = 6) -> list[dict]:
    """Boxes to blur in one sample: specks, duplicates and anything a 'keep' question also found are dropped."""
    w, h = size
    keep = [b for k, v in answers.items() if k.startswith("keep") for b in _best(v)]
    cand = [dict(_head(b, w, h) if k in FACE_QS else b, q=k) for k, v in answers.items() if k.startswith("blur")
            for b in v if not (k in FACE_QS and _not_a_face(b, w, h))]
    cand.sort(key=lambda b: (b.get("conf") or 0.5, area(b)), reverse=True)
    out: list[dict] = []
    for b in cand:
        if (b["right"] - b["left"]) * w < min_px or (b["bottom"] - b["top"]) * h < min_px:
            continue
        dup = next((o for o in out if iou(b, o) > 0.5 or inter(b, o) > 0.85 * min(area(b), area(o))), None)
        if dup is not None:
            if b["q"] not in dup["qs"]:
                dup["qs"].append(b["q"])
            continue
        # spared when it is the kept subject itself, or that person's own face/body. Things inside the kept
        # person's box that are not the person (a logo on her shirt, a stamp in the corner, a phone) stay blurred.
        if any(iou(b, k) > 0.4 or (b["q"] in PERSON_QS and inter(b, k) > 0.75 * area(b)) for k in keep):
            continue
        out.append(dict(b, qs=[b["q"]]))
    return out


def _best(boxes: list[dict], rel: float = 0.75) -> list[dict]:
    """A keep description names someone ("the blonde woman"): trust only its strongest matches in a frame.
    Weaker extra matches (another person the model half-matched) would otherwise leave that person sharp."""
    confs = [b.get("conf") for b in boxes if b.get("conf") is not None]
    if not confs:
        return boxes
    top = max(confs)
    return [b for b in boxes if b.get("conf") is None or b["conf"] >= rel * top]


def _not_a_face(b: dict, w: int, h: int) -> bool:
    """Faces are roughly as tall as wide. A face answer 1.6x wider than tall (in pixels) is a misfire."""
    bw, bh = (b["right"] - b["left"]) * w, (b["bottom"] - b["top"]) * h
    return bw > 1.6 * max(bh, 1e-6)


def _head(b: dict, w: int, h: int) -> dict:
    """A 'face' box much taller than wide usually holds head and body (small people in the background, or a
    face plus neck and chest). Keep its top part, head-shaped, so the blur stops at the chin, not the belt."""
    bw, bh = (b["right"] - b["left"]) * w, (b["bottom"] - b["top"]) * h
    if bh <= 1.6 * bw:
        return b
    return dict(b, bottom=b["top"] + 1.4 * bw / h)


def kept(answers: dict, min_px: int = 6, size: tuple[int, int] = (1920, 1080)) -> list[dict]:
    """Boxes of what a 'keep' question found, so kept subjects get their own tracks in the report."""
    w, h = size
    out: list[dict] = []
    for k, v in answers.items():
        if not k.startswith("keep"):
            continue
        for b in _best(v):
            if (b["right"] - b["left"]) * w < min_px or (b["bottom"] - b["top"]) * h < min_px:
                continue
            if not any(iou(b, o) > 0.5 for o in out):
                out.append(dict(b, q=k, qs=[k]))
    return out


def link(samples: list[list[dict]], step: float, max_gap_s: float = 0.6) -> list[dict]:
    """Greedy frame-to-frame matching. Each track keeps its sightings as (sample index, box)."""
    reach = max(1, round(max_gap_s / step))
    live: list[dict] = []
    done: list[dict] = []
    for k, boxes in enumerate(samples):
        for t in [t for t in live if k - t["last"] > reach]:
            live.remove(t)
            done.append(t)
        pairs = []
        for ti, t in enumerate(live):
            cx, cy, tw, th = cxcywh(t["box"])
            dk = k - t["last"]
            pred = from_cxcywh(cx + t["vx"] * dk, cy + t["vy"] * dk, tw, th)
            for bi, b in enumerate(boxes):
                # never a jump further than about one box width per sample from where it was last seen: a face
                # does not cross the frame in under a second, two different heads do (that drew sweeping bands)
                bx, by, bw, bh = cxcywh(b)
                if ((bx - cx) ** 2 + (by - cy) ** 2) ** 0.5 > max(bw, tw) * (0.5 + 0.5 * dk):
                    continue
                s = iou(pred, b)
                if s < 0.1:
                    bx, by, bw, bh = cxcywh(b)
                    near = 0.75 * max(bw, tw)
                    d = ((bx - cx - t["vx"] * dk) ** 2 + (by - cy - t["vy"] * dk) ** 2) ** 0.5
                    if d > near or not (0.5 < bh / max(th, 1e-6) < 2):
                        continue
                    s = 0.09 * (1 - d / near)
                pairs.append((s, ti, bi))
        used_t, used_b = set(), set()
        for _, ti, bi in sorted(pairs, reverse=True):
            if ti in used_t or bi in used_b:
                continue
            used_t.add(ti)
            used_b.add(bi)
            t, b = live[ti], boxes[bi]
            (ox, oy, _, _), (nx, ny, _, _) = cxcywh(t["box"]), cxcywh(b)
            dk = k - t["last"]
            t["vx"] = 0.5 * t["vx"] + 0.5 * (nx - ox) / dk
            t["vy"] = 0.5 * t["vy"] + 0.5 * (ny - oy) / dk
            t["box"], t["last"] = b, k
            t["hits"].append((k, b))
        for bi, b in enumerate(boxes):
            if bi not in used_b:
                live.append({"box": b, "last": k, "vx": 0.0, "vy": 0.0, "hits": [(k, b)]})
    return sorted(done + live, key=lambda t: t["hits"][0][0])


def _local(ts, vals, i, reach, linear):
    """Value at ts[i] from its neighbours within `reach` seconds: a straight-line fit (exact for steady
    motion, even across a missed sample) or a plain mean."""
    idx = [j for j in range(len(ts)) if abs(ts[j] - ts[i]) <= reach + 1e-9]
    xs = [ts[j] for j in idx]
    ys = [vals[j] for j in idx]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    if not linear or len(idx) < 3:
        return my if not linear or len(idx) < 2 else vals[i]
    sxx = sum((x - mx) ** 2 for x in xs)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx if sxx else 0.0
    return my + slope * (ts[i] - mx)


def finish(raw: list[dict], step: float, labels: dict, min_hits: int = 2) -> list[dict]:
    """Smoothed, numbered tracks. Tracks seen fewer than min_hits times are kept but marked `confirmed: False`."""
    out = []
    for t in raw:
        hits = t["hits"]
        cs = [cxcywh(b) for _, b in hits]
        xs, ys, ws, hs = ([c[j] for c in cs] for j in range(4))
        ts = [k * step for k, _ in hits]
        keys = []
        for i, (k, b) in enumerate(hits):
            box = from_cxcywh(_local(ts, xs, i, 2 * step, True), _local(ts, ys, i, 2 * step, True),
                              _local(ts, ws, i, 2 * step, False), _local(ts, hs, i, 2 * step, False))
            keys.append({"t": round(k * step, 4), **{e: round(box[e], 5) for e in EDGES}})
        qs: list[str] = []
        for _, b in hits:
            qs += [q for q in b.get("qs", [b.get("q")]) if q and q not in qs]
        confs = [b["conf"] for _, b in hits if b.get("conf") is not None]
        best = max(hits, key=lambda kb: area(kb[1]))
        out.append({
            "keys": keys,
            "what": [labels.get(q, q) for q in qs],
            "questions": qs,
            "sightings": len(hits),
            "confirmed": len(hits) >= min_hits,
            "conf_max": round(max(confs), 3) if confs else None,
            "conf_mean": round(sum(confs) / len(confs), 3) if confs else None,
            "thumb_sample": best[0],
            "thumb_box": {e: best[1][e] for e in EDGES},
        })
    for i, t in enumerate(out, 1):
        t["id"] = f"T{i:02d}"
    return out


PRE, POST, FADE = 0.15, 0.3, 0.1  # seconds


def box_at(track: dict, t: float) -> tuple[dict, float] | None:
    """The track's box at time t (seconds) and blur strength 0..1, or None when it is off screen."""
    ks = track["keys"]
    t0, t1 = ks[0]["t"], ks[-1]["t"]
    if t < t0 - PRE or t > t1 + POST:
        return None
    if t <= t0:
        return {e: ks[0][e] for e in EDGES}, min(1.0, (t - (t0 - PRE)) / FADE)
    if t >= t1:
        return {e: ks[-1][e] for e in EDGES}, min(1.0, (t1 + POST - t) / FADE)
    lo, hi = 0, len(ks) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if ks[mid]["t"] <= t:
            lo = mid
        else:
            hi = mid
    a, b = ks[lo], ks[hi]
    u = (t - a["t"]) / max(1e-9, b["t"] - a["t"])
    return {e: a[e] + u * (b[e] - a[e]) for e in EDGES}, 1.0


def span(track: dict) -> tuple[float, float]:
    return max(0.0, track["keys"][0]["t"] - PRE), track["keys"][-1]["t"] + POST
