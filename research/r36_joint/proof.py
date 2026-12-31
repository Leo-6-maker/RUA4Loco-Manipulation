"""Reconstruct eight public Q groups from actual E projections and local originals.

This module has no physical entry point. Its verifier consumes data only from Q.
"""

import csv
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

from research.r35b.b2.intake import digest, load, require, same, sha
from research.r36b.allocation import ROOT, allocations
from research.r36b.g1 import archives
from research.r36b.history import B4, G3
from research.r36b.runtime import fingerprint
from scripts import r36_j1_gate as gate

from . import host, lock, recount

R = lock.REPORT
T = "tests/r36_joint/"
G = ROOT / "reports/r36b/g1"
EXPECTED = [[2629, 3], [2055, 3], [2307, 3], [2740, 4], [3000, 4]]


def encode(obj):
    return (json.dumps(obj, sort_keys=True, allow_nan=False, indent=2) + "\n").encode()


def raw_dir(e):
    require(re.fullmatch("[0-9a-f]{40}", e), "execution id")
    path = Path.home() / ".local/state/rua/r36-j1-evidence" / e
    require(path == path.resolve(), "linked proof")
    return path


def _recheck_history(audit, prefixes):
    home = Path.home()
    a3 = home / "rua-outputs/r35a/a3_v1_20261226/runs"
    for row in audit["a3"]["cells"]:
        require(row["g1_caller_received"] is None, "misattributed caller")
        for name, h in row["hashes"].items():
            require(digest(a3 / row["run_id"] / name) == h, "A3 source changed")
    for row in audit["b"]["cells"]:
        rid = row["summary"]["run_id"]
        is_b4 = rid.startswith("b4_")
        base = host.HOME / "r35b" / ("run-b43-xAYlNrA7" if is_b4 else "g3-ce7f2a28-run")
        ledger, checked = archives._sealed(base, B4 if is_b4 else G3, rid)
        require(
            ledger["seal"] == row["seal"]
            and digest(checked) == row["checked"]
            and all(digest(base / rid / k) == h for k, h in row["sources"].items())
            and row["summary"]["g1_caller_received"] is None,
            "old evidence",
        )
    for row in prefixes:
        path = host.HISTORY / "confirm34_deployable" / row["run_id"]
        require(all(digest(path / k) == h for k, h in row["raw_sha256"].items()), "prefix changed")


def _parity(fx, matrix):
    require(
        fx["matches"] == {"B1": 5, "H1": 5, "H2_full": 5}
        and fx["a_commit"] == gate.A
        and fx["inputs_sha256"] == digest(ROOT / "reports/r36a/g1/inputs.json")
        and fx["expected_sha256"] == digest(ROOT / "reports/r36a/g1/expected.json"),
        "wrong FX",
    )
    rows = []
    for c in fx["cases"]:
        require(not any(c["differences"].values()), "FX mismatch")
        for kind, path in c["traces"].items():
            first = path[-1]["step"]
            require(
                first["packet_12d"][0] != 0
                and all(not x["step"]["packet_12d"][0] for x in path[:-1]),
                "first packet",
            )
            if kind != "H2_full":
                require(all(x["frozen_equal"] is True for x in path), "baseline drift")
            rows.append(
                dict(
                    case=c["fixture_id"],
                    policy=kind,
                    ticks=len(path),
                    first=first,
                    sequence=fingerprint(path),
                )
            )
    require(
        [
            [r["first"]["tick"], r["first"]["packet_12d"][0]]
            for r in rows
            if r["policy"] == "H2_full"
        ]
        == EXPECTED,
        "wrong H2 command",
    )
    design = allocations()
    grouped = {}
    for original, row in zip(design, matrix["cells"], strict=True):
        require(
            row["assignment"] == fingerprint(original)
            and original["script_sha256"] == row["script"]
            and original["order"] == row["order"]
            and row["arm"] == original["arm"],
            "allocation drift",
        )
        grouped.setdefault(row["block"], {})[row["arm"]] = row
    pairs = []
    for block, arms in grouped.items():
        require(set(arms) == {"S", "00", "10", "01", "11"}, "arm")
        for a, b in (("00", "01"), ("10", "11")):
            x, y = arms[a], arms[b]
            require(
                x["policy"] == y["policy"]
                and x["scheduler"] == "R0"
                and y["scheduler"] == "R1"
                and x["noise"] == y["noise"],
                "unmatched pair",
            )
            for scenario in ("placement", "race"):
                require(
                    all(
                        x[scenario][k] == y[scenario][k]
                        for k in ("ticks", "visible", "proposals", "options")
                    ),
                    "prefix drift",
                )
            require(
                x["race"]["writer_veto"] is None and y["race"]["writer_veto"] == "arm_busy", "veto"
            )
            pairs.append([block, a, b, x["placement"]["proposals"], x["race"]["proposals"]])
    strata = Counter((x["stratum"], x["delay_ms"]) for x in design)
    require(
        len(grouped) == 32
        and len(pairs) == matrix["matching_pairs"] == 64
        and len(strata) == 4
        and set(strata.values()) == {40}
        and matrix["fixture"] is False
        and matrix["physical_starts"] == 0,
        "matrix",
    )
    return dict(
        fx=rows, arms=matrix["arms"], pairs=pairs, strata=sorted([*k, v] for k, v in strata.items())
    )


def _independent(data, e, prefixes, *, replay):
    require(
        data["group"] == "independent" and data["execution_sha"] == e and data["pass"] is True,
        "independent E",
    )
    (row,) = data["records"]
    require(
        row["actor"] == "joint_readonly"
        and row["new_starts"] == 0
        and row["script_sha256"] == digest(ROOT / T / "offline_independent.py")
        and row["a_sha"] == gate.A
        and row["snapshot"] == "full archive byte verification"
        and row["expected"]["fx"] == EXPECTED
        and len(row["fx"]) == 5
        and len(row["busy"]) >= 2
        and len(row["geometry"]) == 7
        and row["missing"] == [None, 32, 0, True]
        and row["retired"]["old"][0] < row["retired"]["new"][0]
        and row["F4"][1][-1][0] == 2
        and len(row["history"]) >= 1,
        "independent coverage",
    )
    x = prefixes[0]
    (y,) = [p for p in row["history"] if p["id"] == x["run_id"]]
    require(
        y["matches_before"] == x["first_tick"]
        and y["h1"] == x["H1"]["packet"]
        and y["h2"] == x["H2"]["packet"],
        "independent disagreement",
    )
    if replay:
        raw = subprocess.check_output(
            [
                sys.executable,
                "-I",
                "-B",
                T + "offline_independent.py",
                "--history-root",
                host.HISTORY,
            ],
            timeout=60,
        )
        again = gate._read(raw)
        require(again["records"][0]["command"] in row["command"], "review provenance")
        again["records"][0]["command"] = row["command"]
        require(same(again, data), "independent recomputation")
    return data


def _logproof(folder, e):
    from .collect import A_COMMAND, SCRIPTS

    jobs = load(folder / "jobs.json")
    commands = {"a.log": A_COMMAND, **SCRIPTS}
    require(
        jobs["execution_sha"] == e and jobs["lock"] == digest(host.EXEC), "jobs for another build"
    )
    records = {}
    for name, item in jobs["results"].items():
        path = folder / name
        require(
            path.parent == folder
            and not path.is_symlink()
            and digest(path) == item["sha256"]
            and item["exit"] == 0,
            "failed or changed result " + name,
        )
        require(
            commands[name] == item["command"]
            and digest(folder / (name + ".stderr")) == item["stderr_sha256"],
            "command log identity",
        )
        records[name] = item
    required = {
        "a.log",
        "all.log",
        "ledger.log",
        "ruff.log",
        "format.log",
        "sync.log",
        "headless.log",
        "e001.log",
        "matrix.json",
        "fx.json",
        "stress.json",
        "terminals.csv",
        "history.json",
        "prefixes.json",
        "sdk.json",
        "portable.json",
        "island.json",
        "allocation.log",
        "negative.log",
    }
    require(set(records) == required, "incomplete command set")
    tests = {}
    for name in ("a.log", "all.log", "negative.log"):
        text = (folder / name).read_text()
        matches = re.findall(r"(\d+) passed", text)
        require(matches and not re.search(r"\d+ (?:failed|errors?)", text), "failed tests")
        tests[name] = dict(
            passed=int(matches[-1]),
            skips=[s for s in text.splitlines() if s.startswith("SKIPPED [")],
        )
    require(
        tests["a.log"]["passed"] == 24
        and tests["all.log"]["passed"] >= 1600
        and tests["negative.log"]["passed"] > 0,
        "test coverage",
    )
    for name, expected in [
        ("ledger.log", "404 records match"),
        ("ruff.log", "All checks passed"),
        ("format.log", "already formatted"),
        ("allocation.log", "160 assignments"),
    ]:
        require(expected in (folder / name).read_text(), "bad check " + name)
    return dict(
        commands=records,
        tests=tests,
        host=jobs["host"],
        ci_at_e=jobs["ci"],
        scope="E CPU and isolated SDK only; zero Go2 starts",
    )


def _fixed(folder, name, base=R):
    source = base / name
    require((folder / name).read_bytes() == source.read_bytes(), "projection mismatch " + name)
    return dict(
        path=str(source.relative_to(ROOT)), sha256=digest(source), match="regenerated byte for byte"
    )


def reconstruct(e, *, replay=True):
    folder = raw_dir(e)
    g = host.permit()
    logs = _logproof(folder, e)
    fixed = {
        k: _fixed(folder, k) for k in ("fx.json", "matrix.json", "stress.json", "prefixes.json")
    }
    terminal = _fixed(folder, "terminals.csv", G)
    cases = list(csv.DictReader((folder / "terminals.csv").read_text().splitlines()))
    require(
        len(set(c["case"] for c in cases)) == len(cases) >= 22
        and all(c["assigned"] == "32" for c in cases),
        "terminal denominator",
    )
    parity = _parity(load(folder / "fx.json"), load(folder / "matrix.json"))
    pri = load(folder / "sdk.json")
    xr = recount.pair(pri, load(folder / "portable.json"))
    require(
        not xr["sequence_changes"] and all(row["ulp"] <= 1 for row in xr["differences"]),
        "SDK kernel drift",
    )
    island = load(folder / "island.json")
    require(
        island["replay"]
        and island["isolation"]
        and island["pid_one"]
        and island["physical_starts"] == 0
        and island["lock"] == digest(lock.LOCK),
        "island",
    )
    audit = load(folder / "history.json")
    prefixes = load(folder / "prefixes.json")
    _recheck_history(audit, prefixes)
    require(
        audit["a3"]["endpoint_flips"] == 0
        and audit["manifests"]["a_manifest"] == g["a_manifest_sha256"]
        and [audit["manifests"]["verified"][s]["files"] for s in (gate.A, gate.B)] == [15, 44],
        "history",
    )
    actual = [
        {
            k: r[k]
            for k in (
                "run_id",
                "first_tick",
                "checked_events_inclusive",
                "H1",
                "H2",
                "raw_sha256",
                "alternative_outcome",
            )
        }
        for r in prefixes
        if r["alternative_outcome"] is None and r["H1"]["packet"] != r["H2"]["packet"]
    ]
    independent = _independent(load(folder / "independent.json"), e, prefixes, replay=replay)
    counts = dict(
        baseline_cases=sum(r["policy"] != "H2_full" for r in parity["fx"]),
        real_h2_fx=sum(r["policy"] == "H2_full" for r in parity["fx"]),
        cpu_cells=sum(parity["arms"].values()),
        prefix_pairs=len(parity["pairs"]),
        xr_loopbacks=xr["primary"]["sessions"],
        terminal_cases=len(cases),
        a3_readonly=len(audit["a3"]["cells"]),
        b_history=len(audit["b"]["cells"]),
        reachable_action_changes=len(actual),
    )

    def job(k):
        return logs["commands"][k]

    checks = dict(
        sources=[
            dict(
                run=job("history.json"),
                expected="8 archived A3 and 13 B, no endpoint flip, no new receipt attribution",
                actual=audit,
            ),
            lock.sources(),
        ],
        parity=[
            dict(
                expected=EXPECTED,
                actual=parity,
                projections=[fixed["fx.json"], fixed["matrix.json"]],
                runs=[job("fx.json"), job("matrix.json")],
            )
        ],
        h2=[
            dict(
                expected="first changed packet or tick; stop at divergence",
                run=job("prefixes.json"),
                projection=fixed["prefixes.json"],
                actual=actual,
            ),
            dict(
                projection=fixed["stress.json"],
                run=job("stress.json"),
                sdk_choices=xr["primary"]["choices"],
            ),
        ],
        xr=[
            dict(
                expected="35 isolated SDK sessions per kernel; all trajectories replayed against own clock",
                runs=[job("sdk.json"), job("portable.json")],
                actual=xr,
                session_index=[
                    dict(
                        scenario=x["scenario"],
                        arm=x["arm"],
                        delay_ms=x["delay_ms"],
                        sink=x["sink"],
                        proposals=fingerprint(x["proposals"]),
                        frames=fingerprint(x["feedback"]),
                        audit=fingerprint(x),
                    )
                    for x in pri["sessions"]
                ],
            )
        ],
        blind=[
            dict(
                expected="anonymous physical endpoint before settlement; explicit NA",
                actual=cases,
                projection=terminal,
                run=job("terminals.csv"),
            )
        ],
        controls=[
            dict(
                expected="frozen stack; 25/100 ms, 4198-4201, F4, 45 busy, 210 configured and 209 expected, close boundary",
                environment=digest(lock.B_ENV),
                stress=fixed["stress.json"],
                run=job("negative.log"),
                slip=[r["slip"] for r in audit["a3"]["cells"]],
                dependencies=load(host.EXEC)["dependencies"],
                frozen=load(lock.B_ENV)["frozen"],
            )
        ],
        host=[
            logs,
            dict(
                expected="temporary proof only, PID 1, isolated real SDK, no plant", actual=island
            ),
        ],
    )
    docs = {
        k: encode(dict(group=k, execution_sha=e, records=v, **{"pass": True}))
        for k, v in checks.items()
    }
    docs["independent"] = encode(independent)
    identity = dict(
        grant_id=g["grant_id"],
        authorization_sha=host.MAIN,
        permit_sha256=gate.DIGEST,
        execution_sha=e,
        lock_sha256=digest(host.EXEC),
        selector_sha256=digest(R / "selector.json"),
        pilot_sha256=g["pilot_sha256"],
        a_sha=gate.A,
        b_sha=gate.B,
    )
    binding = dict(identity, metrics=counts, evidence={k: sha(raw) for k, raw in docs.items()})
    gate._facts(g, binding, identity, docs)
    docs["binding"] = encode(binding)
    require(
        not any(os.fsencode(Path.home()) in data or b"/mnt/" in data for data in docs.values()),
        "private path",
    )
    return docs


def verify(binding, q):
    docs = reconstruct(binding["execution_sha"])
    names = gate._text(
        "diff", "--name-only", "--no-renames", binding["execution_sha"], q
    ).splitlines()
    require(set(names) == {gate.PREFIX + name + ".json" for name in docs}, "unexpected Q contents")
    for name, raw in docs.items():
        require(
            raw == gate._blob(q, gate.PREFIX + name + ".json"),
            "evidence does not reproduce " + name,
        )
    require(same(gate._read(docs["binding"]), binding), "live callback binding")
    return {k: sha(v) for k, v in docs.items()}
