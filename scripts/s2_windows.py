"""A Windows-only Qt replay benchmark and event regression. No native control."""

import argparse
import json
import os
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from rua.studio.desktop import STYLE, QApplication, Window
from rua.studio.native import SCENE, digest
from rua.studio.viewport import Viewport


def measure(args):
    root = Path(__file__).resolve().parents[1]
    settings = json.loads((root / "configs/experiments/E003-R3.json").read_text())["s2"]
    os.environ["RUA_GO2_SCENE"] = str(root.parent / "wbc_mujoco_minimal" / SCENE)
    out = (
        root
        / "outputs/E003-R3/s2"
        / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ") + "_" + uuid4().hex[:8])  # noqa: UP017
    )
    out.mkdir(parents=True)
    saved = next((root / "outputs/E003-R2/runs").glob("*" + settings["record"]))
    record = saved / "frames.jsonl"
    log = dict(
        stage=args.stage,
        slot=args.slot,
        source=digest(record),
        settings=settings,
        code={
            p.relative_to(root).as_posix(): digest(p)
            for p in (Path(__file__).resolve(), *(root / "src/rua/studio").glob("*.py"))
        },
        paint=[],
        render=[],
    )
    if log["source"] != json.loads((saved / "hashes.json").read_text())["frames.jsonl"]:
        raise ValueError("Changed replay")
    (out / "manifest.json").write_text(json.dumps(log))
    print(out.name, flush=True)
    prefix = [
        "wsl.exe",
        "-d",
        args.distro,
        "--cd",
        args.repo,
        "--exec",
        args.repo + "/.venv/bin/python",
        "-u",
        "-m",
        "rua.studio.worker",
    ]
    app = QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    original = Viewport.paintEvent

    def paint(self, e):
        t = time.perf_counter()
        original(self, e)
        stop = time.perf_counter()
        if self.profile is not None and self.image is not None:
            log["paint"].append([self.frame["t"], (stop - t) * 1000, stop])

    Viewport.paintEvent = paint
    win = Window(prefix, None, idle_preview=False)
    recv = win.receive

    def receive(topic, data):
        if topic == "replay_cost":
            log["wsl"] = data
        recv(topic, data)

    win.receive = receive

    def wait(test):
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            app.processEvents()
            if test():
                return
            time.sleep(0.003)
        raise TimeoutError(win.alert.text() + win.errlog)

    def load(uid):
        key = next(k for k in win.catalogue if k.endswith(uid))
        win.records.setCurrentIndex(win.records.findData(key))
        wait(
            lambda: (
                win.key == key
                and win.frames
                and key in win.review.data
                and win.view.image
                and win.view.frame["run"].endswith(uid)
            )
        )
        return win.review.data[key]

    try:
        win.resize(1370, 875)
        win.show()
        wait(lambda: win.link.text() == "IDLE")
        win.pending = saved.relative_to(root).as_posix()
        win.select(1)
        wait(lambda: win.frames and win.view.image and win.key in win.review.data and "wsl" in log)
        assert (
            win.key.endswith(settings["record"])
            and win.bar.speed.currentData() == 1
            and len(win.frames) == 900
        )
        log.update(
            decode_ms=win.decode_ms,
            frames=len(win.frames),
            camera=[
                win.view.camera.distance,
                win.view.camera.azimuth,
                win.view.camera.elevation,
                *win.view.camera.lookat,
            ],
            resolution=[win.view.image.width(), win.view.image.height()],
        )
        if log["resolution"] != settings["size"]:
            raise ValueError("Resolution")
        if args.stage == "check":
            r = win.review
            lost_r3 = load("fa8d7a2a")
            assert abs(lost_r3["issue"] - 1676.847553405) < 1e-7
            win.jump()
            assert r.event.currentText() == "first issue"
            r.point.setCurrentIndex(
                next(i for i, e in enumerate(lost_r3["track"]) if e["seq"] == 17451)
            )
            assert "#17451" in r.raw.text() and "HOLD ack" not in lost_r3["events"]
            app.processEvents()
            r.grab().save(str(out / "r3_loss.png"))
            lost = load("b7256cda")
            assert abs(lost["issue"] - 1536.879883223) < 1e-7
            tags = [e["label"] for e in lost["track"]]
            assert "pre-clear 29" in tags and "consume" not in tags and "ack" not in tags
            win.jump()
            assert r.event.currentText() == "first issue"
            r.point.setCurrentIndex(tags.index("cleared 0"))
            r.step(-1)
            assert r.point.currentData()["label"] == "pre-clear 29"
            r.step(1)
            assert "#17400" in r.raw.text()
            log["raw"] = r.raw.text()
            r.ensurePolished()
            app.processEvents()
            r.grab().save(str(out / "loss.png"))
            assert load("c48e1730")["issue"]
            win.jump()
            assert abs(r.data[win.key]["issue"] - 588.134162251) < 1e-6
            assert "HOLD ack" not in load("a352e684")["events"]
            assert "consume" in [e["label"] for e in load("7c72fb80")["track"]]
            assert load("df2b2b44")["events"].get("applied")
            other = next(k for k in win.catalogue if k.endswith("a7832529"))
            r.other.setCurrentIndex(r.other.findData(other))
            wait(lambda: other in r.data)
            r.measure.setCurrentIndex(1)
            assert all(len(line) > 100 for line in r.plot.lines)
            r.jump()
            app.processEvents()
            r.grab().save(str(out / "drift.png"))
            r.measure.setCurrentIndex(3)
            assert any(y is not None for _, y in r.plot.lines[0])
            assert all(y is None for _, y in r.plot.lines[1])
            win.select(0)
            win.proc.closeWriteChannel()
            wait(lambda: win.link.text().startswith("DISCONNECTED"))
            assert not win.demo.isEnabled()
            log["tests"] = "loss,step,guard,prefix,R3,overlay,gap,disconnect"
        else:
            win.view.profile = log["render"]
            begin = time.perf_counter()
            win.play()
            while time.perf_counter() - begin < settings["seconds"]:
                app.processEvents()
                time.sleep(0.002)
            win.stop_play()
            log.update(elapsed=time.perf_counter() - begin, final_index=win.index)
            win.view.profile = None
            assert log["paint"] and log["render"] and not win.view.failure
        log["status"] = "PASS"
    except BaseException:
        log["status"] = "ERROR"
        log["error"] = traceback.format_exc()
        raise
    finally:
        win.close()
        app.processEvents()
        log["worker_stopped"] = win.proc.state() == 0
        log["unchanged"] = digest(record) == log["source"]
        (out / "session.json").write_text(json.dumps(log))
        print(
            log.get("status"),
            len(log["paint"]),
            log.get("elapsed"),
            log["worker_stopped"],
            flush=True,
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("repo")
    p.add_argument("stage", choices=["before", "after", "check"])
    p.add_argument("slot", type=int)
    p.add_argument("--distro", default="Ubuntu-24.04")
    measure(p.parse_args())
