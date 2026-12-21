"""One-way local status and bounded latest-frame transport on WSL."""

import fcntl
import json
import os
import struct
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from threading import Event, Thread
from uuid import uuid4

from rua.evaluation.record import write_json
from rua.studio.native_stream import Reader

OUTPUT = Path("outputs")
END = {"PASS", "FAIL", "BLOCKED", "TECHNICAL_ERROR", "UNVERIFIED"}
RESOURCE = Path.home() / ".cache/rua-go2.lock"


@contextmanager
def own(ws, root=OUTPUT):
    with ExitStack() as ctx:
        for lock in [RESOURCE, ws / "local-logs/launcher.lock", root / ".native.lock"]:
            lock.parent.mkdir(parents=True, exist_ok=True)
            handle = ctx.enter_context(lock.open("a"))
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def busy():
    with RESOURCE.open("a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        return False


def atomic(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    write_json(tmp, obj)
    tmp.replace(path)


def registration(spec, folder, root):
    return dict(
        schema="rua-status-2",
        experiment_id=spec["experiment_id"],
        run_id=folder.name,
        trial_index=spec["index"],
        trial_count=spec["count"],
        backend="native",
        robot="Go2-X5",
        build=spec["build_id"],
        git_revision=spec["git_commit"],
        model_digest=spec["model"],
        runner_mode=spec["runner_mode"],
        phase="init",
        lifecycle="RUNNING",
        controller_mode="START",
        sim_time=0.0,
        frame_seq=0,
        heartbeat=time.monotonic(),
        started=spec["started"],
        reason="",
        result=str(folder.relative_to(root)),
        condition=spec["condition"],
        pid=os.getpid(),
    )


class Broadcast:
    def __init__(self, root, folder, spec, model):
        self.folder = folder
        self.info = registration(spec, folder, root)
        self.path = root / "status" / (folder.name + ".json")
        self.live = root / "native_live" / (folder.name + ".json")
        self.reader = Reader(folder, model) if spec["runner_mode"] == "observe" else None
        self.done = Event()
        self.failures = self.dropped = self.written = 0
        self.offset = 0
        self.thread = Thread(target=self.loop, daemon=True)
        atomic(self.path, self.info)
        self.thread.start()

    def beat(self):
        raw = self.folder / "sim.bin"
        if raw.exists() and (n := raw.stat().st_size // 256):
            with raw.open("rb") as f:
                f.seek((n - 1) * 256)
                self.info["sim_time"] = struct.unpack("<dd", f.read(16))[1]
        # The ROS wrapper writes mode/phase changes at the source.
        state = self.folder / "phase.json"
        if state.exists():
            self.info.update(json.loads(state.read_text()))
        self.info["heartbeat"] = time.monotonic()
        atomic(self.path, self.info)

    def loop(self):
        due = 0
        while not self.done.is_set():
            try:
                if time.monotonic() >= due:
                    self.beat()
                    due = time.monotonic() + 0.5
                if self.reader:
                    frames = list(self.reader.read(0.035))
                    if frames:
                        self.dropped += len(frames) - 1
                        self.info["frame_seq"] += len(frames)
                        atomic(
                            self.live,
                            dict(
                                frames[-1],
                                frame_seq=self.info["frame_seq"],
                                published=time.monotonic(),
                            ),
                        )
                        self.written += 1
            except Exception:
                self.failures += 1
            self.done.wait(0.033 if self.reader else 0.5)

    def close(self, status, reason, last=None):
        self.done.set()
        self.thread.join(2)
        self.info.update(lifecycle=status, reason=reason, heartbeat=time.monotonic())
        try:
            if self.reader and last:
                self.info.update(
                    frame_seq=self.info["frame_seq"] + 1,
                    sim_time=last["t"],
                    controller_mode=last["mode"],
                    phase=last["skill"],
                )
                atomic(
                    self.live,
                    dict(
                        last,
                        state="done" if status == "PASS" else "failed",
                        frame_seq=self.info["frame_seq"],
                        published=time.monotonic(),
                    ),
                )
        except OSError:
            self.failures += 1
        try:
            self.beat()
        except OSError:
            self.failures += 1
        return dict(
            preview_failures=self.failures, frames_written=self.written, dropped=self.dropped
        )


def statuses(root=OUTPUT):
    out = []
    for path in (root / "status").glob("*.json"):
        try:
            s = json.loads(path.read_text())
            if s["schema"] == "rua-status-2" and s["run_id"] == path.stem:
                out.append(s)
        except (OSError, ValueError, KeyError):
            continue
    return sorted(out, key=lambda s: s["started"], reverse=True)


def connection(s, now):
    if not s:
        return "IDLE"
    if s["lifecycle"] in END:
        return "FINISHED"
    age = now - s["heartbeat"]
    if age < 0 or age >= 1.5:
        return "STALE"
    return "CONNECTED"


class Follow:
    def __init__(self, root=OUTPUT):
        self.root = root
        self.fixed = ""
        self.active = ""
        self.last = None

    def read(self, records, now):
        if self.fixed:
            choice = next((s for s in records if s["run_id"] == self.fixed), None)
        else:
            choice = next(
                (
                    s
                    for s in records
                    if s["lifecycle"] == "RUNNING" and connection(s, now) == "CONNECTED"
                ),
                None,
            )
            if not choice:
                choice = next((s for s in records if s["run_id"] == self.active), None)
        if not choice:
            return None, None
        if self.active != choice["run_id"]:
            self.last = None
            self.active = choice["run_id"]
        info = dict(choice, connection=connection(choice, now), age=now - choice["heartbeat"])
        if info["connection"] == "STALE" and not Path("/proc", str(info["pid"])).exists():
            info.update(connection="DISCONNECTED", reason="runner missing · interrupted")
        if choice["runner_mode"] == "observe":
            try:
                f = json.loads((self.root / "native_live" / (self.active + ".json")).read_text())
                if (
                    f["run"] == self.active
                    and f["model"] == choice["model_digest"]
                    and len(f["q"]) == 25
                ):
                    if not self.last or self.last["frame_seq"] <= f["frame_seq"]:
                        self.last = f
            except (ValueError, OSError, KeyError):
                pass
            if self.last:
                info["frame_age"] = now - self.last["published"]
                if info["connection"] == "CONNECTED" and info["frame_age"] > 1.5:
                    info["connection"] = "STALE"
        return info, self.last


def annotate(root, run, sim, event, text, status="open"):
    if not text.strip() or len(text) > 1000 or status not in ("open", "reviewed", "closed"):
        raise ValueError("Invalid note")
    row = dict(
        run_id=run, sim_time=float(sim), event=event, text=text, status=status, utc=time.time()
    )
    atomic(root / "annotations" / (uuid4().hex + ".json"), row)
    return row


if __name__ == "__main__":
    for note in sorted((OUTPUT / "annotations").glob("*.json")):
        print(note.read_text().strip())
