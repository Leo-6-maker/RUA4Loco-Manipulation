"""Offline R22 work-order advisor. Reads files only. Cannot grant or execute a trial."""

import argparse
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NATIVE = "N1 I1 I2 N2 N3 I3 H1 C1 C2 H2".split()
ORDER = "BASE AUDIT REPLAY SYNC ISO WINDOW OWNER CLEAR BENCH LOCK N1 I_READY I1 I2 N_MORE N2 N3 I3 QUAL_N QUAL_I H1 C1 C2 H2 SCORE Z".split()
TERMINAL = {"PASS", "FAIL", "UNKNOWN", "BLOCKED", "NOT_RUN", "INTERRUPTED"}
LIMITS = {
    "sim_only": True,
    "hardware": False,
    "controller_changes": False,
    "relax_protection": False,
    "set_clock": False,
    "remote_application_push": False,
    "external_models": False,
    "automatic_actuation": False,
    "native_max": 10,
    "static_max": 6,
    "transfer_max": 4,
    "nonzero_max": 2,
}
DEPS = {
    "BASE": ["", ""],
    "AUDIT": ["BASE", ""],
    "REPLAY": ["BASE AUDIT", ""],
    "SYNC": ["BASE", ""],
    "ISO": ["BASE", ""],
    "WINDOW": ["REPLAY SYNC ISO", ""],
    "OWNER": ["BASE ISO", ""],
    "CLEAR": ["BASE", ""],
    "BENCH": ["BASE", ""],
    "LOCK": ["AUDIT WINDOW CLEAR", "OWNER"],
    "N1": ["LOCK", ""],
    "I_READY": ["N1 OWNER CLEAR", ""],
    "I1": ["I_READY", ""],
    "I2": ["I1", ""],
    "N_MORE": ["N1", "I1 I2"],
    "N2": ["N_MORE", ""],
    "N3": ["N2", ""],
    "I3": ["I2 N3", ""],
    "QUAL_N": ["N1 N2 N3", "I3"],
    "QUAL_I": ["I1 I2 I3", ""],
    "H1": ["", "QUAL_N QUAL_I"],
    "C1": ["H1", ""],
    "C2": ["C1", ""],
    "H2": ["H1", "C1 C2"],
}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def read(name):
    return json.loads((HERE / f"SYS0_R22_{name}.json").read_text(encoding="utf-8"))


def validate(q, m):
    require(q["schema"] == "rua.r22.queue.v1" and m["schema"] == "rua.r22.design.v1", "schema")
    require(q["executable"] is False and m["executable"] is False, "read-only design")
    require(
        q["plan_ref"] == "plan/sys0-r22-clock-gated-handoff"
        and q["plan_parent"] == "13fc65eee13e27a7fec48d8110850548f9511e67",
        "parent",
    )
    require(
        q["application_base"] == "ec0061a9eaf1e61a0a213cb2bf240bab13927a29"
        and q["r21_build"] == "0a797888d9563eaa8e708cf789733dadca9cb2a8",
        "application lineage",
    )
    require(
        q["source_branch"] == "research/sys0-r21-early-guard-i7"
        and q["local_branch"] == "research/sys0-r22-clock-gated-handoff",
        "branches",
    )
    require(json.dumps(q["limits"], sort_keys=True) == json.dumps(LIMITS, sort_keys=True), "limits")
    require(
        len(set(q["files"])) == 16 and all((ROOT / f).is_file() for f in q["files"]), "plan files"
    )
    require([r["id"] for r in q["stages"]] == ORDER, "order")
    for i, s in enumerate(q["stages"]):
        name = s["id"]
        req, after = DEPS.get(name, ("", ""))
        expected = after.split() if name in DEPS else ORDER[:i]
        require(s["native"] is (name in NATIVE), name)
        require(s["requires"] == req.split() and s["after_terminal"] == expected, name)
        require(s["any_pass"] == (["QUAL_N", "QUAL_I"] if name == "H1" else []), name)
        require(set(s["requires"] + expected + s["any_pass"]) <= set(ORDER[:i]), "cycle")
    require([s["id"] for s in m["slots"]] == NATIVE, "slot order")
    roles = {"N": "natural", "I": "single_I7", "H": "zero", "C": "original_C"}
    for r in m["slots"]:
        a = r["id"][0]
        require(r["pair"] == int(r["id"][1]) and r["role"] == roles[a], "slot role")
        require(r["phase"] == ("static" if a in "NI" else "transfer"), "slot phase")
    expected = "AUDIT/A01 AUDIT/A02 REPLAY/R01 REPLAY/R02 REPLAY/R03 REPLAY/R04 REPLAY/R05 REPLAY/R06 SYNC/T01 WINDOW/T02 WINDOW/T03 WINDOW/T04 OWNER/O01 OWNER/O02 OWNER/O03 CLEAR/D01 CLEAR/D02 BENCH/B01 BENCH/B02 BENCH/B03 LOCK/L01 I_READY/D03".split()
    require([r["stage"] + "/" + r["id"] for r in m["rows"]] == expected, "matrix")


def next_step(q, done, stopped):
    candidates = []
    for s in q["stages"]:
        name = s["id"]
        if name in done:
            continue
        if s["native"] and stopped:
            candidates.append((name, "CLOSE", "shared_stop"))
            continue
        if not set(s["requires"] + s["after_terminal"] + s["any_pass"]) <= done.keys():
            continue
        failed = [d for d in s["requires"] if done[d] != "PASS"]
        if s["any_pass"] and not any(done[d] == "PASS" for d in s["any_pass"]):
            failed.extend(s["any_pass"])
        if failed:
            candidates.append((name, "CLOSE", ",".join(failed)))
        else:
            candidates.append((name, "EVALUATE", "local evidence and live guards required"))
    return candidates


def nonempty(value):
    return isinstance(value, str) and value.strip().lower() not in {"", "na", "n/a", "-", "none"}


def advise(q, records, plan, campaign):
    require(
        re.fullmatch("[0-9a-f]{40}", plan)
        and plan not in {q["application_base"], q["plan_parent"], q["r21_build"], "0" * 40}
        and nonempty(campaign),
        "campaign and full plan SHA",
    )
    require(
        records
        and records[0]
        == {"event": "HEADER", "campaign": campaign, "plan": plan, "base": q["application_base"]},
        "ledger identity",
    )
    done = {}
    active = None
    stopped = False
    used = []
    for line, r in enumerate(records[1:], 2):
        kind = r["event"]
        require(nonempty(r.get("evidence")), f"missing evidence at {line}")
        require("Z" not in done, "already sealed")
        if kind == "TRIP":
            require(
                not stopped and "SCORE" not in done and nonempty(r.get("reason")), "invalid trip"
            )
            stopped = True
            continue
        name = r["stage"]
        choices = {a: b for a, b, _ in next_step(q, done, stopped)}
        if kind == "BEGIN":
            require(
                not active and choices.get(name) == "EVALUATE", f"blocked or overlapping {name}"
            )
            if name in NATIVE:
                require(not stopped and name not in used and len(used) < 10, "closed native budget")
                used.append(name)
            active = name
            continue
        require(kind == "END" and r["status"] in TERMINAL, "status")
        status = r["status"]
        require(status == "PASS" or nonempty(r.get("reason")), "explain non-pass")
        if active:
            require(
                active == name and status not in {"NOT_RUN", "BLOCKED"}, "active trial mismatch"
            )
            if name in NATIVE:
                require(type(r.get("shared_stop")) is bool, "explicit native stop status")
                require(r["shared_stop"] is stopped, "trip must be latched explicitly")
                require(not stopped or status != "PASS", "no pass after trip")
            active = None
        else:
            require(
                name in choices and status in {"BLOCKED", "NOT_RUN"} and name not in {"SCORE", "Z"},
                "missing BEGIN or duplicate",
            )
        done[name] = status
    tasks = next_step(q, done, stopped) if not active else []
    return {
        "permission": False,
        "native_closed": stopped or "Z" in done,
        "slots_used": used,
        "reconcile_only": active,
        "frontier": tasks,
        "terminal": done,
        "sealed": done.get("Z") == "PASS",
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--plan")
    p.add_argument("--campaign")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--header", action="store_true")
    g.add_argument("--ledger", type=Path)
    g.add_argument("--list", action="store_true")
    a = p.parse_args()
    try:
        q, m = read("QUEUE"), read("MATRIX")
        validate(q, m)
        if a.list:
            for row in m["rows"] + m["slots"]:
                print(json.dumps(row, ensure_ascii=False))
            return
        if a.header or a.ledger:
            require(a.plan and a.campaign, "supply --plan and --campaign")
            records = (
                [
                    {
                        "event": "HEADER",
                        "campaign": a.campaign,
                        "plan": a.plan,
                        "base": q["application_base"],
                    }
                ]
                if a.header
                else [
                    json.loads(line) for line in a.ledger.read_text(encoding="utf-8").splitlines()
                ]
            )
            result = advise(q, records, a.plan, a.campaign)
            if a.header:
                result = records[0]
        else:
            result = {
                "kind": "design_only",
                "stages": len(ORDER),
                "checks": len(m["rows"]),
                "native_cap": len(NATIVE),
                "permission": False,
            }
        print(json.dumps(result, ensure_ascii=False))
    except (KeyError, TypeError, AttributeError, IndexError, ValueError, OSError) as error:
        p.error(str(error))


if __name__ == "__main__":
    main()
