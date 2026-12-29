"""Nine evidence groups, E to Q binding and mandatory in-lock preflight."""

import hashlib
import json
import os
import subprocess
import sys
import time

from research.r36_joint import host

from . import (
    authority,
    baseline,
    deadline,
    host_test,
    island,
    lock,
    probes,
    seal,
    validation,
)
from .design import (
    BRANCH,
    CAMPAIGN,
    GRANT,
    PERMIT,
    PLAN,
    ROOT,
    STAGES,
    STATE,
    H,
    M,
    inventory,
    matrix,
    phase,
    request_for,
)
from .provider import Placement
from .records import REPORT, check, create, data, digest, sha

GROUPS = (
    "sources",
    "matrix",
    "identity",
    "progress",
    "xr",
    "terminal",
    "blind",
    "host",
    "independent",
)
METHODS = ("original", "limit", "stall", "budget")


def predecessor(stage):
    if stage == "D":
        return None, []
    check(stage == "V" and not os.path.lexists(STATE / "STOP"), "stage closed")
    root = island.target("D")
    old = data(island.spent("D"))
    authority.verify_ticket(old)
    results = seal.verify_batch("D")
    check(len(results) == 32 and all(r["proceed"] for r in results), "incomplete D")
    gate = REPORT / "G2.json"
    g = data(gate)
    result = g["result_commit"]
    check(
        len(result) == 40
        and lock.ref("merge-base", result, "HEAD") == result
        and lock.ref("merge-base", old["Q"], result) == old["Q"]
        and g["D_execution"] == old["E"]
        and g["D_review"] == old["Q"]
        and g["D_batch"] == sha(root / "batch-seal.json")
        and g["D_spent"] == sha(island.spent("D"))
        and g["D_rows"] == sha(root / "rows.json")
        and g["decision"] == "admit_V"
        and g["revisions"] in (0, 1)
        and g["pairs"] == ["C3-C0", "C3-C1", "C3-C2"],
        "insufficient G2",
    )
    for file, h in g["reviewed"].items():
        check(
            file.startswith("reports/r37/D/")
            and sha(ROOT / file) == h
            and hashlib.sha256(lock.git("show", result + ":" + file)).hexdigest() == h,
            "unbound D results",
        )
    check(len(g["reviewed"]) >= 4, "missing D results")
    check(
        all(
            matrix("V")[j]["rule"]
            == {"C0": "original", "C1": "limit", "C2": "stall", "C3": g["rule"]}[cell["arm"]]
            for j, cell in enumerate(matrix("V"))
        ),
        "wrong held-out rules",
    )
    return dict(**g, G2_SHA=sha(gate)), [e["cost_s"] for e in results]


def validate_xr(evidence):
    sessions = evidence["sessions"]
    check(len(sessions) == len({x["session_sha256"] for x in sessions}) == 11, "reused sessions")
    cases = {(x["delay_ms"], x["arm"]) for x in sessions if x["mode"] == "plateau"}
    check(cases == {(t, k) for k in ("C0", "C1", "C2", "C3") for t in (0, 40)}, "SDK coverage")
    controls = {x["mode"]: x for x in sessions[8:]}
    check(
        controls["race"]["withdrawals"] == [1002]
        and controls["race"]["received"] == [1001]
        and controls["revoke"]["denied"] == "PERMISSION_DENIED"
        and controls["revoke"]["received"] == [1001, 1003, 1004]
        and controls["alarm"]["terminal"] == "native_protection",
        "lost race, stop or authority",
    )
    cells = {c["run_id"]: c for c in matrix("D")}
    rev = data(lock.frozen.B_ENV)["sdk"]["archive"]["revision_claim"]
    for s in sessions:
        cell = cells[s["run_id"]]
        check(
            s["strategy"] == Placement(request_for(cell), cell["rule"]).identity()
            and s["arm"] == cell["arm"]
            and s["delay_ms"] == cell["delay_ms"]
            and s["revision"] == rev
            and len(s["rejected"]) == 10
            and (s["mode"] == "alarm" or s["terminal"] == "eof")
            and (s["mode"] != "plateau" or s["choices"][1][:1] == [98] and s["choices"][1][2] == 1),
            "SDK identity",
        )
        sent = [r for r in s["receipts"] if r["sent"]]
        check(
            s["received"]
            == [r["cid"] for r in sent]
            == [g["cid"] for g in s["arbitration"] if g["state"] == "sent"]
            and all(
                r["attempted"]
                and r["correlated"]
                and r["completion"] == "commands_sent"
                and r["payload_sha256"] == s["wire"][str(r["cid"])]
                for r in sent
            ),
            "wire divergence",
        )
        for row in s["arbitration"]:
            if row["state"] == "sent":
                check(
                    row["authorized"]
                    and row["r1"] == "allow"
                    and row["sensor_age_ms"] <= 25
                    and row["latest_wall_age_ms"] <= 100,
                    "unsafe synthetic write",
                )
                if cell["delay_ms"] and row["op"] == 1:
                    check(row["wait_end_ns"] - row["wait_start_ns"] >= 40_000_000, "delay missing")
    return evidence


def prefix_group(directory, independent):
    items = data(directory / "visible/witnesses.json")
    frozen = data(REPORT / "screen/witnesses.json")
    expected = [i for i in frozen if i["arm"] == "01" and i["rule"] in METHODS]
    check(items == expected and len(items) == 20, "frozen comparison changed")
    base = [x for x in items if x["rule"] == "original"]
    check(
        all(x["difference"] is None for x in base)
        and [x["order"] for x in base] == [1, 10, 13, 19, 22]
        and base[-1]["through"] == 3776,
        "missing C0 coverage",
    )
    check(
        independent["totals"]["h1"] == sum(x["examined"] for x in base)
        and independent["totals"]["sent"] == sum(x["sent"] for x in base)
        and independent["totals"]["withdrawn"] == sum(x["withdrawals"] for x in base),
        "independent transaction coverage",
    )
    depart = {(x["order"], x["rule"]): x["difference"]["tick"] for x in items if x["difference"]}
    check(
        depart
        == {(13, "stall"): 2261, (22, "limit"): 3581, (22, "stall"): 3487, (22, "budget"): 3487}
        and all(
            x["difference"] is None
            or x["difference"]["alternative_outcome"] is None
            and x["difference"]["new_op"] == 0
            for x in items
        ),
        "counterfactual leakage",
    )
    records = []
    for x in items:
        r = {k: v for k, v in x.items() if k != "witnesses"}
        records.append(
            dict(
                r,
                witness=digest(x["witnesses"]),
                branch=x["witnesses"][-1] if x["difference"] else None,
            )
        )
    return dict(
        prefixes=records,
        readout=independent["comparison"],
        evidence=digest(items),
        pairs={"C3-C0": [22, 3487], "C3-C1": [22, 3487], "C3-C2": [13, 2261]},
    )


def groups(stage, e, release):
    directory = validation.folder(stage, e)
    check(directory.resolve() == directory and directory.is_dir(), "wrong proof directory")
    manifest = data(directory / "manifest.json")
    ci = manifest["ci"]
    check(
        ci["head_sha"] == e
        and ci["head_branch"] == BRANCH
        and ci["event"] == "push"
        and ci["conclusion"] == "success"
        and manifest["execution"] == digest(release)
        and manifest["stage"] == stage
        and manifest["E"] == e,
        "unbound validation",
    )
    regression = validation.receipts(directory, stage)
    proof = data(directory / "auditor.log")
    neg = data(directory / "challenges.log")
    check(
        proof == data(REPORT / "review/prefix_review_db31ae6.json")
        and neg == data(REPORT / "review/prefix_challenges.json")
        and proof["comparison"]["prefixes"] == 20
        and proof["comparison"]["opportunities"] == 159
        and proof["totals"]["selected"] == 19686
        and proof["comparison"]["maximum_absolute_error_mm"] < 1e-9,
        "independent disagreement",
    )
    all_cells = inventory()
    for s in STAGES:
        summary = proof["matrix"][s]
        check(
            digest([c for c in all_cells if c["stage"] == s])
            == summary["assignments_with_goals_sha256"]
            and release["matrices"][s] == summary["assignments_sha256"],
            "allocation disagreement",
        )
    original = data(directory / "original.json")
    check(
        original == data(REPORT / "g0/identities.json")
        and original["original"] == baseline.verify_raw(host.OUTPUT, authority.OLD),
        "prior linkage changed",
    )
    facts = data(directory / "historical.json")
    t = facts["terminal"]
    check(
        t["original_error"] == "unbound termination"
        and len(t["rejected"]) >= 22
        and t["step"] == 24728
        and t["epoch"] == 2
        and t["active_id"] == 1110
        and t["commands"] == 110
        and t["legacy_settlement"] is None,
        "terminal coverage",
    )
    check(
        [x["at42"] for x in facts["blind"]] == [True] * 21 + [False]
        and max(x["max_disagreement_mm"] for x in facts["blind"]) < 2e-8,
        "blind disagreement",
    )
    boundary = data(directory / "host.json")
    check(
        boundary["denials"][:-1] == host_test.negatives()
        and boundary["denials"][-1] == "unlocked"
        and boundary["process"]
        == ["abnormal_exit", "timeout", "cooperative_stop", "subtree_reaped"]
        and boundary["boundary"]["net"] == "lo"
        and boundary["boundary"]["private_init"] == 1
        and boundary["boundary"]["host"] == digest(release["environment"])
        and boundary["resources"]["enough"],
        "host qualification",
    )
    out = dict(
        sources=dict(
            M=M,
            H=H,
            E=e,
            ci=ci,
            protocol=PLAN,
            permit=GRANT,
            execution=sha(lock.filename(stage)),
            environment=release["environment"],
            files=digest(release["files"]),
            prior=original["original"],
        ),
        matrix=dict(
            static=proof["matrix"],
            ids=[(c["stage"], c["order"], c["block_id"], c["arm"], c["run_id"]) for c in all_cells],
        ),
        identity=dict(
            frozen=digest(original),
            H1=[x for x in original["frozen"] if x["arm"] == "01"],
            tests=probes.exercise(),
            deployed=release["identity"],
        ),
        progress=prefix_group(directory, proof),
        xr=validate_xr(data(directory / "sdk.log")),
        terminal=t,
        blind=dict(
            scores=facts["blind"],
            assigned=160,
            success=21,
            failed=1,
            unknown=138,
            lower=21 / 160,
            upper=159 / 160,
        ),
        host=boundary,
        independent=dict(
            regression=regression,
            crosscheck=digest(proof),
            totals=proof["totals"],
            independent_tests=neg,
            methods=sha(REPORT / "review/PREFIX_REVIEW.md"),
        ),
    )
    check(tuple(out) == GROUPS == tuple(data(PERMIT)["evidence_groups"]), "incomplete evidence")
    return out


def pretty(obj):
    return (
        json.dumps(obj, sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    ).encode()


def review(stage, e, release):
    results = {k + ".json": pretty(v) for k, v in groups(stage, e, release).items()}
    digests = {name: hashlib.sha256(raw).hexdigest() for name, raw in results.items()}
    summary = dict(
        schema="r37.binding.1",
        M=M,
        H=H,
        E=e,
        stage=stage,
        credential=CAMPAIGN + "-" + stage,
        session=deadline.SESSION_SHA,
        T0=deadline.utc(deadline.T0),
        hard_utc={
            "no_new": deadline.utc(deadline.LAST),
            "exit": deadline.utc(deadline.EXIT),
            "freeze": deadline.utc(deadline.FREEZE),
            "end": deadline.utc(deadline.END),
        },
        grant=GRANT,
        matrix=phase(stage)[0]["sha256"],
        allocation=digest(matrix(stage)),
        protocol=PLAN,
        endpoints=release["protocol"],
        behavior=release["behavior"],
        host=digest(release["environment"]),
        assets=release["environment"]["assets"],
        execution=sha(lock.filename(stage)),
        groups=digests,
        G2=release["prior"],
    )
    results["binding.json"] = pretty(summary)
    return results


def prefix(stage):
    check(stage in STAGES, "bad stage")
    return "reports/r37/acceptance/" + stage + "/"


def publish(stage):
    e = lock.ref("rev-parse", "HEAD")
    check(
        lock.ref("branch", "--show-current") == BRANCH
        and not lock.ref("status", "--porcelain")
        and lock.ref("rev-parse", "refs/remotes/origin/" + BRANCH) == e,
        "not clean E",
    )
    release = lock.verify(stage, predecessor(stage)[0])
    result = review(stage, e, release)
    destination = ROOT / prefix(stage)
    destination.mkdir(parents=True, exist_ok=False)
    for name, raw in result.items():
        create(destination / name, raw)


def lineage(stage, e, q, expected):
    check(lock.ref("show", "-s", "--format=%P", q) == e and len(expected) == 10, "not direct child")
    diff = lock.ref("diff", "--name-status", "--no-renames", e, q).splitlines()
    root = prefix(stage)
    check(
        set(diff) == {"A\t" + root + k for k in expected} and len(diff) == 10, "wrong Q change set"
    )
    for name, refbytes in expected.items():
        check(lock.git("show", q + ":" + root + name) == refbytes, "review drift " + name)


def preflight(stage, fd, monitor, prior):
    """Always inside the real exclusive lock and separate watchdog, before consumption."""
    island.old.lock_fd(fd)
    authority.status(stage)
    monitor.ready()
    e = lock.ref("rev-parse", "HEAD")
    q = lock.ref("rev-parse", "refs/remotes/origin/" + BRANCH)
    lock.detached(e)
    check(predecessor(stage)[0] == prior, "predecessor changed")
    reference = lock.verify(stage, prior)
    expected = review(stage, e, reference)
    lineage(stage, e, q, expected)
    independent = subprocess.check_output(
        validation.REVIEW["auditor"].split(), env=validation.local_env(), cwd=ROOT, timeout=90
    )
    check(
        independent == (validation.folder(stage, e) / "auditor.log").read_bytes(),
        "live independent audit changed",
    )
    # Host measurements and fresh in-lock namespace check use no plant.
    capacity = host.capacity()
    verified = host_test.isolation(fd, reference, stage)
    check(verified == json.loads(expected["host.json"])["boundary"], "different island")
    ci = authority.origin(e, q, ci=True)
    check(ci["E"]["id"] == json.loads(expected["sources.json"])["ci"]["id"], "wrong E build")
    lock.detached(e)
    island.old.lock_fd(fd)
    authority.status(stage)
    monitor.ready()
    return reference, dict(
        stage=stage,
        M=M,
        H=H,
        E=e,
        Q=q,
        ci=ci,
        grant=GRANT,
        capacity=capacity,
        clock_utc=deadline.utc(time.time()),
        cost=monitor.clock.plan,
        binding=hashlib.sha256(expected["binding.json"]).hexdigest(),
        review=sha(lock.filename(stage)),
        matrix=digest(matrix(stage)),
        proof=verified,
        environment=reference["environment"],
    )


if __name__ == "__main__":
    check(len(sys.argv) == 2 and sys.argv[1] in STAGES, "stage required")
    publish(sys.argv[1])
