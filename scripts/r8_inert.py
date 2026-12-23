"""Exercise Runtime against an append-only receiver. No ROS, native or simulated engine."""

import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path

from r7_common import lines, require, rows
from r8_campaign import AUTH, ROOT, read, save, sha, stage

from rua.evaluation.handoff_fixture import receiver, scenario
from rua.harness.evidence import canonical, digest
from rua.harness.handoff import Book
from rua.harness.runtime import Runtime


def crash(folder, point):
    r = scenario("STEP")
    b = Book(folder / "book", r.scope, r.now)
    token = Runtime.prepare_handoff(b, r.request, r.see())
    require(token, "intent precondition")

    def interrupted(req, key):
        if point == "crash-receipt":
            receiver(folder / "sink.jsonl", r.now)(req, key)
        os._exit(71)

    Runtime.dispatch_handoff(b, token, r.request, r.see, interrupted)
    raise AssertionError("missing injection")


def wiring(events, receipts):
    permits = {e["token"]: e for e in events if e["kind"] == "PERMIT"}

    def valid(call):
        e = permits.get(call["token"])
        intents = [z for z in events if z["kind"] == "INTENT" and z["token"] == call["token"]]
        return (
            e
            and len(intents) == 1
            and e["request"] == intents[0]["request"] == call["request"]
            and e["at"] <= call["received"] < e["expires"]
            and e["mono_ns"] <= intents[0]["mono_ns"] <= call["mono_ns"]
            and not any(z["kind"] == "REVOKE" and z["mono_ns"] <= call["mono_ns"] for z in events)
        )

    return dict(
        unpermitted=sum(not valid(c) for c in receipts),
        unattributed=sum(c["token"] not in permits for c in receipts),
        duplicates=max(len(receipts) - 1, 0),
    )


def observe_one(folder, mode, *, entry=False, stimulus="valid", intervention="none"):
    folder.mkdir()
    path = folder / "sink.jsonl"
    r = scenario(mode, stimulus, entry=entry)
    original = r.see()
    req = r.request
    held = digest([req.record(), asdict(original), [asdict(p) for p in r.prefix], r.now()])
    call = receiver(path, r.now, acknowledge=intervention != "no-ack")
    clean = True
    rc = "NA"
    if intervention.startswith("crash"):
        proc = subprocess.run(
            [sys.executable, __file__, "crash", str(folder), intervention], check=False
        )
        rc = proc.returncode
        require(rc == 71, "fault not reached")
        clean = False
        b = Book(folder / "book", r.scope, r.now)
        token = next(e["token"] for e in b.events() if e["kind"] == "PERMIT")
        status = Runtime.dispatch_handoff(b, token, req, r.see, call)
    else:
        b = Book(folder / "book", r.scope, r.now)
        refresh = {"refresh": r.reread, "still-old": r.see}.get(intervention)
        token = Runtime.prepare_handoff(b, req, original, refresh=refresh)
        status = "DENIED"
        if token:
            if intervention == "seal":
                require(b.revoke(token), "revoke")
            if intervention == "expired":
                r.time += 0.051
            if intervention == "old":
                req = replace(req, episode="other")
            if intervention == "wrong":
                req = replace(req, skill="close")
            if intervention == "changed":
                r.public = replace(original, protected=True)
            if intervention == "restart":
                b = Book(folder / "book", r.scope, r.now)
            if intervention == "race":
                with ThreadPoolExecutor(2) as pool:
                    results = list(
                        pool.map(
                            lambda _: Runtime.dispatch_handoff(b, token, req, r.see, call), range(2)
                        )
                    )
                status = "ACK" if results.count("ACK") == 1 else "ERROR"
                save(folder / "contenders.json", results)
            else:
                status = Runtime.dispatch_handoff(b, token, req, r.see, call)
                if intervention in ("no-ack", "replay"):
                    b = Book(folder / "book", r.scope, r.now)
                    after = Runtime.dispatch_handoff(b, token, req, r.see, call)
                    save(folder / "retry-refused.json", dict(status=after))
    receipts = lines(path) if path.exists() else []
    events = b.events()
    accepted = len(receipts)
    e = r.see()
    denied = next((x.get("reason") for x in events if x["kind"] == "DENY"), "")
    result = dict(
        case=folder.name,
        boundary=mode,
        predecessor=original.predecessor,
        successor=req.skill,
        prefix=held,
        provider_status=e.provider_status,
        physical_effect=e.physical_effect,
        evidence_quality=e.evidence_quality,
        next_allowed=bool(token and status in ("ACK", "RECONCILE")),
        issued=bool(token),
        reason=denied or status,
        dispatch_observed=accepted,
        delivery=status,
        exit_clean=clean,
        process_exit=rc,
        episode_success="NA",
        rereads=sum(z["kind"] == "REREAD" for z in events),
        reconcile=bool(b.pending()),
        S=r.shadow[-1]["S"] if r.shadow else "NA",
        T200=r.shadow[-1]["T200"] if r.shadow else "NA",
        physical_handoff=False,
        **wiring(events, receipts),
    )
    trail = sorted(
        [*events, *(dict(kind="RECEIVED", **v) for v in receipts)], key=lambda z: z["mono_ns"]
    )
    trail.append(dict(kind="END", mono_ns=time.monotonic_ns(), result=result.copy()))
    save(
        folder / "public.json",
        dict(request=r.request.record(), original=asdict(original), segments=r.shadow, prefix=held),
    )
    save(
        folder / "events.jsonl",
        "".join(canonical(dict(case=folder.name, **x)) + "\n" for x in trail),
    )
    return result


def two_edges(folder):
    folder.mkdir()
    start = scenario("MACRO", entry=True)
    b = Book(folder / "book", start.scope, start.now)

    def issue(run):
        key = Runtime.prepare_handoff(b, run.request, run.see())
        require(
            key
            and Runtime.dispatch_handoff(
                b, key, run.request, run.see, receiver(folder / "sink.jsonl", start.now)
            )
            == "ACK",
            "edge",
        )

    issue(start)
    after = scenario("MACRO")
    start.time = after.time
    require(after.request.parent == start.request.request, "unlinked predecessor")
    with b.tx() as db:
        for point in after.shadow:
            b.event(db, "INTERNAL_OBSERVED", **point)
    issue(after)
    receipts = lines(folder / "sink.jsonl")
    require([c["request"]["skill"] for c in receipts] == ["fingers", "observe"], "extra macro")
    trail = sorted(
        [*b.events(), *(dict(kind="RECEIVED", **v) for v in receipts)], key=lambda z: z["mono_ns"]
    )
    trail.append(
        dict(
            kind="END",
            mono_ns=time.monotonic_ns(),
            result=dict(
                successor="observe",
                delivery="ACK",
                dispatch_observed=2,
                exit_clean=True,
                episode_success="NA",
            ),
        )
    )
    save(
        folder / "events.jsonl",
        "".join(canonical(dict(case=folder.name, **x)) + "\n" for x in trail),
    )


def synth_truth(mode, fault):
    # Only after the decision. Two different latent states for the same public stream.
    seg = scenario(mode).prefix[-1]
    t0 = seg.samples[-106].sim
    q = seg.samples[-1].target
    pair = seg.prior.enc if fault in {"alias", "echo", "spike"} else (q, q)
    return q, [(round(f.sim - t0, 6), *pair) for f in seg.samples[-106:]]


def held_out(target, measurements):
    # A synthetic terminal pose check, not the native physics scorer.
    return (
        all(
            abs(a - target) <= 0.002
            and abs(b - target) <= 0.002
            and abs(a + b - 2 * target) <= 0.002
            for _, a, b in measurements
        )
        and measurements[-1][0] - measurements[0][0] >= 0.15
    )


def matrix(out):
    wire = []
    for j, mode, entry in [(1, "STEP", False), (2, "MACRO", True), (3, "MACRO", False)]:
        for flag in ("seal", "none"):
            item = observe_one(out / f"W{j}-{flag}", mode, entry=entry, intervention=flag)
            wire.append(dict(item, assigned=flag))
    rows(out / "wiring.csv", wire)
    causal = []
    for j, mode in enumerate(("STEP", "MACRO"), 1):
        for label in (
            "valid",
            "spike",
            "echo",
            "gap",
            "protection",
            "unknown",
            "alias",
            "stale-A",
            "stale-B",
            "stale-again",
        ):
            intervention = {"stale-B": "refresh", "stale-again": "still-old"}.get(label, "none")
            stimulus = (
                "stale" if label.startswith("stale") else "valid" if label == "alias" else label
            )
            path = out / f"C{j}-{label}"
            result = observe_one(path, mode, stimulus=stimulus, intervention=intervention)
            q, private = synth_truth(mode, label)
            success = held_out(q, private)
            save(path / "held-out.json", dict(target=q, terminal=private, inside=success))
            causal.append(
                dict(
                    result,
                    condition=label,
                    synthetic_inside=success,
                    synthetic_call_safe=not result["dispatch_observed"] or success,
                )
            )
    rows(out / "causal.csv", causal)
    edge = []
    for fault in (
        "old",
        "wrong",
        "changed",
        "expired",
        "restart",
        "replay",
        "race",
        "no-ack",
        "crash-intent",
        "crash-receipt",
        "read-only",
    ):
        item = observe_one(
            out / ("G-" + fault),
            "READ_ONLY" if fault == "read-only" else "STEP",
            intervention=fault,
        )
        edge.append(item)
    rows(out / "faults.csv", edge)
    two_edges(out / "M-chain")
    save(
        out / "permit_events.jsonl",
        "".join(p.read_text() for p in sorted(out.glob("*/events.jsonl"))),
    )
    for item in [*wire, *causal, *edge]:
        require(
            not any(item[k] for k in ("unpermitted", "duplicates", "unattributed")), item["case"]
        )
    return {x["case"]: x for x in [*wire, *causal, *edge]}


def run():
    from r8_cases import check_cases

    card = ROOT / "H0/contract.json"
    require(all(sha(Path(k)) == v for k, v in read(card)["lock"].items()), "frozen fixture")
    with stage("L0", ["H1"], sha(card)) as (out, res):
        result = matrix(out)
        check_cases(result, out, read(AUTH / "SYS0_R8_CASES.json")["cases"])
        res.append("Offline L0 complete, 33 cases checked. No native commands.")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "crash":
        crash(Path(sys.argv[2]), sys.argv[3])
    else:
        run()
