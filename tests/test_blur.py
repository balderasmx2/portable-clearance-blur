"""End-to-end tests on a synthetic clip, with the replay finder (no model needed)."""

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import make_demo  # noqa: E402

from clearance_blur import cli, detect, tracks  # noqa: E402
from clearance_blur.video import probe, read_frames  # noqa: E402


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    d = tmp_path_factory.mktemp("demo")
    make_demo.main(d)
    return d


def _run(argv):
    from io import StringIO
    import contextlib

    buf = StringIO()
    with contextlib.redirect_stdout(buf):
        code = cli.main(argv)
    return code, json.loads(buf.getvalue())


def _sharp_share(frame, box):
    """Share of strong-edge pixels inside a box: the checkerboard is ~1.0 sharp, a good blur is ~0."""
    x0, y0, x1, y1 = box
    roi = frame[y0:y1, x0:x1].astype(np.float32).mean(-1)
    edges = np.abs(np.diff(roi, axis=1))
    return float((edges > 60).mean()) * 8  # one edge every 8 px in the pattern


def test_run_blurs_everything_and_keeps_cleared(demo):
    code, r = _run(["run", str(demo / "demo.mp4"), "--backend", f"replay:{demo / 'demo_boxes.json'}",
                    "--preset", "faces", "--preset", "logos", "--cleared", "T02", "--note", "release signed"])
    assert code == 0 and r["ok"], r
    ids = {t["id"]: t for t in r["tracks"]}
    assert len(ids) == 4  # face A, face B, logo, one-off false positive
    assert ids["T02"]["decision"] == "cleared"
    assert ids["T04"]["confirmed"] is False and r["review"][0]["id"] == "T04"
    assert ids["T01"]["tc_in"] == "01:00:00:00"
    out = Path(r["outputs"]["video"])
    info = probe(out)
    assert info["frames"] == 100 and info["has_audio"] and info["timecode"] == "01:00:00:00"
    worst_blur, worst_clear = 0.0, 1.0
    for i, f in enumerate(read_frames(out, info["width"], info["height"])):
        objs = make_demo.objects(i / make_demo.FPS)
        a, b = objs["blur_faces"]
        if i < 70:  # before the faces meet
            worst_blur = max(worst_blur, _sharp_share(f, a), _sharp_share(f, objs["blur_logos"][0]))
            worst_clear = min(worst_clear, _sharp_share(f, b))
    assert worst_blur < 0.05, worst_blur  # nothing of the hidden pattern survives, in any frame
    assert worst_clear > 0.8, worst_clear  # the cleared face stays sharp
    html = Path(r["outputs"]["report_html"]).read_text()
    assert "release signed" in html and "T04" in html
    csv = Path(r["outputs"]["report_csv"]).read_text()
    assert "Left sharp (cleared)" in csv


def test_render_rejects_unknown_track(demo):
    _run(["scan", str(demo / "demo.mp4"), "--backend", f"replay:{demo / 'demo_boxes.json'}", "--preset", "faces"])
    code, r = _run(["render", str(demo / "demo.mp4"), "--cleared", "T09"])
    assert code == 1 and "T09" in r["error"]


def test_keep_question_spares_a_box():
    a = {"left": 0.1, "top": 0.1, "right": 0.3, "bottom": 0.4, "conf": 0.9}
    b = {"left": 0.6, "top": 0.1, "right": 0.8, "bottom": 0.4, "conf": 0.9}
    got = tracks.choose({"blur_faces": [a, b], "keep0": [dict(b, left=0.59, right=0.81)]}, (1920, 1080))
    assert len(got) == 1 and got[0]["left"] == 0.1


def test_parse_answer_shapes():
    box = {"top": 0.1, "bottom": 0.2, "left": 0.3, "right": 0.4}
    assert len(detect.parse_answer({"boxes": [{"box": box, "found": 1, "confidence": 0.7}], "count": 1})) == 1
    assert len(detect.parse_answer({"boxes": [box]})) == 1
    assert detect.parse_answer({"boxes": [{"box": box, "found": 0.2}]}) == []
    assert detect.parse_answer({"box": None, "found": 0.1}) == []
    assert detect.parse_answer(None) == []


def test_track_bridges_a_missed_sample():
    step = 0.2
    samples = [[{"left": 0.1 + 0.02 * k, "top": 0.2, "right": 0.2 + 0.02 * k, "bottom": 0.4, "q": "blur_faces",
                 "qs": ["blur_faces"]}] if k != 4 else [] for k in range(10)]
    got = tracks.finish(tracks.link(samples, step), step, {"blur_faces": "Faces"})
    assert len(got) == 1 and got[0]["sightings"] == 9
    box, s = tracks.box_at(got[0], 0.8)  # the missed sample
    assert s == 1.0 and abs(box["left"] - 0.18) < 0.005


def test_mx_minors_policy_needs_a_note_to_clear_a_minor(demo, tmp_path):
    # face A is a minor, face B an adult; the policy adds the minors question by itself
    frames = json.loads((demo / "demo_boxes.json").read_text())
    for f in frames:
        faces = f.pop("blur_faces")
        f["blur_minors"] = [b for b in faces if b["left"] < 0.5][:1]
        f["blur_faces"] = [b for b in faces if b["left"] >= 0.5]
    boxes = tmp_path / "boxes.json"
    boxes.write_text(json.dumps(frames))
    code, r = _run(["scan", str(demo / "demo.mp4"), "--backend", f"replay:{boxes}", "--policy", "mx-minors",
                    "--preset", "faces", "-o", str(tmp_path / "out")])
    assert code == 0, r
    assert "blur_minors" in r["asked"] and r["policies"][0]["id"] == "mx-minors"
    minors = [t for t in r["tracks"] if t["minor"]]
    assert len(minors) == 1
    tid = minors[0]["id"]
    tracks_json = r["outputs"]["tracks_json"]
    code, r = _run(["render", str(demo / "demo.mp4"), "--tracks", tracks_json, "--cleared", tid])
    assert code == 1 and r["policy"] == "mx-minors" and "minor" in r["error"]
    code, r = _run(["render", str(demo / "demo.mp4"), "--tracks", tracks_json, "--cleared", tid,
                    "--note", "Parents' consent and the minor's opinion on file"])
    assert code == 0 and r["cleared"] == [tid], r
    html = Path(r["outputs"]["report_html"]).read_text()
    assert "INE" in html and "MINOR" in html and "does NOT process the voice" in html


def test_d1_requests_and_crowd_tiling():
    """d1-2B wants 1 <= max <= 16; a full answer (at_least) is asked again on 4 tiles, boxes mapped back."""
    from contextlib import nullcontext
    from types import SimpleNamespace

    from PIL import Image

    seen = []

    class Model:
        def system_one_batch(self, reqs):
            out = []
            for _, qs, media in reqs:
                for q in qs.values():
                    assert q["type"] == "boxes" and 1 <= q["max"] <= 16
                whole = media[0].size == (1000, 500)
                seen.append(media[0].size)
                box = {"box": {"left": 0.5, "right": 0.6, "top": 0.5, "bottom": 0.6}, "found": 1, "confidence": 0.9}
                out.append({"answers": {k: {"boxes": [box], "count": 1, "at_least": whole} for k in qs},
                            "usage": {"input_tokens": 10}})
            return out

    f = detect.D1.__new__(detect.D1)
    f.model, f.batch, f.input_tokens, f.saturated, f.tiled = Model(), 8, 0, 0, 0
    f.torch = SimpleNamespace(inference_mode=nullcontext)
    got = f.ask([Image.new("RGB", (1000, 500))], {"blur_faces": {"type": "boxes", "instructions": "Every face."}})
    assert f.tiled == 1 and f.saturated == 0 and len(seen) == 5
    boxes = got[0]["blur_faces"]
    assert len(boxes) == 5  # 1 from the whole frame + 1 per tile
    o = detect.TILE_OVERLAP
    br = boxes[-1]  # bottom-right tile spans 0.5-o/2 .. 1.0
    assert abs(br["left"] - ((0.5 - o / 2) + 0.5 * (0.5 + o / 2))) < 1e-6


def test_keep_by_description_spares_the_face_and_is_reported(demo, tmp_path):
    # face B is "the blonde woman": the keep question boxes her whole body, d1's faces question still boxes her face
    frames = json.loads((demo / "demo_boxes.json").read_text())
    for f in frames:
        b = [x for x in f["blur_faces"] if 0.5 <= x["left"] < 0.85]  # not the one-off false positive
        f["keep0"] = [dict(x, top=x["top"] - 0.05, bottom=min(1.0, x["bottom"] + 0.3),
                           left=x["left"] - 0.03, right=x["right"] + 0.03) for x in b]
    boxes = tmp_path / "boxes.json"
    boxes.write_text(json.dumps(frames))
    code, r = _run(["run", str(demo / "demo.mp4"), "--backend", f"replay:{boxes}", "--policy", "no-releases",
                    "--keep", "The blonde woman", "--reviewer", "Tester", "-o", str(tmp_path / "out")])
    assert code == 0, r
    kept = [t for t in r["tracks"] if t["kept"]]
    assert len(kept) == 1 and kept[0]["decision"] == "kept" and r["kept"] == [kept[0]["id"]]
    assert "The blonde woman" in kept[0]["note"]
    # her face is not blurred in any frame before the faces meet
    out = Path(r["outputs"]["video"])
    info = probe(out)
    for i, f in enumerate(read_frames(out, info["width"], info["height"])):
        if i < 70:
            assert _sharp_share(f, make_demo.objects(i / make_demo.FPS)["blur_faces"][1]) > 0.8
    html = Path(r["outputs"]["report_html"]).read_text()
    assert "Left sharp (kept)" in html and "kept by description" in html
