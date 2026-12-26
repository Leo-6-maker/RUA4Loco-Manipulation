"""Causal public adapter. S and T200 are shadow outputs only."""

from dataclasses import dataclass

from rua.harness.evidence import digest
from rua.harness.finger import EPS, FingerWatch, action
from rua.harness.handoff import Evidence


@dataclass(frozen=True)
class Segment:
    prior: object
    samples: tuple
    reported: bool


def verify(scope, predecessor, parent, reference, segments, deadline, *, status):
    indices = {"close": (2,), "fingers": (1, 2, 3)}[predecessor]
    if len(segments) != len(indices):
        raise ValueError("incomplete public prefix")
    summary = []
    last = None
    for i, segment in zip(indices, segments, strict=True):
        p = segment.prior
        if last is not None and p != last:
            raise ValueError("discontinuous macro")
        watch = FingerWatch(action(scope.episode, i, p.row, p.wall), p, p.wall)
        last = p
        for frame in segment.samples:
            watch.feed(frame, frame.wall)
            last = frame
        dwell = 0 if not watch.window else watch.last.sim - watch.window.sim
        summary.append(
            dict(
                index=i,
                report=segment.reported,
                block=watch.block,
                S=watch.single is not None,
                T200=watch.stable is not None,
                dwell=dwell,
                seq=last.row,
                observed=last.wall,
                pass150=bool(watch.window and dwell >= 0.150 - EPS and not watch.block),
            )
        )
    blocks = {row["block"] for row in summary}
    quality = "VALID" if blocks == {None} else "UNKNOWN"
    effect = (
        "UNKNOWN"
        if quality != "VALID"
        else ("PASS" if all(s["pass150"] for s in summary) else "FAIL")
    )
    if not all(s["report"] is True for s in summary):
        status = "UNCONFIRMED"
    return Evidence(
        scope,
        parent,
        predecessor,
        last.row,
        last.wall,
        reference,
        digest([summary, last.enc, last.gap]),
        status,
        effect,
        quality,
        last.protected or "PROTECTION" in blocks,
        last.owner and "OWNERSHIP_LOST" not in blocks,
        last.payload,
        1,
        deadline,
    ), summary
