"""Local JSON-lines pipe. Live is read-only, playback never steps a simulator."""

import json
import os
import sys
import time
import traceback
from pathlib import Path
from threading import Condition, Lock, Thread

from rua.evaluation.record import encode
from rua.studio.archive import catalogue, inspect_run, native_demo, replay
from rua.studio.feed import Follow, annotate, busy, statuses
from rua.studio.session import Session

OUTPUT = Lock()


def send(topic, payload):
    with OUTPUT:
        print(encode([topic, payload]), flush=True)


def error(exc):
    traceback.print_exc(file=sys.stderr)
    send("error", str(exc))


class Clock:
    def __init__(self):
        self.condition = Condition()
        self.paused = self.cancelled = False
        self.steps = 0
        self.due = time.monotonic()

    def control(self, command):
        with self.condition:
            self.paused = command in ("pause", "step")
            self.cancelled |= command == "stop"
            self.steps = self.steps + 1 if command == "step" else 0
            self.condition.notify_all()

    def tick(self):
        with self.condition:
            self.due = max(self.due + 0.02, time.monotonic() - 0.05)
            while not self.cancelled:
                if self.paused:
                    if self.steps:
                        self.steps -= 1
                        return True
                    self.condition.wait()
                    self.due = time.monotonic()
                else:
                    delay = self.due - time.monotonic()
                    if delay <= 0:
                        return True
                    self.condition.wait(delay)
            return False


class Live:
    def __init__(self):
        self.follow = Follow()
        self.simplified = False

    def loop(self):
        records = []
        last = None
        due = 0
        try:
            while True:
                now = time.monotonic()
                refresh = now >= due
                if refresh:
                    records = statuses()
                    due = now + 0.25
                info, frame = (None, None) if self.simplified else self.follow.read(records, now)
                if refresh:
                    send("status", [info, [s["run_id"] for s in records], busy()])
                if frame:
                    stamp = (frame["run"], frame["frame_seq"])
                    if stamp != last:
                        send("live", frame)
                        last = stamp
                elif not info and not self.follow.fixed:
                    for path in sorted(
                        Path("outputs/live").glob("*.json"),
                        key=lambda p: p.stat().st_mtime,
                        reverse=True,
                    ):
                        try:
                            stamp = path.stat().st_mtime
                            if time.time() - stamp >= 1:
                                break
                            legacy = json.loads(path.read_text())
                            if legacy["source"] != ("headless" if self.simplified else "native"):
                                continue
                            if last != (legacy["run"], stamp):
                                send("live", legacy)
                                last = (legacy["run"], stamp)
                            break
                        except (KeyError, ValueError, OSError):
                            continue
                time.sleep(0.034)
        except BrokenPipeError:
            return
        except Exception as exc:
            error(exc)


class Sandbox:
    def __init__(self):
        self.session = None
        self.thread = None
        self.clock = Clock()

    def stop(self):
        self.clock.control("stop")
        if self.thread:
            self.thread.join()

    def reset(self, cmd):
        self.stop()
        self.session = Session(
            seed=cmd.get("seed", 42),
            fault=cmd.get("fault", "none"),
            target=cmd.get("target"),
            options=cmd.get("options"),
        )
        self.clock = Clock()
        self.publish(self.session.frame())

    def publish(self, frame):
        send("manual", {**frame, "paused": self.clock.paused})

    def execute(self, cmd):
        try:
            folder, _ = self.session.execute(
                cmd["name"],
                root="outputs",
                emit=self.publish,
                gate=self.clock.tick,
                move_x=cmd.get("x", 0.58),
            )
            send("saved", str(folder))
        except Exception as exc:
            error(exc)
        finally:
            send("idle", True)

    def command(self, cmd):
        op = cmd["op"]
        if op == "sandbox":
            if self.session is None:
                self.reset({})
        elif op == "reset":
            self.reset(cmd)
        elif op == "run":
            if self.session is None:
                self.reset({})
            if self.thread and self.thread.is_alive():
                raise RuntimeError("A skill is running")
            self.clock = Clock()
            self.thread = Thread(target=self.execute, args=(cmd,), daemon=True)
            self.thread.start()
        elif op in ("stop", "pause", "resume", "step"):
            self.clock.control(op)
            send("paused", self.clock.paused)


def main():
    sandbox = Sandbox()
    live = Live()
    Thread(target=live.loop, daemon=True).start()
    index = {}
    try:
        for line in sys.stdin:
            try:
                cmd = json.loads(line)
                if cmd["op"] == "follow":
                    live.simplified = cmd["run"] == "simple"
                    live.follow.fixed = "" if live.simplified else cmd["run"]
                    if not live.follow.fixed:
                        live.follow.active = ""
                        live.follow.last = None
                elif cmd["op"] == "demo":
                    try:
                        index = catalogue()
                        key, frames = native_demo(index, cmd["model"])
                        send("demo", [cmd["request"], index, key, frames])
                    except (KeyError, OSError, ValueError) as exc:
                        send("demo_error", [cmd["request"], str(exc)])
                elif cmd["op"] == "note":
                    send(
                        "note",
                        annotate(
                            Path("outputs"),
                            Path(cmd["key"]).name,
                            cmd["time"],
                            cmd["event"],
                            cmd["text"],
                            cmd["status"],
                        ),
                    )
                elif cmd["op"] == "review":
                    key = cmd["key"]
                    if index[key][1].startswith("E003"):
                        send("review", [key, inspect_run(Path(key))])
                elif cmd["op"] == "run" and busy():
                    send("idle", True)
                    raise RuntimeError("Native experiment active")
                elif cmd["op"] == "preview":
                    path = Path("outputs/native_preview.json")
                    if path.exists():
                        send("preview", json.loads(path.read_text()))
                    else:
                        from rua.studio.native import SCENE, NativeModel
                        from rua.studio.native_stream import snapshot

                        scene = Path(os.getenv("RUA_SIM_ROOT", "../wbc_mujoco_minimal")) / SCENE
                        if scene.exists():
                            model = NativeModel(scene)
                            frame = snapshot(
                                model, model.model.qpos0, 0.0, 0.0, {}, "MJCF", "PREVIEW", "MODEL"
                            )
                            send("preview", dict(frame, state="ready"))
                elif cmd["op"] == "catalogue":
                    index = catalogue()
                    send("catalogue", index)
                elif cmd["op"] == "load":
                    key = cmd["key"]
                    start = time.perf_counter()
                    frames = replay(key, index[key][1])
                    loaded = time.perf_counter()
                    line = encode(["replay", [key, frames]])
                    encoded = time.perf_counter()
                    with OUTPUT:
                        print(line, flush=True)
                    send("replay_cost", [key, 1000 * (loaded - start), 1000 * (encoded - loaded)])
                else:
                    sandbox.command(cmd)
            except Exception as exc:
                error(exc)
    finally:
        sandbox.stop()


if __name__ == "__main__":
    main()
