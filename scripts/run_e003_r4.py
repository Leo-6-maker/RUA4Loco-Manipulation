"""Offline-only entry point. Keep technical errors and slot IDs in every attempt."""

import json
import platform
import sys
import traceback

from r4_custody import IDS, OUT, R3, ROOT, need, read, sha
from r4_replay import calibrate, extract, nominal

from rua.evaluation.record import revision, run_dir, write_json


def main(stage):
    out = run_dir(OUT, stage)
    print(out, flush=True)
    rev = revision()
    config = read(ROOT / "configs/experiments/E003-R4.json")
    for name, h in config["files"].items():
        need(sha(R3 / name) == h, name)
    write_json(
        out / "meta.json",
        dict(
            **rev,
            seed=None,
            python=platform.python_version(),
            config=config,
            code={
                str(p.relative_to(ROOT)): sha(p)
                for pat in (
                    "scripts/*r4*.py",
                    "src/rua/evaluation/rr.py",
                    "src/rua/harness/reference.py",
                    "tests/**/*r4*.py",
                    "docs/protocols/E003_R4.md",
                    "uv.lock",
                )
                for p in ROOT.glob(pat)
            },
        ),
    )
    errors = []
    for key in IDS:
        d = out / key
        d.mkdir()
        try:
            x = extract(key)
            write_json(d / "snapshot.json", x)
            m0, check = calibrate(x)
            write_json(d / "M0.json", m0)
            past, repro = nominal(x)
            write_json(d / "R3-B.json", past)
            result = dict(m0=check, nominal=repro, m0_gap=x["history"]["m0_gap"])
            write_json(d / "P0.json", result)
            print(key, json.dumps(result), flush=True)
        except Exception:
            errors.append(key)
            (d / "error.txt").write_text(traceback.format_exc())
            traceback.print_exc()
    need(not errors, errors)


if __name__ == "__main__":
    (stage,) = sys.argv[1:]
    need(stage == "preflight-v2", stage)
    main(stage)
