"""Atomic one-shot publication in a fresh, trusted run directory."""

import hashlib
import json
import os
from dataclasses import asdict
from pathlib import Path
from tempfile import NamedTemporaryFile

from rua.harness.mobile import TaskResult


def encode(obj):
    return json.dumps(obj, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _put(path: Path, raw: bytes):
    # Publish an entire file at once without replacing any existing inode.
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
            os.link(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def archive(root, record, result):
    """The final settlement is the commit point. A lone intent grants nothing."""
    raw = encode(record)
    header = dict(
        task=asdict(result),
        session_id=record["binding"].get("session_id"),
        binding_sha256=sha(encode(record["binding"])),
        settlement_sha256=sha(raw),
    )
    _put(root / "terminal.intent", encode(header))
    _put(root / "settlement.json", raw)


def fail_closed(root, result):
    # Preserve protection/failure, never award a missing terminal commit.
    outcome = (
        result
        if result.status in ("safety", "failed")
        else TaskResult(result.task_id, "unknown", "archive_failure")
    )
    try:
        _put(root / "archive_failure.json", encode(asdict(outcome)))
    except OSError:
        pass  # complete disk outage: only the in-process result survives
    return outcome


def resolve(current, outcome):
    if outcome.status == "safety":
        return outcome
    if current.status in ("failed", "safety", "cancelled", "refused"):
        return current
    if (
        current.status == "unknown"
        and current.reason != "eof_pending_evidence"
        and outcome.status != "failed"
    ):
        return current
    if outcome.verified and (
        current.status != "unknown" or current.reason != "eof_pending_evidence"
    ):
        return TaskResult(current.task_id, "unknown", "terminal_conflict")
    return outcome


def read_terminal(root, task_id, session_id):
    """Read an archived decision. No authority is restored on restart."""

    def read(name):
        p = root / name
        if p.is_symlink():
            raise ValueError(name)
        return p.read_bytes()

    try:
        if root.name != task_id or root.resolve() != root:
            raise ValueError("wrong run")
        binding = json.loads(read("binding.json"))
        if (
            not session_id
            or binding["task_id"] != task_id
            or binding["run_id"] != task_id
            or binding["session_id"] != session_id
        ):
            raise ValueError("wrong binding")
        if (root / "archive_failure.json").exists():
            failed = TaskResult(**json.loads(read("archive_failure.json")))
            if failed.task_id == task_id and failed.status in ("unknown", "failed", "safety"):
                return failed
            raise ValueError("invalid failure")
        index = json.loads(read("terminal.intent"))
        raw = read("settlement.json")
        final = json.loads(raw)
        task = TaskResult(**index["task"])
        if (
            task.task_id != task_id
            or index["session_id"] != session_id
            or index["binding_sha256"] != sha(encode(binding))
            or index["settlement_sha256"] != sha(raw)
            or encode(binding) != encode(final["binding"])
            or encode(asdict(task)) != encode({k: final[k] for k in asdict(task)})
        ):
            raise ValueError("inconsistent archive")
        return task
    except (OSError, KeyError, ValueError, TypeError):
        return TaskResult(task_id, "unknown", "archive_failure")
