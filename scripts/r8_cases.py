"""Evaluate pinned counterexamples after closing the public call streams."""

import subprocess
import sys

import numpy as np
from r7_common import lines, require, rows
from r7_physics import follow
from r8_boundary import boundary
from r8_campaign import ROOT, read, save, table
from r8_exit import eligible

from rua.evaluation.lifecycle import Owned, outcome
from rua.harness.evidence import canonical


def close_group(sealed, unspent):
    return dict(rescheduled=0 if sealed else unspent, report=True)


def final(effect, clean, protected):
    return effect == "PASS" and clean == "CLEAN" and not protected


def detection_rate(hits, negatives):
    return hits / negatives if negatives else None


def check_cases(r, out, specs):
    def calls(key):
        return r[key]["dispatch_observed"]

    a = table(ROOT / "A0/timeline.csv")[1]
    verdicts = table(ROOT / "H1/paired_verdicts.csv")
    close = next(
        x for x in verdicts if x["slot"] == a["slot"] and x["seq"] == "2" and x["judge"] == "T"
    )
    negatives = sum(
        x["judge"] == "T" and x["actual_final_200ms"] not in ("CENSORED", "SUCCESS")
        for x in verdicts
    )
    require(
        round(float(a["gap_us"]), 3) == 22.346 and round(float(a["dwell_ms"])) == 152,
        "clock anchor",
    )
    exits = table(ROOT / "X0a/exit_chain.csv")
    leaf = next(x for x in exits if x["role"] == "ee_trajectory_node" and x["slot"] == "R0-08")
    failed = outcome(0, {"a": int(leaf["exit_code"])}, {"a"})
    missing = outcome(0, {}, {"a"})
    owned = Owned()
    child = owned.start(
        [
            sys.executable,
            "-u",
            "-c",
            "import time,signal,sys;signal.signal(2,lambda *_:sys.exit(0));print(1);time.sleep(5)",
        ],
        stdout=subprocess.PIPE,
    )
    require(child.stdout.readline().strip() == b"1", "ready")
    first = owned.close(child)
    second = owned.close(child)
    require(first is second and second.code == 0, "cleanup")
    m = lines(out / "M-chain/events.jsonl")
    skills = [e["request"]["skill"] for e in m if e["kind"] == "RECEIVED"]
    single = {"open", "close", "reopen"}
    require(sum(e["kind"] == "INTERNAL_OBSERVED" for e in m) == 3, "internal")
    require(
        all(r[f"W{i}-seal"]["prefix"] == r[f"W{i}-none"]["prefix"] for i in range(1, 4)),
        "wiring prefix",
    )
    alias = r["C1-alias"]
    normal = r["C1-valid"]
    require(
        normal["prefix"] == alias["prefix"]
        and normal["synthetic_inside"] != alias["synthetic_inside"],
        "equivalence pair",
    )
    same = all(
        normal[k] == alias[k]
        for k in (
            "provider_status",
            "physical_effect",
            "S",
            "T200",
            "delivery",
            "next_allowed",
            "dispatch_observed",
        )
    )
    require(
        not any(
            "private" in k or "truth" in k for k in read(out / "C1-alias/public.json")["original"]
        ),
        "public schema",
    )
    d = np.arange(35) * 0.002
    old = r["C1-stale-A"]
    protected = r["C1-protection"]
    result = [
        dict(remaining_sim_window="UNKNOWN" if a["store_exact_s"] == "UNKNOWN" else "UNRESOLVED"),
        dict(original="PASS" if a["P_OK"] == "True" else "FAIL", T200=close["declaration"]),
        dict(
            boundary=boundary(whole=True),
            internal_permits=sum(
                e["kind"] == "PERMIT" and e["request"]["skill"] in single for e in m
            ),
        ),
        dict(
            boundary=(selected := boundary(whole=True, single=True, automatic=True, wait=True)),
            step_allowed=selected == "STEP",
        ),
        dict(boundary=boundary(whole=False), native_starts=read(ROOT / "state.json")["native"]),
        dict(clean=failed == "CLEAN", eligible_for_X1=eligible(failed == "CLEAN")),
        dict(exit=missing, eligible_for_X1=eligible(missing == "CLEAN")),
        dict(old=leaf["historical"]),
        dict(eligible_for_X1=eligible(True, verified=True, authorized=True)),
        dict(actual_cleanup_calls=len(second.signals)),
        dict(calls=calls("G-old")),
        dict(calls=calls("G-wrong")),
        dict(calls=calls("G-changed")),
        dict(calls=calls("G-race")),
        dict(new_calls=calls("G-crash-intent"), reconcile=r["G-crash-intent"]["reconcile"]),
        dict(
            successor_calls=calls("C1-protection"),
            episode_success=final("PASS", "CLEAN", protected["reason"] == "PROTECTION"),
        ),
        dict(effect_verified=r["C1-echo"]["physical_effect"] == "PASS"),
        dict(detection_rate=detection_rate(0, negatives)),
        dict(T200_pass=r["C1-gap"]["T200"]),
        dict(
            independent_evidence_added=any(
                x["independent_channel"] != "NOT_OBSERVABLE" for x in verdicts
            )
        ),
        dict(
            identical_online_decisions=same,
            accessed_private_fields=len(
                set(read(out / "C1-alias/public.json")["original"])
                & {"truth", "synthetic_inside", "private"}
            ),
        ),
        dict(
            S_pass=alias["S"],
            T200_pass=alias["T200"],
            independent_success=alias["synthetic_inside"],
        ),
        dict(external_calls=[calls("W1-seal"), calls("W1-none")]),
        dict(whole_calls=skills.count("fingers"), step_calls=sum(k in single for k in skills)),
        dict(external_calls=calls("G-read-only")),
        dict(reissues=max(0, calls("G-no-ack") - 1)),
        dict(physical_handoff_claim=r["W3-none"]["physical_handoff"]),
        dict(
            future_100ms={-1: "CENSORED", 0: "OUT", 1: "IN"}[
                int(follow(d, np.ones_like(d, dtype=bool))[0])
            ]
        ),
        dict(
            physical_effect=normal["physical_effect"],
            episode_success=final(normal["physical_effect"], failed, False),
        ),
        dict(
            rereads=old["rereads"],
            calls=calls("C1-stale-A"),
            effect="NA" if not calls("C1-stale-A") else "UNKNOWN",
        ),
        *[dict(rereads=r[k]["rereads"], calls=calls(k)) for k in ("C1-stale-B", "C1-stale-again")],
        close_group(True, 2),
    ]

    checks = []
    for i, (given, actual) in enumerate(zip(specs, result, strict=True), 1):
        require(given["id"] == f"R8-{i:02d}", "case order")
        checks.append(
            dict(
                case=given["id"],
                name=given["name"],
                observed=canonical(actual),
                expected=canonical(given["expected"]),
                passed=canonical(given["expected"]) == canonical(actual),
            )
        )
    rows(out / "cases.csv", checks)
    failures = [x for x in checks if not x["passed"]]
    save(out / "checks.json", dict(total=len(checks), failures=failures))
    require(len(checks) == 33 and not failures, failures)
    for j in range(1, 4):
        require((calls(f"W{j}-seal"), calls(f"W{j}-none")) == (0, 1), "wiring")
    for j in (1, 2):
        for x in (
            "valid",
            "alias",
            "stale-B",
            "spike",
            "echo",
            "gap",
            "protection",
            "unknown",
            "stale-A",
            "stale-again",
        ):
            require(calls(f"C{j}-{x}") == int(x in ("valid", "alias", "stale-B")), x)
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
        name = "G-" + fault
        require(calls(name) == int(fault in ("replay", "race", "no-ack", "crash-receipt")), name)
        require(
            r[name]["reconcile"] == (fault.startswith("crash") or fault == "no-ack"), "reconcile"
        )
