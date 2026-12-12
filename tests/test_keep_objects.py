"""--keep spares the kept person (and their face), never a logo or screen that sits inside their box."""

from clearance_blur import render, tracks


def test_logo_inside_kept_person_stays_blurred():
    woman = {"left": 0.0, "top": 0.1, "right": 0.4, "bottom": 1.0}
    face = {"left": 0.1, "top": 0.12, "right": 0.2, "bottom": 0.3}
    logo = {"left": 0.01, "top": 0.82, "right": 0.08, "bottom": 0.95}
    got = tracks.choose({"keep0": [woman], "blur_faces": [face], "blur_logos": [logo]}, (1280, 720))
    assert [b["q"] for b in got] == ["blur_logos"]


def test_object_boxes_are_grown_faces_are_not():
    keys = [{"t": 0.0, "left": 0.4, "top": 0.4, "right": 0.6, "bottom": 0.6}]
    (logo, _), (face, _) = render.shown_at([{"keys": keys, "questions": ["blur_logos"]},
                                            {"keys": keys, "questions": ["blur_faces"]}], 0.0)
    assert logo["left"] < 0.4 and logo["bottom"] > 0.6
    assert face["left"] == 0.4 and face["bottom"] == 0.6


def test_wide_face_misfires_and_cross_frame_jumps_are_dropped():
    """conlogo.mp4: low-confidence 'faces' 4x wider than tall, linked across different heads, drew moving bands."""
    band = {"left": 0.3, "top": 0.45, "right": 0.5, "bottom": 0.51, "conf": 0.2}  # 256 x 43 px
    assert tracks.choose({"blur_faces": [band]}, (1280, 720)) == []
    # a real small face that hops to another head far away starts a new track instead of sweeping across
    a = {"left": 0.80, "top": 0.45, "right": 0.83, "bottom": 0.5}
    b = {"left": 0.50, "top": 0.45, "right": 0.53, "bottom": 0.5}
    assert len(tracks.link([[a], [b]], 0.2)) == 2
    near = {"left": 0.81, "top": 0.45, "right": 0.84, "bottom": 0.5}
    assert len(tracks.link([[a], [near]], 0.2)) == 1


def test_keep_trusts_only_its_strongest_match():
    blonde = {"left": 0.05, "top": 0.1, "right": 0.35, "bottom": 1.0, "conf": 1.0}
    man = {"left": 0.5, "top": 0.1, "right": 0.8, "bottom": 1.0, "conf": 0.6}
    man_face = {"left": 0.58, "top": 0.12, "right": 0.68, "bottom": 0.3, "conf": 0.9}
    got = tracks.choose({"keep0": [blonde, man], "blur_faces": [man_face]}, (1280, 720))
    assert [b["q"] for b in got] == ["blur_faces"]
    assert len(tracks.kept({"keep0": [blonde, man]})) == 1


def test_tall_face_box_is_trimmed_to_the_head():
    tall = {"left": 0.5, "top": 0.1, "right": 0.6, "bottom": 0.7}  # 128 x 432 px: head and chest
    (b,) = tracks.choose({"blur_faces": [tall]}, (1280, 720))
    assert b["top"] == 0.1 and abs((b["bottom"] - b["top"]) * 720 - 1.4 * 128) < 1e-6
