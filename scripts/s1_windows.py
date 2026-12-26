"""Windows-only S1 orchestrator. Execute from the Studio venv with repo src on PYTHONPATH."""

import argparse
import ctypes
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path


def rss():
    buf = (ctypes.c_size_t * 11)()
    size = ctypes.sizeof(buf)
    if not ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1), ctypes.byref(buf), size):
        raise OSError("Working set unavailable")
    return buf[2] / 2**20


def execute(args, key, slot, config, root):
    prefix = [
        "wsl.exe",
        "-d",
        args.distro,
        "--cd",
        args.repo,
        "--exec",
        args.repo + "/.venv/bin/python",
        "-u",
    ]
    log = dict(
        group=key,
        stage=args.stage,
        slot=slot,
        temperature_c=None,
        paint=[],
        movement=[],
        received=[],
    )
    power = subprocess.check_output(["powercfg.exe", "/GETACTIVESCHEME"])
    if b"381b4222-f694-41f0-9685-ff5bb260df2e" not in power:
        raise RuntimeError("Expected Balanced")
    log["power"] = "balanced"
    gui = key in "CDE"
    win = None
    app = None
    if gui:
        from rua.studio.desktop import STYLE, QApplication, Window
        from rua.studio.native import SCENE
        from rua.studio.viewport import Viewport

        os.environ["RUA_GO2_SCENE"] = str(root.parent / "wbc_mujoco_minimal" / SCENE)
        app = QApplication([])
        app.setStyle("Fusion")
        app.setStyleSheet(STYLE)
        original = Viewport.paintEvent

        def painted(self, event):
            original(self, event)
            if self.frame and self.image:
                f = self.frame
                log["paint"].append(
                    [time.perf_counter(), f["run"], f.get("frame_seq"), f["t"], self.camera.azimuth]
                )

        Viewport.paintEvent = painted
        win = Window(prefix + ["-m", "rua.studio.worker"], None, idle_preview=False)
        area = app.primaryScreen().availableGeometry()
        win.resize(min(1370, area.width() - 40), min(875, area.height() - 56))
        win.show()

        def wait(pred):
            until = time.monotonic() + 30
            while time.monotonic() < until:
                app.processEvents()
                if pred():
                    return
                time.sleep(0.005)
            raise RuntimeError(win.alert.text() + win.errlog + " Window preflight failed")

        wait(lambda: win.link.text() == "IDLE")
        if key == "E":
            win.pending = (
                next((root / "outputs/E003-R1/runs").glob("*" + config["playback"]))
                .relative_to(root)
                .as_posix()
            )
            win.select(1)
            wait(lambda: win.frames and win.view.image and win.review.data)
            assert win.key.endswith(config["playback"]) and win.bar.speed.currentData() == 1
            win.play()
        receive = win.receive

        def capture(topic, data):
            if topic == "live":
                log["received"].append([time.perf_counter(), data["run"], data.get("frame_seq")])
            receive(topic, data)

        win.receive = capture
    group = "A" if args.stage == "recheck" else key
    cmd = prefix + [
        "scripts/run_e003_r2.py",
        "../wbc_mujoco_minimal",
        args.stage,
        "--s1",
        group,
        "--mode",
        "batch" if group == "A" else "observe",
        "--slot",
        str(slot),
    ]
    start = time.perf_counter()
    cpu = time.process_time()
    peak = 0
    last = 0
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    while proc.poll() is None:
        if win:
            app.processEvents()
            now = time.perf_counter()
            if now - last >= 0.10:
                last = now
                peak = max(peak, rss())
                if key == "D" and win.view.image and win.mode == 0:
                    angle = 111 + 24 * math.sin(math.pi * (now - start) / 3)
                    win.view.camera.azimuth = angle
                    win.view.dirty = True
                    log["movement"].append([now, angle])
            if key == "E" and not win.playing:
                win.play()
            if args.stage == "debug" and len(log["paint"]) > 45:
                win.close()
                win = None
                log["closed"] = now
        time.sleep(0.006 if win else 0.08)
    end = time.perf_counter()
    if win:
        app.processEvents()
        log["ui_error"] = win.alert.text() + win.errlog + str(win.view.failure or "")
        log["terminal"] = win.active
        win.close()
    output = proc.communicate()[0].decode(errors="replace")
    print(output, flush=True)
    run = next(
        (line.split()[4] for line in output.splitlines() if line.startswith(args.stage + " ")), None
    )
    if not run:
        return 3
    log.update(
        run=run,
        start=start,
        end=end,
        ui_cpu=(time.process_time() - cpu) / (end - start) if gui else None,
        ui_rss_mib=peak if gui else None,
        rc=proc.returncode,
    )
    path = root / "outputs/E003-S1/windows"
    path.mkdir(parents=True, exist_ok=True)
    with (path / (run + ".json")).open("x") as f:
        json.dump(log, f)
    if gui and (not log["paint"] or (key == "D" and not log["movement"]) or log.get("ui_error")):
        return 4
    return proc.returncode


def main():
    p = argparse.ArgumentParser()
    p.add_argument("repo")
    p.add_argument("stage", choices=["debug", "recheck", "pilot", "confirm"])
    p.add_argument("--distro", default="Ubuntu-24.04")
    p.add_argument("--slot", type=int)
    p.add_argument("--first", type=int, default=1)
    args = p.parse_args()
    root = Path("//wsl.localhost/" + args.distro + args.repo)
    config = json.loads((root / "configs/experiments/E003-S1.json").read_text())
    order = config["order"]
    schedule = {"debug": "C", "recheck": "A", "pilot": order[0], "confirm": sum(order, [])}[
        args.stage
    ]
    if args.slot:
        return execute(args, schedule[args.slot - 1], args.slot, config, root)
    for i in range(args.first, len(schedule) + 1):
        result = subprocess.run([sys.executable, *sys.argv, "--slot", str(i)])
        if result.returncode:
            return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
