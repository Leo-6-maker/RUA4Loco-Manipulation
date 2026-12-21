"""Local JSON-lines pipe. Live is read-only, playback never steps a simulator."""

import json
import sys
import time
import traceback
from pathlib import Path
from threading import Condition, Lock, Thread

from rua.evaluation.record import encode
from rua.studio.archive import catalogue, replay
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
        self.last = 0
        self.external = None
        self.stamp = 0

    def display(self, frame):
        now = time.monotonic()
        if now - self.last < 0.033 and frame["state"] == "running":
            return
        self.last = now
        paths = Path("outputs/live")
        if self.external is None or now - self.stamp > 0.2:
            self.stamp = now
            self.external = max(
                (p for p in paths.glob("*.json") if time.time() - p.stat().st_mtime < 3),
                default=False,
            )
        if self.external:
            try:
                age = time.time() - self.external.stat().st_mtime
                if age < 3:
                    live = json.loads(self.external.read_text())
                    if age < 1 or live["state"] != "running":
                        send("live", live)
                        return
            except (ValueError, OSError, KeyError):
                self.external = None
        send("live", frame)

    def loop(self):
        seed = 42
        try:
            while True:
                demo = Session(seed=seed)
                clock = Clock()
                demo.execute("pick_place", source="demo", emit=self.display, gate=clock.tick)
                for _ in range(16):
                    time.sleep(0.04)
                    self.display(demo.frame("done"))
                seed = 42 + (seed - 41) % 5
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
    Thread(target=Live().loop, daemon=True).start()
    index = {}
    try:
        for line in sys.stdin:
            try:
                cmd = json.loads(line)
                if cmd["op"] == "preview":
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
