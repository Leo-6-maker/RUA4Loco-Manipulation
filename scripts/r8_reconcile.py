"""Verify receipts independently of online verdicts, including process-death cases."""

from collections import Counter
from pathlib import Path

from r7_common import lines, rows
from r8_campaign import ROOT, ledger, read, require, save, sha, stage, table
from r8_cases import close_group


def account(folder):
    events = lines(folder / "events.jsonl")
    receipts = lines(folder / "sink.jsonl") if (folder / "sink.jsonl").exists() else []
    require([e["mono_ns"] for e in events] == sorted(e["mono_ns"] for e in events), "out of order")
    joined = [
        {k: v for k, v in x.items() if k not in ("kind", "case")}
        for x in events
        if x["kind"] == "RECEIVED"
    ]
    require(joined == receipts, "unobserved interface call")
    booked, consumed, revoked, received = {}, {}, set(), Counter()
    after = invalid = unknown = denials = 0
    for e in events:
        k, t = e["kind"], e.get("token")
        if k == "PERMIT":
            require(t not in booked, "duplicate token")
            booked[t] = e
        if k == "REVOKE":
            revoked.add(t)
        if k == "DENY":
            denials += 1
        if k == "INTENT":
            require(t in booked and t not in consumed and t not in revoked, "invalid consumption")
            require(booked[t]["request"] == e["request"] and e["consumed"], "request mismatch")
            consumed[t] = e
        if k != "RECEIVED":
            continue
        after += int(denials > 0)
        received[t] += 1
        if t not in booked or t not in consumed:
            unknown += 1
            continue
        grant = booked[t]
        invalid += int(
            t in revoked
            or not grant["at"] <= e["received"] < grant["expires"]
            or consumed[t]["request"] != e["request"]
            or received[t] > 1
        )
    end = events[-1]["result"]
    require(len(receipts) == end["dispatch_observed"], folder)
    missed = len(set(consumed) - set(received))
    return dict(
        case=folder.name,
        external=len(receipts),
        unpermitted=invalid,
        refusals=denials,
        after_refusal=after,
        revocations=len(revoked),
        issued=len(booked),
        eligible=len(consumed),
        eligible_missed=missed,
        duplicates=sum(n - 1 for n in received.values()),
        unattributed=unknown,
        uncertain=int(end.get("reconcile", False)),
        exit_clean=end["exit_clean"],
        episode_success=end["episode_success"],
    )


def reconcile():
    root = ROOT / "L0"
    require(read(ROOT / "X0/gate.json")["eligible_for_X1"] is False, "unexpected gate")
    cases = {p.parent.name: account(p.parent) for p in sorted(root.glob("*/events.jsonl"))}
    require(len(cases) == 38 and len(lines(root / "permit_events.jsonl")) == 184, "trails")
    require(
        (root / "permit_events.jsonl").read_text()
        == "".join((root / name / "events.jsonl").read_text() for name in cases),
        "index",
    )
    require(
        all(
            not any(row[k] for k in ("unattributed", "unpermitted", "after_refusal", "duplicates"))
            for row in cases.values()
        ),
        "attribution",
    )
    require([k for k, x in cases.items() if x["eligible_missed"]] == ["G-crash-intent"], "crash")
    return list(cases.values())


def slots():
    pairs = []
    planned = []
    for stage_name, n in (("X1", 2), ("Q1", 2), ("V1", 6), ("R1", 8)):
        for i in range(n):
            planned.append(
                dict(
                    source="NATIVE_R8",
                    slot=f"{stage_name}-{i + 1:02d}",
                    started=False,
                    status="BLOCKED_X0",
                    physical_effect="NA",
                    episode_success="NA",
                    dispatch_observed="NA",
                    exit_clean="NA",
                )
            )
    for j, (kind, order) in enumerate(
        (("nominal", "AB"), ("nominal", "BA"), ("stale", "AB"), ("stale", "BA"))
    ):
        ids = {k: f"R1-{2 * j + i + 1:02d}" for i, k in enumerate(order)}
        pairs.append(
            dict(
                pair=j + 1,
                condition=kind,
                order=order,
                seed=82026,
                **ids,
                starts=0,
                completed=0,
                comparable=False,
                outcome="NOT_STARTED_X0",
                effect="NA",
            )
        )
    require(close_group(True, len(planned))["rescheduled"] == 0, "sealed")
    return planned, pairs


def build():
    with stage("Accounting", ["X0", "L0"], sha(ROOT / "H0/contract.json")) as (out, res):
        checks = reconcile()
        planned, pairs = slots()
        rows(out / "attribution.csv", checks)
        rows(out / "reobserve_pairs.csv", pairs)
        hist = [
            dict(
                source="R6_HISTORY",
                slot=v["slot"],
                started=True,
                status=v["status"],
                episode=v["run"],
                dispatch_observed="NA",
            )
            for v in read(ROOT / "A0/provenance.json")["sources"]
        ]
        diag = [
            dict(
                source="ISOLATED",
                slot=v["slot"],
                started=True,
                status=v["result"],
                dispatch_observed="NA",
            )
            for v in table(ROOT / "X0/diagnostics.csv")
        ]
        unused = [
            dict(source="ISOLATED", slot=f"D-{j}", started=False, status="NO_REPAIR")
            for j in range(5, 9)
        ]
        test = [
            dict(
                source="INERT",
                slot=v["case"],
                started=True,
                status="RECONCILE" if v["uncertain"] else "COMPLETE",
                dispatch_observed=v["external"],
                exit_clean=v["exit_clean"],
                episode_success="NA",
            )
            for v in checks
        ]
        rows(out / "trials.csv", hist + diag + unused + test + planned)
        save(
            out / "trials_meta.json",
            dict(
                historical=22,
                inert=len(test),
                diagnostics=len(diag),
                native=0,
                native_refusal_rate=None,
                reason="BLOCKED_X0",
                pending_native=[],
                synthetic_uncertain=[v["case"] for v in checks if v["uncertain"]],
            ),
        )
        res.append(
            "4/8 diagnostics, 0/18 native. 38 isolated receiver histories, 3 synthetic latches retained."
        )


def seal():
    from r7_common import git
    from r8_campaign import index, inspect
    from r8_history import audit

    with stage("Z0", ["Accounting", "X0", "L0"], sha(ROOT / "H0/contract.json")) as (out, res):
        info, _ = audit()
        require(info == read(ROOT / "A0/provenance.json"), "identity")
        verify_offline()
        save(out / "post.json", info)
        save(
            out / "reports.json",
            {
                f: sha(Path(f))
                for f in git(
                    "ls-files", "reports/SYS0_R8*", "docs/protocols/SYS0_R8.md"
                ).splitlines()
            },
        )
        save(out / "tests.json", index(ROOT / "tests"))
        require("complete 22 27777 70" in (ROOT / "tests/windows.log").read_text(), "Windows")
        require("423 passed" in (ROOT / "tests/pytest.log").read_text(), "pytest")
        res.append("CLOSED_OFFLINE. No actuator, no X1, no retry. Read-only verification only.")
    save(ROOT / "seal.json", index(ROOT))
    inspect()


def verify_offline():
    from r8_campaign import inspect
    from r8_history import timeline

    if (ROOT / "seal.json").exists():
        inspect()
    events = ledger()
    require(
        len([e for e in events if e["kind"] == "reserve" and e["slot"].startswith("D-")]) == 4,
        "diagnostic budget",
    )
    require(read(ROOT / "state.json")["native"] == 0, "native closed")
    require(
        [{k: str(v) for k, v in row.items()} for row in reconcile()]
        == table(ROOT / "Accounting/attribution.csv"),
        "attribution",
    )
    require(
        [{k: str(v) for k, v in row.items()} for row in timeline()]
        == table(ROOT / "A0/timeline.csv"),
        "clocks",
    )
    require(read(ROOT / "L0/checks.json") == dict(failures=[], total=33), "counterexamples")
    print(
        "Verified nine timelines, 38 inert traces and all recorded case outcomes. No native command."
    )


if __name__ == "__main__":
    import sys

    {"account": build, "verify": verify_offline, "seal": seal}[sys.argv[1]]()
