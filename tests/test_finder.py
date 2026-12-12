"""The local GPU finder service: a run that finds it sends frames there instead of loading d1 itself."""

import socket
import threading
import time

from PIL import Image

from clearance_blur import detect, finder


class Stub:
    detail = "stub d1 on GPU"
    input_tokens = 0

    def ask(self, images, questions):
        self.input_tokens += 10 * len(images)
        return [{q: [{"top": 0.1, "bottom": 0.5, "left": 0.2, "right": 0.4}] for q in questions} for _ in images]


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_finder_service_round_trip(monkeypatch, tmp_path):
    port, sock, box = _free_port(), tmp_path / "f.sock", {}
    threading.Thread(target=finder.serve, daemon=True,
                     kwargs={"port": port, "sock": sock, "finder": Stub(),
                             "ready": lambda srv: box.setdefault("srv", srv)}).start()
    for _ in range(100):
        if finder.alive(port, sock=sock):
            break
        time.sleep(0.05)
    monkeypatch.setattr(finder, "PORT", port)
    monkeypatch.setattr(finder, "SOCK", sock)
    f, notes = detect.make("auto")
    assert isinstance(f, finder.Remote) and "via local finder service (127.0.0.1" in f.detail and not notes
    out = f.ask([Image.new("RGB", (64, 48)) for _ in range(20)], ["face"])  # > 16 frames: sent in two chunks
    assert len(out) == 20 and out[0]["face"][0]["right"] == 0.4 and f.input_tokens == 200

    # 127.0.0.1 blocked (wrong port): the socket file inside the tool folder still reaches it
    monkeypatch.setattr(finder, "PORT", _free_port())
    f, _ = detect.make("auto")
    assert "(socket)" in f.detail and len(f.ask([Image.new("RGB", (64, 48))], ["face"])) == 1
    box["srv"].shutdown()


def test_no_service_means_none(tmp_path):
    assert finder.alive(_free_port(), sock=tmp_path / "none.sock") is None
