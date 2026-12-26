"""Compile a local-only fixture with the installed input class and decoder, never its sources on disk."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

from rua.evaluation.record import revision, run_dir

ROOT = Path(__file__).resolve().parents[2]


def read(path, pin):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != pin:
        raise ValueError(path.name)
    return raw.decode()


def fixture(ws):
    p = ws / "src/ctrl/rl_sar/src/rl_sar/library/core/rl_sdk"
    header = read(
        p / "rl_sdk.hpp", "b6a73f2b14c151ac612cfa26e97891aab9fe6514ff5e502b47a8e39eaa433f16"
    )
    cpp = read(p / "rl_sdk.cpp", "f0109bd5a812fdac3b3b7befa180c6cfac8370cfab93afeb5b83dec576c190e0")
    return (
        "#include <string>\n"
        + header[header.index("namespace Input") : header.index("struct YamlParams")]
        + """
    struct RL {Control control; bool PressKeyChar(int); void InjectKey(const std::string&);};
    """
        + cpp[cpp.index("bool RL::PressKeyChar") : cpp.index("void RL::KeyboardInterface")]
    )


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("ws", type=Path)
    a.add_argument("--tsan", action="store_true")
    args = a.parse_args()
    out = run_dir(ROOT / "outputs/E003-R3", "fixture")
    print(out.name, flush=True)
    test = ROOT / "tests/native"
    source = fixture(args.ws) + (test / "handoff.cpp").read_text()
    source = source.replace(
        '#include "mailbox.hpp"', (ROOT / "scripts/native/mailbox.hpp").read_text()
    )
    info = dict(
        **revision(),
        tsan=args.tsan,
        fixture_sha=hashlib.sha256(source.encode()).hexdigest(),
        seed=30517,
    )
    (out / "manifest.json").write_text(json.dumps(info))
    exe = out / "check"
    flags = ["-fsanitize=thread", "-g", "-no-pie"] if args.tsan else ["-O2"]
    with (out / "log.txt").open("x") as log:
        subprocess.run(
            [
                "c++",
                "-std=c++20",
                "-pthread",
                *flags,
                "-I",
                str(ROOT / "scripts/native"),
                "-x",
                "c++",
                "-",
                "-o",
                str(exe),
            ],
            input=source,
            text=True,
            check=True,
            stderr=log,
        )
        result = subprocess.run([exe], capture_output=True, text=True, timeout=60)
        log.write(result.stderr)
        (out / "result.txt").write_text(result.stdout)
        print(result.stdout, result.stderr[:300])
        result.check_returncode()
