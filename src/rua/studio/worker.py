"""Local JSON-lines pipe. Live is read-only, playback never steps a simulator."""

import json
import sys
import time
import traceback
from pathlib import Path
from threading import Condition, Lock, Thread

from rua.evaluation.record import encode
from rua.studio.archive import catalogue, inspect_run, replay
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
        self.demo = False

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
                info, frame = self.follow.read(records, now)
                if refresh:
                    send("status", [info, [s["run_id"] for s in records], busy()])
                if info:
                    self.demo = False
                if frame:
                    stamp = (frame["run"], frame["frame_seq"])
                    if stamp != last:
                        send("live", frame)
                        last = stamp
                elif not info and not self.follow.fixed:
                    paths = list(Path("outputs/live").glob("*.json"))
                    path = max(paths, key=lambda p: p.stat().st_mtime, default=None)
                    if path and time.time() - path.stat().st_mtime < 1:
                        if path.stat().st_mtime != last:
                            last = path.stat().st_mtime
                            send("live", json.loads(path.read_text()))
                    elif self.demo and not busy():
                        self.demo = False
                        clock = Clock()

                        def tick(clock=clock):
                            if busy():
                                return False
                            send("status", [None, [s["run_id"] for s in statuses()], False])
                            return clock.tick()

                        Session(seed=42).execute(
                            "pick_place",
                            source="demo",
                            emit=lambda f: send("live", f),
                            gate=tick,
                        )
                        due = 0
                time.sleep(0.034)
        except BrokenPipeError:
            return
        except Exception as exc:
            error(exc)


class Sandbox:
    def __init__(self):
        self.session = Session()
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
        if op == "reset":
            self.reset(cmd)
        elif op == "run":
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
    sandbox.reset({})
    live = Live()
    Thread(target=live.loop, daemon=True).start()
    index = {}
    try:
        for line in sys.stdin:
            try:
                cmd = json.loads(line)
                if cmd["op"] == "follow":
                    live.follow.fixed = cmd["run"]
                    if not cmd["run"]:
                        live.follow.active = ""
                elif cmd["op"] == "demo" and not busy():
                    live.follow.fixed = live.follow.active = ""
                    live.demo = True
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
                    send("preview", json.loads(Path("outputs/native_preview.json").read_text()))
                elif cmd["op"] == "catalogue":
                    index = catalogue()
                    send("catalogue", index)
                elif cmd["op"] == "load":
                    key = cmd["key"]
                    send("replay", [key, replay(key, index[key][1])])
                else:
                    sandbox.command(cmd)
            except Exception as exc:
                error(exc)
    finally:
        sandbox.stop()


if __name__ == "__main__":
    main()
