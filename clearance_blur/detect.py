"""Find what to blur in sampled frames, locally.

Backends:
  d1      Liquid AI's open-weight decision model d1-2B (Hugging Face LiquidAI/d1-2B), run with transformers on
          this machine. Every question is a `boxes` question ("Every license plate."), answered in one pass.
  haar    OpenCV's bundled face detector. Faces only, no descriptions. A fallback so the tool still works
          before the d1 weights are installed; the JSON says so.
  replay  Boxes read from a JSON file (tests and rehearsals).

Every backend returns, per frame, {question name: [box, ...]} with box = {left, top, right, bottom, conf}
as fractions of the frame (0..1 from the top-left corner).
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

MODEL_ID = os.environ.get("CLEARANCE_BLUR_MODEL", "LiquidAI/d1-2B")
EDGES = ("left", "top", "right", "bottom")
# Pinned model revision: the model's own Python code is fixed too, so an upstream change cannot alter a run.
REVISION = os.environ.get("CLEARANCE_BLUR_MODEL_REVISION", "8d1a2371d74692795ed438fef5c425f2978c80f0")
MAX_BOXES = max(1, min(16, int(os.environ.get("CLEARANCE_BLUR_MAX_BOXES", 16))))  # d1-2B accepts 1..16
TILE_OVERLAP = 0.12
ROOT = Path(__file__).resolve().parents[1]
# The model copied inside the tool's own folder by scripts/get_model.sh. Preferred, because Perplexity's sandbox
# only sees the folders added to the chat, not ~/.cache/huggingface.
LOCAL_MODEL = Path(os.environ.get("CLEARANCE_BLUR_MODEL_DIR", ROOT / "models" / MODEL_ID.split("/")[-1]))
# transformers copies the model's own Python code into a "modules" cache before running it. Keep that copy inside
# this folder too (set before transformers is imported), so Perplexity's sandbox never asks for ~/.cache access.
os.environ["HF_MODULES_CACHE"] = os.environ.get("CLEARANCE_BLUR_MODULES_CACHE", str(ROOT / ".hf" / "modules"))


def _clean(b: dict, conf=None) -> dict | None:
    try:
        box = {e: min(1.0, max(0.0, float(b[e]))) for e in EDGES}
    except (KeyError, TypeError, ValueError):
        return None
    if box["right"] <= box["left"] or box["bottom"] <= box["top"]:
        return None
    c = conf if conf is not None else b.get("confidence", b.get("conf", b.get("found")))
    box["conf"] = round(float(c), 3) if isinstance(c, (int, float)) else None
    return box


def parse_answer(answer) -> list[dict]:
    """Boxes from one d1 answer, whatever its exact shape (boxes list, single box, or None when not found)."""
    if not answer:
        return []
    items = answer.get("boxes")
    if items is None and answer.get("box") is not None:
        items = [{"box": answer["box"], "confidence": answer.get("confidence", answer.get("found"))}]
    out = []
    for it in items or []:
        if not it:
            continue
        if isinstance(it, dict) and isinstance(it.get("box"), dict):
            found = it.get("found")
            if isinstance(found, (int, float)) and found < 0.5:
                continue
            b = _clean(it["box"], it.get("confidence", found))
        elif isinstance(it, dict):
            b = _clean(it)
        else:
            b = None
        if b:
            out.append(b)
    return out


class D1:
    name = "d1"

    def __init__(self, model_id: str = MODEL_ID, batch: int = 8):
        allow = os.environ.get("CLEARANCE_BLUR_ALLOW_DOWNLOAD") == "1"
        if not allow:  # runs never touch the network: weights and the model's code come from the local cache
            os.environ["HF_HUB_OFFLINE"] = "1"
            os.environ["TRANSFORMERS_OFFLINE"] = "1"
        local = (LOCAL_MODEL / "config.json").is_file()
        import torch
        from transformers import AutoModel

        self.torch = torch
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        dtype = torch.bfloat16 if self.device == "cuda" else torch.float32
        kw = dict(trust_remote_code=True, dtype=dtype)
        t0 = time.time()
        try:
            if local:
                self.model = AutoModel.from_pretrained(str(LOCAL_MODEL), local_files_only=True, **kw)
            else:
                self.model = AutoModel.from_pretrained(model_id, local_files_only=not allow,
                                                       revision=REVISION or None, **kw)
        except OSError as e:
            raise RuntimeError(f"{model_id} not found in {LOCAL_MODEL} or the Hugging Face cache ({e}). Run "
                               f"scripts/get_model.sh once (it is the only step that downloads anything).") from None
        self.model = self.model.to(self.device).eval()
        self.load_s = round(time.time() - t0, 1)
        self.batch = batch
        gpu = torch.cuda.get_device_name(0) if self.device == "cuda" else "CPU"
        rev = (LOCAL_MODEL / "REVISION").read_text().strip() if (LOCAL_MODEL / "REVISION").is_file() else REVISION
        self.source = str(LOCAL_MODEL) if local else f"Hugging Face cache ({model_id})"
        self.detail = (f"{model_id}@{rev[:8]} on {gpu} ({'bf16' if self.device == 'cuda' else 'fp32'}), "
                       f"local, offline")
        self.input_tokens = 0
        self.saturated = 0  # answers that hit the box limit even after tiling
        self.tiled = 0  # frames re-asked in 4 tiles because a question hit the box limit

    def _run(self, requests):
        try:
            return list(self.model.system_one_batch(requests))
        except TypeError:  # older remote code without the batch call
            return [self.model.system_one(*r) for r in requests]

    def _parse(self, r, names):
        self.input_tokens += int((r.get("usage") or {}).get("input_tokens") or 0)
        ans = r.get("answers") or {}
        full = [k for k in names if (ans.get(k) or {}).get("at_least")]
        return {k: parse_answer(ans.get(k)) for k in names}, full

    def ask(self, images, questions) -> list[dict]:
        qs = {k: {**v, "max": MAX_BOXES} for k, v in questions.items()}
        out = []
        with self.torch.inference_mode():
            for i in range(0, len(images), self.batch):
                chunk = images[i:i + self.batch]
                for im, r in zip(chunk, self._run([(None, qs, [im]) for im in chunk])):
                    got, full = self._parse(r, qs)
                    if full:  # a crowd: more matches than one answer may box. Ask again on 4 overlapping tiles.
                        self.tiled += 1
                        got = self._tiles(im, {k: qs[k] for k in full}, got)
                    out.append(got)
        return out

    def _tiles(self, im, qs, got):
        w, h = im.size
        o = TILE_OVERLAP
        spans = [(0.0, 0.5 + o / 2), (0.5 - o / 2, 1.0)]
        tiles = [(x0, y0, x1, y1) for (y0, y1) in spans for (x0, x1) in spans]
        crops = [im.crop((int(x0 * w), int(y0 * h), int(x1 * w), int(y1 * h))) for x0, y0, x1, y1 in tiles]
        for (x0, y0, x1, y1), r in zip(tiles, self._run([(None, qs, [c]) for c in crops])):
            part, full = self._parse(r, qs)
            self.saturated += len(full)
            for k, boxes in part.items():
                for b in boxes:
                    got[k].append({"left": x0 + b["left"] * (x1 - x0), "right": x0 + b["right"] * (x1 - x0),
                                   "top": y0 + b["top"] * (y1 - y0), "bottom": y0 + b["bottom"] * (y1 - y0),
                                   "conf": b.get("conf")})
        return got  # duplicates from the overlap are merged later by tracks.choose()


class Haar:
    name = "haar"

    def __init__(self):
        import cv2

        self.cv2 = cv2
        base = Path(cv2.data.haarcascades)
        self.front = cv2.CascadeClassifier(str(base / "haarcascade_frontalface_default.xml"))
        self.side = cv2.CascadeClassifier(str(base / "haarcascade_profileface.xml"))
        self.detail = "OpenCV Haar face cascade (fallback: faces only, text descriptions ignored)"
        self.input_tokens = 0
        self.load_s = 0.0

    def ask(self, images, questions) -> list[dict]:
        import numpy as np

        out = []
        for im in images:
            g = self.cv2.cvtColor(np.asarray(im.convert("RGB")), self.cv2.COLOR_RGB2GRAY)
            h, w = g.shape
            found = []
            for cas in (self.front, self.side):
                for (x, y, bw, bh) in cas.detectMultiScale(g, 1.1, 5, minSize=(max(12, w // 80),) * 2):
                    found.append({"left": x / w, "top": y / h, "right": (x + bw) / w, "bottom": (y + bh) / h,
                                  "conf": None})
            out.append({k: (found if k.startswith("blur") else []) for k in questions})
        return out


class Replay:
    name = "replay"

    def __init__(self, path: str):
        self.frames = json.loads(Path(path).read_text())
        self.detail = f"boxes replayed from {path}"
        self.input_tokens = 0
        self.load_s = 0.0
        self.i = 0

    def ask(self, images, questions) -> list[dict]:
        out = []
        for _ in images:
            f = self.frames[self.i] if self.i < len(self.frames) else {}
            self.i += 1
            out.append({k: [b for b in (_clean(x) for x in f.get(k, [])) if b] for k in questions})
        return out


def make(backend: str):
    """Build the requested backend. 'auto' = d1 if its weights are installed, else the Haar fallback."""
    notes = []
    if backend.startswith("replay:"):
        return Replay(backend.split(":", 1)[1]), notes
    if backend in ("auto", "d1"):
        from . import finder

        info = finder.alive()
        if info:  # d1 already loaded on the GPU by the local finder service (started outside Perplexity's sandbox)
            return finder.Remote(info), notes
        try:
            f = D1()
            if f.device != "cuda":
                notes.append("d1 ran on the CPU (the GPU is not visible here, e.g. inside Perplexity's sandbox), "
                             "which is slow. For GPU speed, start the finder once in a Terminal: "
                             "~/offline-clearance-blur/.venv/bin/clearance-blur finder")
            return f, notes
        except Exception as e:  # noqa: BLE001
            if backend == "d1":
                raise
            notes.append(f"d1 not available ({type(e).__name__}: {e}); used the Haar face fallback, which only "
                         f"finds faces and ignores text descriptions.")
    return Haar(), notes
