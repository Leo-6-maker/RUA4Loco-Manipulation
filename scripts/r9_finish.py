"""Read-only receipt reconciliation and local R9 closeout. No launch actions."""

import sys
from pathlib import Path

from r7_common import git, lines, rows
from r8_campaign import index, table
from r9_audit import sources
from r9_campaign import DIAGNOSTICS, ROOT, inspect, ledger, read, require, save, sha, stage
from r9_gate import judge
from r9_m1 import prefix, reconcile
from r9_verdict import check

M1 = ROOT / "M1-f1"
MOVIE = ROOT / "tests/review.json"


def tracks():
    data = {}
    for phase in ("M1", "M1-f1"):
        folder = ROOT / phase
        for key in read(folder / "contract.json")["M1"]:
            if not (folder / key / "status.json").exists():
                continue
            item, events = reconcile(folder / key)
            data[phase + "/" + key] = dict(events=events, result=item)
    for slot in DIAGNOSTICS:
        folder = ROOT / slot
        a = read(folder / "account.json")
        source = lines(folder / "source.jsonl")
        sub = lines(folder / "listener.jsonl")
        sent = [e for e in source if e["kind"] == "PUBLISH"]
        got = [e for e in sub if e["kind"] == "CALLBACK"]
        points = [
            sent[0],
            sent[-1],
            got[0],
            got[-1],
            *(e for e in sub if e["kind"] != "CALLBACK"),
            dict(kind="EXIT_REQUEST", ns=a["closure"]["sent_ns"][0]),
        ]
        unique = {(x["kind"], x["ns"]): x for x in points}
        events = [dict(x, mono_ns=x["ns"]) for x in sorted(unique.values(), key=lambda e: e["ns"])]
        data["X1/" + slot] = dict(events=events, result=read(folder / "coverage.json"))
    return data


def accounting(out):
    trials = []
    for key, track in tracks().items():
        r = track["result"]
        row = dict(series=key, started=True, **r)
        if key.startswith("M1/"):
            row["classification"] = "INTERRUPTED_GROUP"
        elif key.startswith("M1-f1/"):
            row["classification"] = "INJECTED_FAIL_DETECTED" if r["unpermitted"] else "INERT_ONLY"
        else:
            row["classification"] = "DIAGNOSTIC_ONLY"
        trials.append(row)
    for slot in ["D1-idle", *[f"D3-{i}" for i in range(1, 5)]]:
        trials.append(
            dict(
                series="X1/" + slot,
                slot=slot,
                started=False,
                classification="R8_IDLE_REFERENCE"
                if slot.startswith("D1")
                else "NO_NEW_HYPOTHESIS",
            )
        )
    for slot in ("X2-1", "X2-2", "Q0-D", "Q0-A", *[f"P0-{i}" for i in range(1, 9)]):
        trials.append(
            dict(
                series="native/" + slot,
                slot=slot,
                source="NATIVE",
                started=False,
                classification="BLOCKED_X1",
                physical_effect="NA",
                task_success="NA",
                received="NA",
                native_exit="NA",
                caller="NA",
                opportunity="NA",
            )
        )
    rows(out / "trials.csv", trials)
    pairs = []
    for i, (condition, order) in enumerate(
        [("normal", "AB"), ("normal", "BA"), ("stale", "AB"), ("stale", "BA")]
    ):
        ids = {k: f"P0-{2 * i + j + 1}" for j, k in enumerate(order)}
        pairs.append(
            dict(
                pair=i + 1,
                condition=condition,
                order=order,
                **ids,
                seed="NOT_ENROLLED",
                starts=0,
                complete=False,
                comparable=False,
                effect="NA",
                cost="NA",
                reason="X1 blocked before Q0",
            )
        )
    rows(out / "pairs.csv", pairs)
    save(
        out / "native.json",
        dict(
            cap=12,
            started=0,
            macro_calls=0,
            opportunities=0,
            receipts_observable=0,
            scorable_motion=0,
            scorable_exit=0,
            eligible_pairs=0,
            task_rate=None,
            negative_detection_rate=None,
            benefit_claim=False,
            unspent_carried=0,
        ),
    )
    rows(out / "interrupted.csv", [t for t in trials if t["classification"] == "INTERRUPTED_GROUP"])


def verify():
    require(sources() == read(ROOT / "A0/evidence_index.json"), "anchor mismatch")
    require(judge()[1] == read(ROOT / "X1/gate_decision.json"), "exit gate drift")
    require(prefix() == read(M1 / "prefix.json"), "recorded prefix")
    require(read(MOVIE) == tracks(), "review drift")
    active = read(MOVIE)
    rows1 = [v for k, v in active.items() if k.startswith("M1-f1/")]
    from r9_campaign import QUEUE

    chain = [
        v for slot in read(M1 / "contract.json")["M1"] for v in active["M1-f1/" + slot]["events"]
    ]
    require(chain == lines(M1 / "dispatch_chain.jsonl") and len(rows1) == 8, "receipt drift")
    require(len(QUEUE["tasks"]) == 9 and len(table(M1 / "dispatch.csv")) == 8, "tasks")
    events = ledger()
    require(
        [e["slot"] for e in events if e["kind"] == "reserve" and e["slot"] in DIAGNOSTICS]
        == list(DIAGNOSTICS),
        "budget",
    )
    print(
        "Verified three isolated diagnostics, interrupted group, eight current receiver checks and original file hashes."
    )
    if (ROOT / "seal.json").exists():
        inspect()


def seal():
    verify()
    with stage("Z0", ["M1-f1", "X1"], sha(M1 / "contract.json")) as (out, res):
        check(out)
        accounting(out)
        save(out / "post.json", sources())
        save(
            out / "reports.json",
            {
                k: sha(Path(k))
                for k in git(
                    "ls-files", "reports/SYS0_R9*", "docs/protocols/SYS0_R9.md"
                ).splitlines()
            },
        )
        save(out / "tests.json", index(ROOT / "tests"))
        require(
            "passed" in (ROOT / "tests/pytest.log").read_text()
            and "verified" in (ROOT / "tests/windows.log").read_text(),
            "regression",
        )
        res.append(
            "CLOSED_OFFLINE. Native 0/12. No pending native episode. Do not reissue test intents."
        )
    save(ROOT / "seal.json", index(ROOT))
    inspect()


if __name__ == "__main__":
    if sys.argv[1] == "review":
        save(MOVIE, tracks())
    elif sys.argv[1] == "seal":
        seal()
    else:
        verify()
