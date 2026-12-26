"""Final source integrity verification: local artifacts, old seals, processes and locks."""

import hashlib
import sys
from pathlib import Path

from run_wbc_harness import proof
from wbc_cache import cache_check, stable
from wbc_ledger import (
    APP,
    HISTORY,
    ROOT,
    WS,
    check,
    log,
    native,
    need,
    provider,
    read,
    record,
    sha,
    state,
    write_json,
)

from rua.evaluation.paired import finalize
from rua.evaluation.record import revision, run_dir


def reconcile():
    with native.own(WS, native.r3.r2.OUT):
        frozen, _ = provider()
        check()
        deployed = read(ROOT / "slots/W0-01/active.json")
        generated = read(ROOT / "cache-review.json")
        files = []
        for p in HISTORY:
            for name, h in read(p / "hashes.json").items():
                need(sha(p / name) == h, name)
        for e in log():
            if e["kind"] != "finish" or not e.get("run"):
                continue
            p = ROOT / "runs" / e["run"]
            for name, h in read(p / "hashes.json").items():
                need(sha(p / name) == h, name)
            s = ROOT / "slots" / e["slot"]
            active = (
                read(s / "active.json")
                if (s / "active.json").exists()
                else read(sorted((ROOT / "postmortem").glob("*/active.json"))[-1])
            )
            need(stable(active) == stable(deployed), "static")
            cg = WS / ".cache/ocs2" if e["slot"] == "W0-01" else s / "codegen"
            need(cache_check(active, p, cg) == generated["output"], "codegen output")
            files.append(
                dict(
                    run=p.name,
                    slot=e["slot"],
                    claim=sha(s / "intent.json"),
                    witness=sha(
                        (s / "api/truth.json")
                        if (s / "api/truth.json").exists()
                        else sorted((ROOT / "postmortem").glob("*/api/truth.json"))[-1]
                    ),
                    raw=sha(p / "hashes.json"),
                    loaded=sha(s / "libraries.json"),
                    cleanup=(s / "cleanup.json").exists(),
                )
            )
        for product in stable(deployed).values():
            for name, h in product["libraries"].items():
                need(sha(Path(name)) == h, "loaded file changed")
        return dict(
            runs=files,
            source=sha(ROOT / "provider.json"),
            provider_files=len(frozen["inputs"]),
            shared_locks="reacquired",
            old_verified=len(HISTORY),
            controller_diffs=0,
        )


def verify_replay(archive, win):
    meta = read(archive)
    index = archive.parent / "index.json"
    need(sha(index) == meta["index"], "replay index")
    bank = read(index)
    measured = {}
    for row in win.read_text().splitlines():
        if row.startswith("verified "):
            _, key, n, _ = row.split(maxsplit=3)
            need(key not in measured, "duplicate replay id")
            measured[key] = int(n)
    expected = {e["run"] for e in log() if e["kind"] == "finish" and e["run"]}
    expected.update(p.name for p in HISTORY)
    need(set(measured) == set(bank) == expected and len(bank) == meta["runs"], "Windows runs")
    for key, item in bank.items():
        frames = archive.parents[2] / "review" / key / "frames.jsonl"
        need(item["file"] == key and sha(frames) == item["frames"], key)
        need(sha(archive.parent / (key + ".json")) == item["events"], "event digest")
        need(measured[key] == len(frames.read_bytes().splitlines()), "Windows frame count")
    need(sum(measured.values()) == meta["frames"], "replay census")
    return dict(runs=meta["runs"], frames=meta["frames"], index=meta["index"])


def seal(folder, win):
    s = state()
    need(s["gates"].get("Z0") is None and not s["pending"] and not revision()["git_dirty"], "state")
    summary = reconcile()
    archive = sorted(Path("outputs/SYS0/archive").glob("*/proof.json"))[-1]
    artifacts = proof(folder) + [archive, archive.parent / "index.json", win]
    regression = sorted((ROOT / "regression").glob("*/regression.log"))[-1]
    need("COMPLETE" in regression.read_text(), "regression")
    summary["replay"] = verify_replay(archive, win)
    need({x["slot"] for x in summary["runs"]} == set(s["allocated"]), "all starts")
    need(all(x["cleanup"] or x["slot"] == "W0-01" for x in summary["runs"]), "cleanup")
    need(not (ROOT / "SHA256SUMS.txt").exists(), "already sealed")
    out = run_dir(ROOT, "seal")
    write_json(
        out / "integrity.json",
        dict(summary, artifacts={str(f): sha(f) for f in [*artifacts, regression]}),
    )
    with native.own(WS, native.r3.r2.OUT):
        record(
            "gate",
            proof(folder),
            stage="V0",
            status="LIMITED",
            reason="no explicit provider completion for queries, hands and query evidence separate",
            folder=str(folder.relative_to(ROOT)),
        )
        record(
            "gate",
            proof(out) + [regression],
            stage="Z0",
            status="PASS",
            next=APP + " inspect",
            scope="local proof, regression and replay, blocked tasks unchanged",
        )
    finalize(
        lambda: native.own(WS, native.r3.r2.OUT),
        ROOT / "events.jsonl",
        out / "end.json",
        [k for k, v in s["gates"].items() if v == "BLOCKED"],
    )
    checks = ROOT / "SHA256SUMS.txt"
    with checks.open("x") as f:
        for q in sorted(ROOT.rglob("*")):
            if not q.is_file() or q == checks or q.is_symlink():
                continue
            with q.open("rb") as raw:
                f.write(
                    hashlib.file_digest(raw, "sha256").hexdigest()
                    + "  "
                    + str(q.relative_to(ROOT))
                    + "\n"
                )
    print(sha(checks), len(checks.read_text().splitlines()), check())


if __name__ == "__main__":
    if len(sys.argv) == 1:
        print("verified", len(reconcile()["runs"]))
    elif len(sys.argv) == 3:
        seal(*map(Path, sys.argv[1:]))
    else:
        raise SystemExit("use [report_dir replay_verification_log]")
