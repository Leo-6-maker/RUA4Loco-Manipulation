"""Bind a native protection frame independently from EOF and the caller.

A protection frame can share its 100 Hz tick with the preceding valid pose.
Its own packet clock and event belong to a 500 Hz step with no state row.
No change to publication, admission, native guards, clocks, or prior evidence.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import asdict, dataclass

from rua.backends.system0 import System0Session

from .records import check, digest, rows


@dataclass(frozen=True, slots=True)
class Protection:
    kind: str
    task_id: str
    session_id: str
    epoch: int
    step: int
    tick: int
    active_id: int
    packet_ns: int
    arrival_ns: int
    visible_ns: int
    frame_sha256: str


def capture(task, session, origin, row, arrived, visible):
    check(
        task and session and len(row) == 52 and all(map(math.isfinite, row)), "missing safety frame"
    )
    tick = int(row[0])
    step = round(row[1] * 500)
    check(
        row[29] == 1
        and row[1] == row[2]
        and abs(row[1] - 0.002 * step) < 1e-8
        and 0 <= tick == row[0] == (step - origin) // 5
        and row[4] in (2, 3)
        and 0 <= row[28] == int(row[28]) <= 15
        and not any(row[7:28] + row[30:])
        and 0 < row[5] == int(row[5])
        and 0 <= row[6] == int(row[6])
        and row[3] == int(row[3])
        and 0 < row[3] <= arrived <= visible
        and type(arrived) is type(visible) is int,
        "invalid protective clock or epoch",
    )
    return Protection(
        "native_protection",
        task,
        session,
        int(row[5]),
        step,
        tick,
        int(row[6]),
        int(row[3]),
        arrived,
        visible,
        digest(list(row)),
    )


class WitnessSession(System0Session):
    """Only witness the protected publication, still under the original lock."""

    def __init__(self, channel, key, folder, cell):
        super().__init__(
            channel,
            key,
            folder,
            async_rt=True,
            scheduler=cell["scheduler"],
            delay_ms=cell["delay_ms"],
        )
        self.origin = cell["origin_step"]
        self.protection = None

    def _publish(self, sample):
        super()._publish(sample)
        row, ns = sample
        if row[29]:
            check(self.protection is None, "duplicate alarm")
            self.protection = capture(
                self.task_id, self.session_id, self.origin, row, ns, self.visibility_ns[-1]
            )

    def end_record(self):
        if self.protection is not None:
            return asdict(self.protection)
        return dict(
            kind="eof" if self.peer_eof else "interruption",
            task_id=self.task_id,
            session_id=self.session_id,
            cause=self.terminal_cause,
            terminal_ns=self.terminal_ns,
        )


def prefix_terminal(s, record, origin, *, legacy=False):
    """Validate the transport timeline. No physical judgment made in this layer."""
    b = record["binding"]
    online = record["online"]
    check(
        online["task_id"] == b["task_id"] == s.task_id
        and b["session_id"] == s.session_id
        and origin == b["origin_step"]
        and online["effect_verified"] is None,
        "wrong terminal identity",
    )
    if "export_ns" in record:
        bound = record["export_ns"]
        check(
            type(bound) is int
            and all(ns <= bound for _, _, ns in s.observed)
            and all(d[2] <= bound for d in s.decisions)
            and all(
                e["pending_ns"] <= (e["terminal_ns"] or bound) <= bound for e in s.journal.entries()
            ),
            "causal history beyond export",
        )
    indices = [i for i, (r, _) in enumerate(s.rows) if r[29]]
    if not indices:
        check(
            not legacy
            and s.terminal_cause == "EOFError"
            and type(s.terminal_ns) is int
            and online["status"] == "unknown"
            and online["reason"] == "eof_pending_evidence"
            and record["terminal"]
            == dict(
                kind="eof",
                task_id=s.task_id,
                session_id=s.session_id,
                cause="EOFError",
                terminal_ns=s.terminal_ns,
            ),
            "not a normal EOF",
        )
        return None
    check(
        indices == [len(s.rows) - 1] and len(s.rows) == len(s.visibility_ns),
        "duplicate or reordered stop",
    )
    r, arrived = s.rows[-1]
    end = capture(s.task_id, s.session_id, origin, r, arrived, s.visibility_ns[-1])
    check(
        s.terminal_ns is None
        and s.terminal_cause is None
        and online["status"] == "safety"
        and online["reason"] == "plant_stop"
        and (legacy or digest(record["terminal"]) == digest(asdict(end))),
        "protection/EOF confusion",
    )
    if "export_ns" in record:
        check(end.visible_ns <= record["export_ns"], "post-export alarm")
    if len(s.rows) > 1:
        prev = s.rows[-2][0]
        check(
            prev[1] < r[1]
            and prev[3] < r[3]
            and prev[5] <= end.epoch
            and s.visibility_ns[-2] < end.visible_ns,
            "clock or epoch regression",
        )
    check(
        all(d["send_ns"] <= d["end_ns"] < end.packet_ns for d in s.sent.values()),
        "write after protection",
    )
    seen = len(s.observed)
    for (tick, arrival, selected), d in zip(s.observed, s.decisions, strict=False):
        i = bisect_right(s.visibility_ns, selected) - 1
        check(
            0 <= i < indices[0]
            and tick == s.rows[i][0][0] == d[0]
            and arrival == s.rows[i][1] == d[1]
            and selected <= d[2],
            "wrong safety prefix",
        )
    veto = bool(s.withdrawn and list(s.withdrawn.values())[-1]["reason"] == "protected")
    if veto:
        check(
            seen == len(s.decisions)
            and s.checks[next(reversed(s.withdrawn))]["gate_ns"] >= end.visible_ns,
            "foreign protective withdrawal",
        )
    else:
        check(
            seen == len(s.decisions) + 1
            and tuple(s.observed[-1][:2]) == (end.tick, arrived)
            and s.observed[-1][2] >= end.visible_ns,
            "missing alarm observation",
        )
    return end


def link_event(folder, physical, stamp, s, exit_code):
    """Bind 500 Hz event, marker and independently sealed score. No extrapolation."""
    ev = rows(folder / "events.csv")
    mk = rows(folder / "markers.csv")
    alarms = [e for e in ev if e["event"].startswith("safety_stop:")]
    marks = [m for m in mk if m["event"].startswith("SAFETY_STOP:")]
    if stamp is None:
        check(
            exit_code == 0 and not alarms and not marks and physical["safety_stop"] is not True,
            "missing typed stop or interrupted",
        )
        return
    check(
        exit_code == 2 and len(alarms) == len(marks) == 1 and alarms[0] == ev[-1],
        "alarm multiplicity",
    )
    a = alarms[0]
    reason = a["event"].partition(":")[2]
    check(
        reason
        and int(a["step"]) == int(marks[0]["step"]) == stamp.step
        and marks[0]["event"] == "SAFETY_STOP:" + reason
        and int(a["tick"]) == stamp.tick
        and int(a["id"]) == 0
        and stamp.active_id
        == next(
            (int(e["id"]) for e in reversed(ev[:-1]) if e["event"] in ("submit", "cancel", "walk")),
            0,
        )
        and s.rows[-1][0][4] == (3 if any(e["event"] == "release" for e in ev[:-1]) else 2)
        and abs(float(a["sim_time"]) - stamp.step * 0.002) < 1e-7
        and int(a["epoch"])
        == stamp.epoch
        == 1 + sum(e["event"] in ("cancel", "release") for e in ev[:-1])
        and all(
            int(e["step"]) < stamp.step and int(e["mono_ns"]) < int(a["mono_ns"]) for e in ev[:-1]
        )
        and max((v["end_ns"] for v in s.sent.values()), default=0)
        < int(a["mono_ns"])
        <= stamp.packet_ns
        and (folder / "states.bin").stat().st_size == 512 * stamp.step
        and physical["at42"] is False
        and physical["safe"] is False
        and physical["safety_stop"] is True
        and physical["stops"] == [[stamp.step, reason]],
        "unbound physical alarm",
    )
