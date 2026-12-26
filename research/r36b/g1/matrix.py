"""No socket. Matched synthetic feedback, comparing candidates before the first writer veto."""

import json
from collections import Counter
from dataclasses import asdict

from research.r35b.b2.intake import require
from rua.backends.admission import before_write
from rua.harness.receipts import Withdrawn

from ..allocation import ARMS, allocations
from ..loopback import placement_tape
from ..policy import borderline_frames
from ..runtime import effective, fingerprint, request_for
from ..vision import VisionStream
from .probes import commit, probe_plugin
from .provider import Common


def simulate(cell, h2, *, race):
    kind, sched = ARMS[cell["arm"]]
    req = request_for(cell)
    policy = Common(req, kind, h2=h2 if kind == "H2" else None)
    vi = VisionStream(cell["vision_seed"])
    identity = policy.identity()
    require(
        identity["kind"] == kind
        and identity["base"] == ("B1" if kind == "B1" else "H1")
        and identity["task_id"] == cell["run_id"]
        and identity["max_recoveries"] == 3
        and sched == cell["scheduler"],
        "computed identity",
    )
    frames = borderline_frames() if race else placement_tape()
    proposals = []
    veto = None
    inputs = []
    for raw in frames:
        row = list(raw)
        t = int(row[0])
        row[1] = row[2] = (cell["origin_step"] + 5 * t) * 0.002
        frame = vi.push(row, int(row[3]))
        xy, v = effective(cell, t)
        inputs.append([frame.audit()["row_sha256"], xy, v])
        policy.ingest(frame, v)
        p = policy.propose(
            frame.row,
            goal_xy=xy,
            goal_version=v,
            vision_tick=frame.source_tick,
            vision_age_ms=frame.vision_age_ms,
        )
        proposals.append(asdict(p))
        if race and p.packet[0] == 1:
            # Competing write-time frame is never part of this proposal.
            row[0] += 1
            row[1] = row[2] = row[1] + 0.01
            row[7] = 1
            try:
                before_write(row, p.packet, scheduler=sched, prior=None, async_rt=True)
            except Withdrawn as exc:
                veto = str(exc)
                policy.withdraw(p, veto)
            else:
                commit(policy, p)
            break
        commit(policy, p)
    require(identity == policy.identity(), "runtime drift")
    return dict(
        proposals=proposals,
        inputs=inputs,
        selector=policy.choices,
        veto=veto,
        binding=identity,
        noise=vi.tape_sha256,
    )


def check(h2):
    cells = allocations()
    rows = []
    for idx in range(0, len(cells), 5):
        block = cells[idx : idx + 5]
        pool = {c["arm"]: {} for c in block}
        for cell in block:
            ident = cell["arm"]
            report = {}
            for scenario in ("placement", "race"):
                result = simulate(cell, h2, race=scenario == "race")
                pool[ident][scenario] = result
                report[scenario] = dict(
                    ticks=len(result["inputs"]),
                    visible=fingerprint(result["inputs"]),
                    proposals=fingerprint(result["proposals"]),
                    options=fingerprint(result["selector"]),
                    actions=[x["action"] for x in result["selector"]],
                    writer_veto=result["veto"],
                )
            rows.append(
                dict(
                    order=cell["order"],
                    run_id=cell["run_id"],
                    block=cell["block_id"],
                    arm=ident,
                    policy=cell["policy"],
                    scheduler=cell["scheduler"],
                    assignment=fingerprint(cell),
                    script=cell["script_sha256"],
                    identity=fingerprint(result["binding"]),
                    noise=result["noise"],
                    **report,
                )
            )
        for a, b in [("00", "01"), ("10", "11")]:
            for scenario in ("placement", "race"):
                lft, rgt = pool[a][scenario], pool[b][scenario]
                for key in ("inputs", "proposals", "selector", "noise"):
                    require(
                        lft[key] == rgt[key], f"pre-intervention difference {idx}/{scenario}/{key}"
                    )
                if scenario == "race":
                    require(
                        lft["veto"] is None and rgt["veto"] == "arm_busy", "missing writer conflict"
                    )
        require(len({r["noise"] for r in rows[-5:]}) == 1, "exogenous noise drift")
    return dict(
        physical_starts=0,
        allocation_sha256=fingerprint(cells),
        fixture=h2.fixture,
        strata=Counter(c["stratum"] for c in cells),
        arms=Counter(c["arm"] for c in cells),
        matching_pairs=len(cells) // 5 * 2,
        selector=h2.source_sha256,
        cells=rows,
    )


if __name__ == "__main__":
    print(json.dumps(check(probe_plugin()), sort_keys=True, allow_nan=False, indent=2))
