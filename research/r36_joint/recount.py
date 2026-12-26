"""J1 offline summaries. Takes no approval, command, or plant argument."""

import argparse
import json
import math
import struct
from collections import Counter
from pathlib import Path

from research.r35b.b2.intake import load, require, same, sha
from research.r36b.allocation import ARMS, allocations
from research.r36b.g1.matrix import check
from research.r36b.g1.provider import Common
from research.r36b.runtime import fingerprint, request_for
from research.r36b.vision import VisionStream

from .lock import B_ENV, LOCK, SELECTOR, plugin
from .sdk import EXTRA, compare
from .tapes import group


def matrix():
    h = plugin(group()["10"])
    result = check(h)
    cells = allocations()
    require(
        len(cells) == len(result["cells"]) == 160
        and result["fixture"] is False
        and result["allocation_sha256"] == load(LOCK)["allocation_sha256"],
        "allocation drift",
    )
    for c, r in zip(cells, result["cells"], strict=True):
        m = Common(request_for(c), c["policy"], h2=h if c["policy"] == "H2" else None)
        require(
            r["identity"] == fingerprint(m.identity())
            and r["assignment"] == fingerprint(c)
            and r["run_id"] == c["run_id"]
            and (r["policy"], r["scheduler"]) == ARMS[c["arm"]],
            "unverified identity",
        )
        r.update(
            delay_ms=c["delay_ms"],
            stratum=c["stratum"],
            template=c["template"],
            seed=c["vision_seed"],
            origin=c["origin_step"],
        )
    return result


def verify_inputs(d, cell):
    sensor = VisionStream(cell["vision_seed"])
    raw = d["feedback"]
    require(
        [sensor.push(r, int(r[3])).audit()["row_sha256"] for r in raw] == d["vision"],
        "bad recorded feedback",
    )
    ident = d["policy_identity"]
    require(
        same(ident, Common(request_for(cell), cell["policy"], h2=plugin(cell)).identity())
        and not d["fixture"]
        and (d["policy"], d["scheduler"]) == ARMS[d["arm"]]
        and (d["policy"] != "H2" or ident.get("joint_selector_sha256") == SELECTOR),
        "invalid live policy",
    )
    require(
        d["durable_replay"] is True
        and d["terminal"] == "eof_pending_evidence"
        and d["checked"]["source_frames"] == len(raw)
        and d["checked"]["decisions"] == len(d["proposals"]),
        "bad terminal",
    )
    sent = [r for r in d["xr"] if r["sent"]]
    require(
        [r["cid"] for r in sent] == d["sink"] and all(r["correlated"] for r in d["xr"]),
        "uncorrelated sink",
    )
    if d["scenario"] in EXTRA:
        by_id = {p["cid"]: p for p in d["proposals"] if p and p["cid"]}
        for r in sent:
            k = r["cid"]
            require(
                sha(struct.pack("<12d", *by_id[k]["packet"]))
                == d["received_sha256"][str(k)]
                == r["payload_sha256"],
                "wire drift",
            )


def sessions(doc):
    cells = {(c["block_id"], c["arm"]): c for c in allocations()}
    rows = doc["sessions"]
    expected = {
        (s, delay, arm)
        for s, delay, arms in [
            ("start", 0, ARMS),
            ("start", 40, ARMS),
            ("D2", 40, ARMS),
            ("race", 40, ["00", "01", "10", "11"]),
            ("revoke", 40, ["01", "11"]),
            *((s, 40, ["00", "10"]) for s in EXTRA),
        ]
        for arm in arms
    }
    index = {(s["scenario"], s["delay_ms"], s["arm"]): s for s in rows}
    require(
        doc["physical_starts"] == 0 and len(rows) == 35 and set(index) == expected,
        "missing or duplicate sessions",
    )
    for d in rows:
        c = cells[d["block"], d["arm"]]
        require(c["template"] == "F1" and c["delay_ms"] == d["delay_ms"], "wrong SDK block")
        verify_inputs(d, c)
    for name, delay in [("start", 0), ("start", 40), ("D2", 40), ("race", 40)]:
        for a, b in (("00", "01"), ("10", "11")):
            u, v = index[name, delay, a], index[name, delay, b]
            end = 3 if name == "race" else None
            require(
                u["vision"] == v["vision"] and u["proposals"][:end] == v["proposals"][:end],
                "common prefix mismatch",
            )
            if name == "race":
                require(
                    u["sink"] == [1001, 1002]
                    and v["sink"] == [1001]
                    and v["checked"]["rollbacks"] == [1002],
                    "missing veto",
                )
    for a in ("01", "11"):
        s = index["revoke", 40, a]
        require(
            s["revoked"]
            == dict(denied=1002, denial="PERMISSION_DENIED", prior=[1001], distinct_owner=True)
            and s["sink"] == [1001, 1003, 1004],
            "old owner",
        )
    choices = {}
    differences = {}
    for name in EXTRA:
        a, b = [index[name, 40, arm] for arm in ("00", "10")]
        differences[name] = compare(a, b)
        choices[name] = [x["action"] for x in b["choices"]]
    require(
        same(differences, doc["first_nonempty_difference"])
        and choices
        == dict(
            extended=["WAIT"] * 18 + ["H1"],
            stall=["H1", "H1", "RELEASE"],
            arm=["H1", "ARM"],
            base=["H1", "BASE"],
            hold=["H1", "HOLD"],
            late_arm=["H1", "ARM"],
            neutral=["H1"],
        ),
        "incomplete contrasts",
    )
    require(
        {
            k: tuple((v[arm][0], v[arm][1][0]) for arm in ("H1", "H2"))
            for k, v in differences.items()
            if v
        }
        == dict(
            extended=((53, 3), (71, 3)), stall=((144, 1), (145, 3)), late_arm=((3150, 4), (3151, 3))
        ),
        "unexpected candidate",
    )
    clocks = {}
    for ms in (0, 40):
        gates = [g for d in rows if d["delay_ms"] == ms for g in d["gates"]]
        ages = [g["latest_wall_age_ms"] for g in gates]
        waits = [
            (g["wait_end_ns"] - g["wait_start_ns"]) / 1e6
            for g in gates
            if g["wait_start_ns"] is not None
        ]
        clocks[ms] = dict(
            observations=len(ages),
            wall_age_range_ms=[min(ages), max(ages)],
            writer_wait_range_ms=[min(waits), max(waits)],
        )
    return dict(
        physical_starts=0,
        blas=doc["blas"]["actual_core"],
        sessions=len(rows),
        requests=sum(len(d["xr"]) for d in rows),
        sent=sum(len(d["sink"]) for d in rows),
        decisions=sum(len(d["proposals"]) for d in rows),
        negative_replays=sum(len(d.get("rejected_mutations", [])) for d in rows),
        contrasts=differences,
        choices=choices,
        clocks=clocks,
        revisions=Counter(d["xr_revision"] for d in rows),
    )


def pair(primary, reference):
    require(
        same(primary["blas"], load(B_ENV)["runtime"]["blas"])
        and reference["blas"]["actual_core"] == "Nehalem"
        and reference["blas"]["sha256"] == primary["blas"]["sha256"],
        "wrong kernels",
    )
    out = dict(
        primary=sessions(primary),
        diagnostic=sessions(reference),
        differences=[],
        sequence_changes=[],
        candidates=0,
    )
    for a, b in zip(primary["sessions"], reference["sessions"], strict=True):
        key = [a["scenario"], a["arm"], a["delay_ms"]]
        require(key == [b["scenario"], b["arm"], b["delay_ms"]], "session order")
        for x, y in zip(a["proposals"], b["proposals"], strict=True):
            if x is None or y is None:
                require(x is y, "non-policy mismatch")
                continue
            out["candidates"] += 1
            if any(x[k] != y[k] for k in ("tick", "cid", "phase", "goal_version")):
                out["sequence_changes"].append([*key, x, y])
            for j, (u, v) in enumerate(zip(x["packet"], y["packet"], strict=True)):
                if struct.pack("<d", u) != struct.pack("<d", v):
                    out["differences"].append(
                        dict(
                            key=key,
                            t=x["tick"],
                            cid=x["cid"],
                            component=j,
                            primary=u,
                            diagnostic=v,
                            ulp=abs(u - v) / math.ulp(u),
                        )
                    )
    return out


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--sdk", nargs=2, type=Path)
    args = cli.parse_args()
    result = pair(*map(load, args.sdk)) if args.sdk else matrix()
    print(json.dumps(result, allow_nan=False, sort_keys=True, indent=2))
