"""Read-only by default. No route here to a base, trajectory or loaded start."""

import argparse
import subprocess
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from review_sys0 import review
from wbc_cache import cache_check, stable
from wbc_ledger import (
    APP,
    BIN,
    HISTORY,
    PLAN,
    ROOT,
    WS,
    authority,
    bootstrap,
    check,
    digest,
    lines,
    log,
    native,
    need,
    provider,
    read,
    record,
    schedule,
    sha,
    state,
    write_json,
)
from wbc_prefix import interact

from rua.evaluation.r1 import restarts
from rua.evaluation.record import revision, run_dir


def cmd(slot):
    return f"{APP} run --plan {PLAN} --backend WBC --isolated-sim --batch --phase {slot.split('-')[0]} --slot {slot}"


def proof(folder):
    return [p for p in sorted(folder.rglob("*")) if p.is_file() and not p.is_symlink()]


def grade(folder, out):
    subprocess.run(
        [sys.executable, "scripts/wbc_truth.py", folder, out / "receipts.json", out / "truth.json"],
        check=True,
    )
    return read(out / "truth.json")


def replay():
    check()
    need(state()["gates"] == {"S0": "PASS", "P0": "PASS"}, "historical phase")
    out = run_dir(ROOT, "history")
    for p in HISTORY:
        for k, h in read(p / "hashes.json").items():
            need(sha(p / k) == h, k)
        for case, arm in [("nominal", "A"), ("stale", "A"), ("stale", "B")]:
            d = out / (p.name + "_" + case + arm)
            result = interact(p, d, dict(condition=case, arm=arm, phase="history"))
            truth = grade(p, d)
            expect = case == "nominal" or arm == "B"
            need((truth["status"] == "PASS") == result.advance == expect, "prefix")
            if expect:
                refusal = read(d / "refusal.json")["result"]
                need(
                    refusal["dispatch"] == "NONE"
                    and refusal["reason"] == "REFERENCE_OUT_OF_BOUNDS",
                    "H1",
                )
            print(d, result.reason, truth["status"])
    record("gate", proof(out), stage="H0", status="PASS", folder=str(out.relative_to(ROOT)))
    record("gate", stage="H1", status="PASS", next=cmd("W0-01"))


def loadmap(done, out):
    # No intervention. Capture dynamic library identities from the existing group.
    observed = {}
    while not done.wait(0.4):
        for path in Path("/proc").glob("[0-9]*/exe"):
            try:
                exe = path.resolve(strict=True)
                if exe.name not in ("fixed", "mobile_manipulator_mpc_node", "go2_x5_ocs2_node"):
                    continue
                data = observed.setdefault(
                    exe.name, dict(pid=path.parent.name, exe=str(exe), libraries=set())
                )
                if data["pid"] != path.parent.name:
                    raise RuntimeError("multiple processes")
                for row in (path.parent / "maps").read_text().splitlines():
                    parts = row.split(None, 5)
                    if (
                        len(parts) == 6
                        and parts[5].startswith("/")
                        and ".so" in parts[5]
                        and "x" in parts[1]
                    ):
                        name = parts[5]
                        if "/cppad_generated/" in name:
                            data.setdefault("mapped_inodes", {})[parts[4]] = name
                            name = name.removesuffix(" (deleted)")
                        data["libraries"].add(name)
            except (OSError, ProcessLookupError):
                continue
    for data in observed.values():
        data["libraries"] = {
            k: sha(Path(k)) for k in sorted(data["libraries"]) if Path(k).is_file()
        }
    write_json(out / "libraries.json", observed)


def observe(folder, ws, binary, old, role, out):
    done = threading.Event()
    write_json(out / "native.json", dict(run=folder.name, mono=time.monotonic()))
    with ThreadPoolExecutor(2) as pool:
        capture = pool.submit(interact, folder, out / "api", role, done)
        lib = pool.submit(loadmap, done, out)
        try:
            return native.execute(
                folder, ws, binary, old, private_cache=(out / "codegen").resolve()
            )
        finally:
            done.set()
            for f, name in ((capture, "observer"), (lib, "lib")):
                try:
                    f.result()
                except Exception:
                    (out / (name + ".error")).write_text(traceback.format_exc())


def match_load(folder, out):
    loaded = read(folder / "loaded.json")
    expected = read(HISTORY[0] / "loaded.json")
    libs = read(out / "libraries.json")
    for k in expected:
        if k == "libmujoco":
            need(loaded[k] == expected[k], "mujoco load")
        else:
            need(
                loaded[k]["sha"] == expected[k]["sha"] and libs[k]["pid"] == loaded[k]["pid"],
                "loaded identity",
            )
    active = {k: dict(exe=d["exe"], libraries=d["libraries"]) for k, d in libs.items()}
    need(len(active) == 3, "libraries")
    write_json(out / "active.json", active)
    if (ROOT / "slots/W0-01/active.json").exists():
        ref = read(ROOT / "slots/W0-01/active.json")
        need(stable(active) == stable(ref), "static libraries")
        need(
            cache_check(active, folder, out / "codegen")
            == read(ROOT / "cache-review.json")["output"],
            "generated functional sections",
        )


def review_run(folder, out):
    match_load(folder, out)
    output = out / "review"
    output.mkdir()
    # The original hand evaluator requires exactly the stand and this finger run.
    if read(folder / "manifest.json")["sys0"]["stage"] == "fingers":
        first = folder.parent / read(ROOT / "slots/W0-01/native.json")["run"]
        pair = out / "pair"
        pair.mkdir()
        for p in (first, folder):
            (pair / p.name).symlink_to(p.resolve(), target_is_directory=True)
        folder = pair / folder.name
    result = review(folder, output)
    need(result["unloaded_pass"], "not qualified")
    return result


def results(group):
    return [e for e in log() if e["kind"] == "finish" and e["slot"].startswith(group + "-")]


def qualify(phase, events):
    good = [e for e in events if e["status"] == "PASS"]
    if phase == "W0":
        if (
            len(good) != 3
            or [e["slot"] for e in good] != ["W0-02", "W0-03", "W0-04"]
            or not repaired()
        ):
            return "BLOCKED"
        metrics = [read(ROOT / "runs" / e["run"] / "metrics.json") for e in events[1:]]
        pairs = restarts(metrics)
        need(len(pairs) == 3, "F")
        write_json(ROOT / "F.json", pairs)
        print("F", [(r["status"], r["xyz_mm"], r["arm_rad"]) for r in pairs], flush=True)
        return "PASS" if all(p["status"] == "PASS" for p in pairs) else "OBSERVATION_ONLY"
    return "CLOSED"


def repaired():
    es = log()
    return (
        len(es) > 7
        and es[7]["kind"] == "repair"
        and es[7]["issue"] == "generated-artifact-accounting"
        and es[7]["resolves"] == 5
        and es[5]["slot"] == "W0-01"
        and es[5]["status"] == "TECH_ERROR"
    )


def allowed(role):
    s = check()
    need(read(ROOT / "slots.json")["order"] == schedule(), "schedule")
    phase = role["phase"]
    done = results(phase)
    need(
        len(done) + 1 == role["idx"]
        and (
            phase not in s["gates"]
            or (
                phase == "W0"
                and repaired()
                and role["slot"] in log()[7]["remaining"]
                and len([e for e in log() if e.get("stage") == "W0"]) == 1
            )
        )
        and s["remaining"] > 0,
        "slot",
    )
    need(
        s["gates"].get("H1") == "PASS"
        and not any(e.get("shared_stop") and not (repaired() and e["index"] == 5) for e in log()),
        "predecessor or common stop",
    )
    if phase != "W0":
        need(s["gates"].get("W0") in ("OBSERVATION_ONLY", "PASS"), "observation gate")
        need(s["gates"].get("H2") == s["gates"].get("H3") == "PASS", "experiments not frozen")
        need(s["gates"].get("W1") == "BLOCKED" and s["gates"].get("K0") == "BLOCKED", "task choice")
        need(
            read(ROOT / "confirm.json")["commit"] == revision()["git_commit"], "confirmation build"
        )
    if phase == "W0" and done:
        need(repaired() and log()[7]["git_commit"] == revision()["git_commit"], "development build")
    elif done:
        need(done[0]["git_commit"] == revision()["git_commit"], "different group")
    need(not revision()["git_dirty"], "clean")


def launch(role):
    phase, slot = role["phase"], role["slot"]
    allowed(role)
    before, spec = provider()
    out = ROOT / "slots" / slot
    out.mkdir(parents=True)
    spec["sys0"]["stage"] = role["task"]
    spec["harness"]["stage"] = slot
    write_json(
        out / "intent.json",
        dict(role=role, provider=digest(before), claim=time.monotonic(), **revision()),
    )
    record("reserve", [out / "intent.json"], role=role, slot=slot, next=APP + " resume")

    def service(*args):
        return observe(*args, role=role, out=out)

    status, reason, run, shared = "TECH_ERROR", "UNCONFIRMED", None, False
    folder = None
    try:
        outcome = native.r3.r2.run(
            WS,
            spec,
            BIN,
            "H0",
            "preflight" if phase == "W0" else "confirm",
            role["idx"],
            "batch",
            group=phase,
            executor=service,
            count=dict(W0=4, F0=10, R0=12)[phase],
        )
        run = outcome["run"]
        folder = ROOT / "runs" / run
        events = lines(folder / "ros.jsonl")
        if any(k == "abort_cause" for _, k, v in events) or outcome.get("v1", {}).get(
            "interventions"
        ):
            status = "SAFETY_STOP"
            reason = str([v for _, k, v in events if k == "abort_cause"]) or "native intervention"
            raise RuntimeError("seal")
        if not outcome["ready"] or outcome["status"] != "PASS":
            reason = "ORIGINAL_GATES"
            status = "FAIL" if outcome["technical"] == "PASS" else "TECH_ERROR"
            raise RuntimeError("native gates")
        review_run(folder, out)
        truth = grade(folder, out / "api")
        o = read(out / "api/observation.json")
        r = o["result"]
        need(o["live"] and not o["publishers"] and not o["steps"], "source")
        status = "PASS" if truth["status"] == "PASS" and r["effect"] == "VERIFIED" else "FAIL"
        reason = r["reason"]
        if phase == "W0":
            need(read(out / "api/refusal.json")["result"]["dispatch"] == "NONE", "no motion")
        print(slot, run, status, reason, "truth", truth["status"], flush=True)
    except Exception as exc:
        (out / "error.txt").write_text(traceback.format_exc())
        print((out / "error.txt").read_text()[-880:], flush=True)
        if reason == "UNCONFIRMED":
            reason = str(exc)
        shared = status in ("SAFETY_STOP", "TECH_ERROR")
    try:
        after, _ = provider()
        need(digest(after) == digest(before), "identity")
        write_json(
            out / "cleanup.json", dict(provider=digest(after), mono=time.monotonic(), clean=True)
        )
    except Exception:
        shared = True
        status = "TECH_ERROR"
        reason = "cleanup or identity"
        (out / "cleanup.error").write_text(traceback.format_exc())
    record(
        "finish",
        proof(out)
        + ([folder / "hashes.json"] if folder and (folder / "hashes.json").exists() else []),
        slot=slot,
        run=run,
        status=status,
        reason=reason,
        shared_stop=shared,
        exit_code=int(status != "PASS"),
    )
    done = results(phase)
    more = [x for x in schedule() if x["phase"] == phase and x["idx"] > role["idx"]]
    stop = (
        shared
        or (phase == "W0" and status != "PASS")
        or (
            len(done) >= 2
            and status != "PASS"
            and done[-2]["status"] != "PASS"
            and done[-2]["reason"] == reason
        )
    )
    if stop or not more:
        final = "SEALED" if stop else qualify(phase, done)
        record(
            "gate",
            [ROOT / "F.json"] if phase == "W0" and (ROOT / "F.json").exists() else [],
            stage=phase,
            status=final,
            unused=[x["slot"] for x in more],
            next=APP + " resume",
        )
    else:
        record("next", next=cmd(more[0]["slot"]))
    return not stop


def main():
    p = argparse.ArgumentParser()
    p.add_argument(
        "action",
        nargs="?",
        default="inspect",
        choices=["inspect", "preflight", "replay", "resume", "run", "score", "report"],
    )
    for k in ("plan", "backend", "phase", "slot"):
        p.add_argument("--" + k)
    for k in ("isolated-sim", "batch"):
        p.add_argument("--" + k, action="store_true")
    a = p.parse_args()
    authority()
    if a.action == "inspect":
        print(state())
        return
    if a.action in ("score", "report"):
        from wbc_report import report

        return report(a.action)
    with native.own(WS, native.r3.r2.OUT):
        if a.action == "preflight":
            if not log():
                bootstrap()
            else:
                provider()
            print(check())
        elif a.action == "replay":
            replay()
        elif a.action == "resume":
            provider()
            print(check())
            for e in log():
                if e["kind"] == "finish" and e["run"]:
                    f = ROOT / "runs" / e["run"]
                    for k, h in read(f / "hashes.json").items():
                        need(sha(f / k) == h, k)
        elif a.action == "run":
            need(
                a.isolated_sim and a.batch and a.backend == "WBC" and a.plan == PLAN,
                "explicit selection",
            )
            role = next(
                item for item in schedule() if item["slot"] == a.slot and item["phase"] == a.phase
            )
            if not launch(role):
                raise SystemExit(2)
    if a.action == "run":
        with native.own(WS, native.r3.r2.OUT):
            print("locks released and reacquired", a.slot, flush=True)


if __name__ == "__main__":
    main()
