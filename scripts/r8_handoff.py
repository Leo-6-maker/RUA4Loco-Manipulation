"""Freeze the offline-only public adapter and inert receiver before pairing."""

from pathlib import Path

from r8_campaign import AUTH, ROOT, read, require, save, sha, stage

from rua.harness.handoff import EDGES, INERT, VERSION

FILES = [
    "src/rua/harness/" + f + ".py"
    for f in ("handoff", "handoff_effect", "finger", "evidence", "runtime")
] + [
    "src/rua/evaluation/handoff_fixture.py",
    "tests/unit/test_r8_handoff.py",
    "scripts/r7_physics.py",
    "scripts/r8_history.py",
    "scripts/r8_handoff.py",
    "configs/experiments/SYS0_R8.json",
]


def freeze():
    path = ROOT / "B0/contract.json"
    with stage("H0", ["B0"], sha(path)) as (out, res):
        card = read(path)
        require(
            VERSION == card["schema"] and not card["native"]["actual_dispatch_allowed"],
            "offline only",
        )
        tests = ROOT / "tests/unit-03.log"
        require("35 passed" in tests.read_text(), "unit gate")
        save(
            out / "contract.json",
            dict(
                card=card,
                provider=INERT,
                revision=VERSION,
                edges=[[a, b, c, d] for (a, b), (c, d) in EDGES.items()],
                lock={f: sha(Path(f)) for f in FILES},
                tests=sha(tests),
                cases=sha(AUTH / "SYS0_R8_CASES.json"),
                wiring=[
                    "STEP close -> reopen",
                    "MACRO stance -> fingers",
                    "MACRO fingers -> observe",
                ],
                causal=[
                    "valid",
                    "spike",
                    "echo",
                    "gap",
                    "protection",
                    "unknown",
                    "persistent alias",
                    "stale A",
                    "stale B",
                    "stale again",
                ],
                primary="Actual external calls matched to consumed permits. No actuation.",
                second_channel="NOT_OBSERVABLE",
                any_native=False,
            ),
        )
        res.append(
            "Inert contract frozen. 35 checks, three external edges, no internal permission."
        )


if __name__ == "__main__":
    freeze()
