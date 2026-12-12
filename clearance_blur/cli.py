"""offline-clearance-blur CLI. Every command prints one JSON object on stdout (for the Perplexity skill to read).

    clearance-blur run CLIP [--preset faces --preset logos] [--blur "..."] [--keep "..."]   scan + blur + report
    clearance-blur scan CLIP [...]                       find and list tracks (people, logos...) without rendering
    clearance-blur render CLIP [--cleared T02,T05]       blur the scanned tracks, leaving cleared ones sharp
    clearance-blur presets                               list the ready-made descriptions
    clearance-blur doctor                                check ffmpeg, GPU and the local d1 model
    clearance-blur ui [--clip CLIP]                      open the local web UI
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path

from . import __version__, detect, presets, report, tracks as tk
from .render import STYLES, paint, shown_at
from .timecode import Clock
from .video import Writer, preview, probe, read_frames, sample


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def _out_dir(arg, clip: Path) -> Path:
    d = Path(arg).expanduser() if arg else clip.parent / f"{clip.stem}_clearance"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _clip_info(info: dict) -> dict:
    return {"path": info["path"], "width": info["width"], "height": info["height"], "fps": info["fps_label"],
            "frames": info["frames"], "duration_s": round(info["duration"], 3),
            "tc_start": info["timecode"] or "00:00:00:00", "audio": info["has_audio"]}


def _summary(t: dict, clock: Clock, fps: float, out: Path, last: int) -> dict:
    a, b = tk.span(t)
    minor = any(q.startswith("blur_minors") for q in t.get("questions", []))
    fa, fb = min(last, int(round(a * fps))), min(last, int(round(b * fps)))
    b = min(b, (last + 1) / fps)
    return {"id": t["id"], "what": t["what"], "tc_in": clock.tc(fa), "tc_out": clock.tc(fb),
            "frame_in": fa, "frame_out": fb, "seconds": round(b - a, 2), "sightings": t["sightings"],
            "confirmed": t["confirmed"], "minor": minor, "kept": bool(t.get("kept")), "conf_max": t["conf_max"], "decision": t.get("decision", "pending"),
            "note": t.get("note", ""), "rules": t.get("rules", []), "decided_by": t.get("decided_by", ""),
            "thumb": t["thumb"], "thumb_path": str(out / t["thumb"])}


def _thumbs(tracks: list[dict], frames: list, out: Path) -> None:
    (out / "thumbs").mkdir(exist_ok=True)
    for t in tracks:
        im = frames[t["thumb_sample"]][1]
        w, h = im.size
        b = t["thumb_box"]
        bw, bh = b["right"] - b["left"], b["bottom"] - b["top"]
        box = (max(0, int((b["left"] - 0.25 * bw) * w)), max(0, int((b["top"] - 0.2 * bh) * h)),
               min(w, int((b["right"] + 0.25 * bw) * w)), min(h, int((b["bottom"] + 0.2 * bh) * h)))
        crop = im.crop(box)
        crop.thumbnail((240, 240))
        rel = f"thumbs/{t['id']}.jpg"
        crop.save(out / rel, quality=88)
        t["thumb"] = rel


def cmd_scan(args) -> dict:
    clip = Path(args.clip).expanduser().resolve()
    if not clip.is_file():
        return {"ok": False, "command": "scan", "error": f"clip not found: {clip}"}
    info = probe(clip)
    fps = float(info["fps"])
    clock = Clock(info["fps"], info["timecode"])
    out = _out_dir(args.out, clip)
    policies = list(dict.fromkeys(args.policy or []))
    chosen = presets.expand(policies, args.preset)
    if not chosen and not args.blur:
        chosen = list(presets.DEFAULT)
    asked, labels = presets.questions(chosen, args.blur or [], args.keep or [])

    t0 = time.time()
    finder, notes = detect.make(args.backend)
    frames, step = sample(clip, args.every, fps, info["width"], info["height"])
    if not frames:
        return {"ok": False, "command": "scan", "error": f"no frame could be read from {clip}"}
    t1 = time.time()
    answers = finder.ask([im for _, im in frames], asked)
    find_s = time.time() - t1
    if getattr(finder, "tiled", 0):
        notes.append(f"{finder.tiled} crowded frame(s) were checked again in 4 tiles, because d1 boxes at most "
                     f"{detect.MAX_BOXES} matches per question per picture.")
    if getattr(finder, "saturated", 0):
        notes.append(f"In {finder.saturated} tile answer(s) d1 still hit its box limit: a dense crowd may hold more "
                     f"faces than were found. Review those frames, or use --policy with --preset people.")
    size = (info["width"], info["height"])
    per_sample = [tk.choose(a, size) for a in answers]
    per_keep = [tk.kept(a, size=size) for a in answers]
    raw = tk.link(per_sample, step) + tk.link(per_keep, step)  # linked apart: a kept body never absorbs a face
    raw.sort(key=lambda t: t["hits"][0][0])
    found = tk.finish(raw, step, labels, args.min_hits)
    _thumbs(found, frames, out)
    for t in found:
        t["decision"] = "pending"
        t["kept"] = all(q.startswith("keep") for q in t["questions"])
        t["rules"] = (["Kept sharp by description"] if t["kept"] else
                      presets.rules_for(t["questions"], policies) or ["Asked by the user"])

    data = {
        "tool": "Portable Clearance Blur", "version": __version__, "created": time.strftime("%Y-%m-%d %H:%M"),
        "clip": _clip_info(info), "asked": {k: labels[k] for k in asked},
        "policies": [{"id": p, "label": presets.POLICIES[p]["label"], "text": presets.POLICIES[p]["text"]}
                     for p in policies],
        "questions": asked,
        "detector": {"backend": finder.name, "detail": finder.detail, "load_s": finder.load_s,
                     "seconds": round(find_s, 1), "samples": len(frames), "every_s": round(step, 4),
                     "per_frame_ms": round(1000 * find_s / max(1, len(frames)), 1),
                     "input_tokens": finder.input_tokens, "network": "none (runs on this machine)"},
        "notes": notes, "tracks": found,
    }
    (out / "tracks.json").write_text(json.dumps(data, indent=1))
    rows = [_summary(t, clock, fps, out, max(0, info["frames"] - 1)) for t in found]
    outputs = report.write(out, {**data, "tracks": rows})
    review = [{"id": r["id"], "why": "seen in one sampled frame only"} for r in rows if not r["confirmed"]]
    kinds = {}
    for r in rows:
        for w in r["what"]:
            kinds[w] = kinds.get(w, 0) + 1
    found_txt = ", ".join(f"{n} x {w}" for w, n in kinds.items()) or "nothing"
    return {
        "ok": True, "command": "scan",
        "verdict": f"Found {len(rows)} track(s) to hide in {clip.name}: {found_txt}. "
                   f"Checked {len(frames)} frames locally in {time.time() - t0:.1f} s.",
        "clip": data["clip"], "detector": data["detector"], "asked": data["asked"], "policies": data["policies"],
        "tracks": rows,
        "review": review, "notes": notes,
        "outputs": {"tracks_json": str(out / "tracks.json"), **outputs, "folder": str(out)},
        "next": f"clearance-blur render {clip} --tracks {out / 'tracks.json'} [--cleared T01,T02]",
    }


def _ids(s: str | None) -> list[str]:
    return [x.strip().upper() for x in (s or "").replace(" ", ",").split(",") if x.strip()]


def cmd_render(args) -> dict:
    clip = Path(args.clip).expanduser().resolve()
    if not clip.is_file():
        return {"ok": False, "command": "render", "error": f"clip not found: {clip}"}
    out = _out_dir(args.out, clip) if not args.tracks else Path(args.tracks).expanduser().resolve().parent
    tpath = Path(args.tracks).expanduser().resolve() if args.tracks else out / "tracks.json"
    if not tpath.is_file():
        return {"ok": False, "command": "render", "error": f"no scan found at {tpath}; run scan first"}
    data = json.loads(tpath.read_text())
    info = probe(clip)
    fps = float(info["fps"])
    clock = Clock(info["fps"], info["timecode"])
    found = data["tracks"]
    known = {t["id"] for t in found}
    cleared = _ids(args.cleared)
    unknown = [c for c in cleared if c not in known]
    if unknown:
        return {"ok": False, "command": "render", "error": f"unknown track id(s): {', '.join(unknown)}",
                "tracks": sorted(known)}
    notes = {}
    for item in getattr(args, "track_note", None) or []:
        k, sep, v = item.partition("=")
        if not sep:
            return {"ok": False, "command": "render", "error": f"--track-note needs ID=text, got {item!r}"}
        notes[k.strip().upper()] = v.strip()
    note_for = {c: (notes.get(c) or args.note or "").strip() for c in cleared}
    # a minor is checked first: its rule asks the most
    pol = sorted((p["id"] for p in data.get("policies", [])), key=lambda p: p != "mx-minors")
    for t in found:
        if t["id"] not in cleared or note_for[t["id"]]:
            continue
        for p in pol:
            if set(t.get("questions", [])) & set(presets.POLICIES[p]["note_to_clear"]):
                who = "a minor" if t.get("questions") and any(q.startswith("blur_minors") for q in t["questions"]) \
                    else "covered"
                return {"ok": False, "command": "render", "track": t["id"], "policy": p,
                        "error": f"{t['id']} is {who} under the rule \"{presets.POLICIES[p]['label']}\". To leave it "
                                 f"sharp, add a note with the {presets.POLICIES[p]['clear_needs']} "
                                 f"(--track-note {t['id']}=... or --note)."}
    reviewer = (args.reviewer or os.environ.get("USER") or "unknown").strip()
    stamp = time.strftime("%Y-%m-%d %H:%M:%S %Z")
    for t in found:
        if t.get("kept"):
            desc = "; ".join(f'"{w}"' for w in t["what"])
            t["decision"], t["note"] = "kept", f"Kept sharp: matches {desc}, as asked by the reviewer"
        elif t["id"] in cleared:
            t["decision"], t["note"] = "cleared", note_for[t["id"]] or "cleared by reviewer (no reason given)"
        else:
            t["decision"], t["note"] = "blur", ""
        t["decided_by"] = reviewer
    data.setdefault("log", []).append({
        "time": stamp, "reviewer": reviewer, "action": "render",
        "blurred": [t["id"] for t in found if t["decision"] == "blur"],
        "cleared": [t["id"] for t in found if t["decision"] == "cleared"],
        "kept": [t["id"] for t in found if t["decision"] == "kept"],
        "note": "; ".join(f"{c}: {note_for[c]}" for c in cleared if note_for[c]),
        "style": args.style})
    todo = [t for t in found if t["decision"] == "blur"]

    ext = ".mov" if args.codec == "prores" else ".mp4"
    video = out / f"{clip.stem}_clearance_{args.style}{ext}"
    if video.resolve() == clip:
        return {"ok": False, "command": "render", "error": "refusing to overwrite the source clip"}
    t0 = time.time()
    w = Writer(video, info["width"], info["height"], info["fps"], args.codec, clip, info["has_audio"],
               info["timecode"])
    n = hit = 0
    for frame in read_frames(clip, info["width"], info["height"]):
        shown = shown_at(todo, n / fps)
        w.write(paint(frame, shown, args.style) if shown else frame)
        hit += bool(shown)
        n += 1
    w.close()
    render_s = round(time.time() - t0, 1)
    hashes = {"source": {"file": clip.name, "sha256": sha256(clip)}, "output": {"file": video.name, "sha256": sha256(video)}}
    before = preview(clip, out / "preview_before.mp4")
    after = preview(video, out / "preview_after.mp4")

    data["render"] = {"video": str(video), "style": args.style, "codec": args.codec, "frames": n,
                      "frames_with_blur": hit, "seconds": render_s, "created": time.strftime("%Y-%m-%d %H:%M"),
                      "reviewer": reviewer, "hashes": hashes}
    tpath.write_text(json.dumps(data, indent=1))
    rows = [_summary(t, clock, fps, out, max(0, info["frames"] - 1)) for t in found]
    outputs = report.write(out, {**data, "created": data["render"]["created"], "tracks": rows}, pdf=not args.no_pdf)
    cl = [r for r in rows if r["decision"] == "cleared"]
    verdict = (f"Blurred {len(todo)} of {len(rows)} track(s); {hit} of {n} frames have a blur. "
               + (f"Left sharp as cleared: {', '.join(r['id'] for r in cl)}. " if cl else "")
               + (f"Kept sharp by description: {', '.join(r['id'] for r in rows if r['decision'] == 'kept')}. "
                  if any(r["decision"] == "kept" for r in rows) else "")
               + f"Wrote {video.name} in {render_s} s on this machine.")
    return {
        "ok": True, "command": "render", "verdict": verdict, "clip": _clip_info(info),
        "policies": data.get("policies", []),
        "tracks": rows, "blurred": [r["id"] for r in rows if r["decision"] == "blur"],
        "cleared": [r["id"] for r in cl],
        "kept": [r["id"] for r in rows if r["decision"] == "kept"],
        "review": [{"id": r["id"], "why": "seen in one sampled frame only"} for r in rows if not r["confirmed"]],
        "render": data["render"],
        "outputs": {"video": str(video), **outputs, "preview_before": str(before), "preview_after": str(after),
                    "tracks_json": str(tpath), "folder": str(out)},
        "reminder": "AI-assisted: watch the blurred clip in full before delivery.",
    }


def cmd_run(args) -> dict:
    t0 = time.time()
    s = cmd_scan(args)
    if not s["ok"]:
        return s
    args.tracks = s["outputs"]["tracks_json"]
    r = cmd_render(args)
    if not r["ok"]:
        return r
    r["command"] = "run"
    r["detector"] = s["detector"]
    r["asked"] = s["asked"]
    r["notes"] = s["notes"]
    r["seconds_total"] = round(time.time() - t0, 1)
    r["verdict"] = s["verdict"] + " " + r["verdict"]
    return r


def cmd_doctor(args) -> dict:
    res = {"ok": True, "command": "doctor", "version": __version__, "ffmpeg": bool(shutil.which("ffmpeg")),
           "python": sys.version.split()[0], "model": detect.MODEL_ID}
    try:
        import torch

        res["torch"] = torch.__version__
        res["cuda"] = torch.cuda.is_available()
        if res["cuda"]:
            res["gpu"] = torch.cuda.get_device_name(0)
    except Exception as e:  # noqa: BLE001
        res["torch"] = f"missing ({e})"
    try:
        import transformers

        res["transformers"] = transformers.__version__
    except Exception as e:  # noqa: BLE001
        res["transformers"] = f"missing ({e})"
    try:
        from PIL import Image, ImageDraw

        im = Image.new("RGB", (1024, 576), (90, 110, 130))
        d = ImageDraw.Draw(im)
        d.rectangle((600, 380, 820, 440), fill=(250, 250, 250))
        d.text((630, 400), "ABC 123", fill=(0, 0, 0))
        f = detect.D1()
        f.ask([im], {"plates": {"type": "boxes", "instructions": "Every white rectangle with text."}})
        t = time.time()
        got = f.ask([im] * 4, {"plates": {"type": "boxes", "instructions": "Every white rectangle with text."}})
        res["d1"] = {"ok": True, "detail": f.detail, "source": f.source, "load_s": f.load_s,
                     "ms_per_frame": round((time.time() - t) * 1000 / 4, 1), "test_boxes": got[0]["plates"]}
    except Exception as e:  # noqa: BLE001
        res["d1"] = {"ok": False, "error": f"{type(e).__name__}: {e}",
                     "fix": ("transformers 5.25+ breaks d1-2B: .venv/bin/pip install 'transformers>=5.19,<5.25' && "
                            ".venv/bin/pip uninstall -y kernels" if "kernel" in str(e) else
                            "bash scripts/get_model.sh (downloads LiquidAI/d1-2B once)")}
    from . import finder

    svc = finder.alive()
    res["finder_service"] = ({"running": True, "port": finder.PORT, **svc} if svc else
                             {"running": False, "start": "~/offline-clearance-blur/.venv/bin/clearance-blur finder"})
    res["ok"] = res["ffmpeg"] and res["d1"]["ok"]
    res["verdict"] = ("Ready: d1 runs locally." if res["ok"] else
                      "Not ready: " + ("ffmpeg missing. " if not res["ffmpeg"] else "") +
                      ("" if res["d1"]["ok"] else "d1 model not loaded (the Haar face fallback still works)."))
    return res


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="clearance-blur", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def finder_opts(p):
        p.add_argument("--policy", action="append", choices=list(presets.POLICIES),
                       help="why things are hidden: no-releases (blur every face), mx-minors (Mexico, INE rules on "
                            "minors). Adds the presets it needs and goes into the report (repeatable)")
        p.add_argument("--preset", action="append", choices=list(presets.PRESETS),
                       help="ready-made description (repeatable). Default: faces")
        p.add_argument("--blur", action="append", help='what to hide, in words, e.g. "The man in the red cap" (repeatable)')
        p.add_argument("--keep", action="append", help='what stays sharp even if found, e.g. "The woman in the yellow dress"')
        p.add_argument("--every", type=float, default=0.2, help="seconds between checked frames (default 0.2 = 5 per s)")
        p.add_argument("--min-hits", type=int, default=2, help="sightings for a confirmed track (default 2)")
        p.add_argument("--backend", default="auto", help="auto | d1 | haar | replay:FILE.json")

    def render_opts(p):
        p.add_argument("--cleared", help="track ids to leave sharp (release on file), e.g. T02,T05")
        p.add_argument("--note", help="why the cleared tracks are cleared (goes into the report)")
        p.add_argument("--track-note", action="append", help='reason for one cleared track, e.g. T02="Release #0142" (repeatable)')
        p.add_argument("--no-pdf", action="store_true", help="skip printing the report to PDF")
        p.add_argument("--reviewer", help="who made the decisions (goes into the report; default: login name)")
        p.add_argument("--style", choices=STYLES, default="blur")
        p.add_argument("--codec", choices=["h264", "prores"], default="h264")

    for name in ("run", "scan", "render"):
        p = sub.add_parser(name)
        p.add_argument("clip")
        p.add_argument("-o", "--out", help="output folder (default: CLIP's folder/<name>_clearance)")
        if name in ("run", "scan"):
            finder_opts(p)
        if name in ("run", "render"):
            render_opts(p)
        if name == "render":
            p.add_argument("--tracks", help="tracks.json from scan (default: the output folder's)")
    sub.add_parser("presets")
    sub.add_parser("doctor")
    fp = sub.add_parser("finder", help="keep d1 on the GPU and serve it on 127.0.0.1 (start from a Terminal)")
    fp.add_argument("--port", type=int, default=None)
    u = sub.add_parser("ui")
    u.add_argument("--clip")
    u.add_argument("--port", type=int, default=8766)
    u.add_argument("--no-open", action="store_true")

    args = ap.parse_args(argv)
    if args.cmd == "run":
        args.tracks = None
    try:
        if args.cmd == "presets":
            res = {"ok": True, "command": "presets", "presets": {k: v["ask"] for k, v in presets.PRESETS.items()},
                   "policies": {k: v["text"] for k, v in presets.POLICIES.items()}}
        elif args.cmd == "finder":
            from . import finder

            return finder.main([] if args.port is None else ["--port", str(args.port)])
        elif args.cmd == "ui":
            from . import ui

            res = ui.launch(args)
        else:
            res = {"run": cmd_run, "scan": cmd_scan, "render": cmd_render, "doctor": cmd_doctor}[args.cmd](args)
    except Exception as e:  # noqa: BLE001
        res = {"ok": False, "command": args.cmd, "error": f"{type(e).__name__}: {e}"}
    print(json.dumps(res, indent=1, default=str))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
