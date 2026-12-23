"""Only the R8 evidence and three previous recordings needed at the R9 boundary."""

from pathlib import Path

from r9_campaign import PREVIOUS as R8
from r9_campaign import (
    R6,
    ROOT,
    WS,
    anchor,
    previous,
    read,
    require,
    save,
    sha,
    stage,
)


def sources():
    seal = previous()
    selected = {
        k: h
        for k, h in seal.items()
        if k.startswith(
            (
                "D-",
                "X0",
                "X0a/",
                "B0/",
                "A0/",
                "H0/",
                "L0/checks",
                "L0/cases",
                "H1/paired_verdicts",
                "tests/research-commits",
            )
        )
        or k in ["state.json", "NEXT.md"]
    }
    for k, h in selected.items():
        require(sha(R8 / k) == h, k)
    require(
        not read(R8 / "state.json")["pending"]
        and "CLOSED_OFFLINE" in read(R8 / "state.json")["results"]["Z0"],
        "prior",
    )
    sums = {
        k: h
        for h, k in (
            line.split("  ", 1) for line in (R6 / "SHA256SUMS.txt").read_text().splitlines()
        )
    }
    refs = {}
    for v in read(R8 / "A0/provenance.json")["sources"]:
        if v["slot"] not in ("R0-06", "R0-08", "W0-02"):
            continue
        run = R6 / "runs" / v["run"]
        manifest = run / "hashes.json"
        require(sha(manifest) == v["sha256"], "R6 identity")
        files = read(manifest)
        paths = [
            manifest,
            R6 / "slots" / v["slot"] / "intent.json",
            R6 / "slots" / v["slot"] / "native.json",
            *run.glob("logs/20*/launch.log"),
        ]
        for name in [
            "manifest.json",
            "ros.jsonl",
            "exit.json",
            "loaded.json",
            "probe.log",
            "metrics.json",
            "wbc.log",
            "hand.map",
            "sim.bin",
        ]:
            require(sha(run / name) == files[name], name)
            paths.append(run / name)
        for p in paths:
            k = str(p.relative_to(R6))
            require(sha(p) == sums[k], k)
        refs[v["slot"]] = dict(
            run=v["run"],
            process=v["process"],
            provider=v["provider"],
            files={str(p.relative_to(R6)): sums[str(p.relative_to(R6))] for p in paths},
        )
    require(len(refs) == 3, "incomplete")
    review = [
        "README.md",
        "VALIDATION.md",
        "validation/wbc.log",
        "validation/smoke.json",
        "smoke_test.py",
        "run.sh",
        "run_tmux.sh",
        "local_mujoco/live.py",
    ]
    return dict(
        **anchor(),
        references=selected,
        archive=refs,
        installed={k: sha(WS / k) for k in review},
        slots=dict(native=12, isolated=8),
        versioned_documents={
            k: sha(Path(k))
            for k in (
                "reports/SYS0_R8/boundary.md",
                "reports/SYS0_R8/exit_diagnosis.md",
                "docs/protocols/E003_NATIVE.md",
            )
        },
    )


def folder(slot):
    return R6 / "runs" / read(ROOT / "A0/evidence_index.json")["archive"][slot]["run"]


if __name__ == "__main__":
    data = sources()
    with stage("A0") as (out, res):
        save(out / "evidence_index.json", data)
        res.append(
            f"Verified {len(data['references'])} R8 archive entries and three referenced R6 run identities"
        )
