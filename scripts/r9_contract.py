"""Freeze original thresholds and sites, including the potential denial return."""

import ast
from pathlib import Path

from r9_audit import folder
from r9_campaign import QUEUE, R6, ROOT, read, require, save, sha, stage
from r9_macro import boundary


def sites():
    def func(module, name):
        tree = ast.parse(Path("scripts/native/" + module + "_probe.py").read_text())
        return next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)

    def calls(f, expr):
        return sorted(
            n.lineno for n in ast.walk(f) if isinstance(n, ast.Call) and ast.unparse(n.func) == expr
        )

    driver = func("ros", "run")
    mark = func("r1", "mark")
    macro = func("sys0", "exercise")
    cancel = [
        n.lineno
        for n in ast.walk(driver)
        if isinstance(n, ast.Call) and ast.unparse(n) == "self.mark('E_cancel')"
    ]
    require(
        len(cancel) == 1
        and len(calls(mark, "self.exercise")) == 1
        and ast.unparse(mark).index("self.exercise()")
        < ast.unparse(mark).index("self.released = True"),
        "gate order",
    )
    require("self.mark('E_cancel')\n    self.key('2')" in ast.unparse(driver), "unconditional exit")
    require(
        not calls(func("ros", "close"), "self.exercise")
        and not calls(driver, "self.exercise")
        and len(calls(macro, "self.action")) == 1,
        "unexpected owner",
    )
    return dict(
        driver=driver.lineno,
        cancel=cancel[0],
        mark=mark.lineno,
        call=calls(mark, "self.exercise")[0],
        entry=macro.lineno,
        loop=calls(macro, "self.action")[0],
        guard=calls(macro, "self.guard"),
        close=func("ros", "close").lineno,
    )


def contract():
    cfg = read(Path("configs/experiments/SYS0.json"))
    original = read(folder("W0-02") / "manifest.json")
    role = read(R6 / "slots/W0-02/intent.json")
    e003 = read(Path("configs/experiments/E003.json"))
    r8 = read(ROOT / "A0/evidence_index.json")
    require(
        original["config"] == e003
        and original["sys0"]["stage"] == "fingers"
        and original["trial"] == "hold"
        and role["provider"] == r8["archive"]["W0-02"]["provider"],
        "registration",
    )
    provider = read(R6 / "provider.json")
    for f, h in (provider["probe"] | provider["build"]["headers"]).items():
        require(sha(Path(f)) == h, f)
    callsites = sites()
    return dict(
        schema=QUEUE["schema"],
        provider=role["provider"],
        identity=r8["provider"],
        macro="sys0_probe.Trial.exercise",
        sources=provider["probe"] | provider["build"]["headers"],
        external="r1_probe.Trial.mark E_cancel -> exercise",
        sites=callsites,
        level="MACRO",
        structural_boundary=boundary(),
        native_enabled=False,
        requires="X1 plus X2 and proof of no dispatch before Q0-A",
        scope="isolated, single batch, empty, exclusive, stand 0/1/3/5 then WBC B hold",
        safe_return="r1 mark, released, legacy E_cancel, key 2, HOLD, E_hold, end. Do not intercept close or exceptions.",
        feedback_s=original["protocol"]["feedback_s"],
        policy_s=original["protocol"]["policy_s"],
        fields=[
            "observed mode",
            "phase",
            "ages",
            "precheck",
            "empty hand telemetry",
            "support",
            "contact",
            "sequence",
            "ownership",
        ],
        receiver=cfg["receiver"],
        sequence_m=[0.040, 0.003, 0.040],
        opening_offset_m=0.001048,
        drive="two independent native finger slides",
        bench=cfg["bench"],
        limits=e003,
        max_gap_s=cfg["task"]["max_gap_s"],
        shadow_s=0.200,
        permit_s=0.050,
        decision_s=role["role"]["deadline"],
        total_wall_s=210,
        minimum_motion_per_finger_m=0.030,
        role="once before submit, no retry",
        primary="observed MACRO receipts under veto vs valid permit",
        score="unmodified provider + independent qpos/FK at all stages + all exits",
        scoring_files={
            f: sha(Path(f))
            for f in [
                "scripts/r7_physics.py",
                "scripts/r7_effect.py",
                "scripts/r9_macro.py",
                "src/rua/harness/handoff.py",
            ]
        },
        basis=[
            "configs/experiments/SYS0.json",
            "configs/experiments/E003.json",
            "docs/protocols/SYS0_R6_WBC.md",
            "docs/protocols/SYS0_R7.md",
            "R8 H0 inert permit",
        ],
        M1=["admit", "revoke", "expired", "stale-again", "race", "crash", "no-ack", "exit-attempt"],
        x1=dict(
            idle="reuse R8 D4, context only",
            one="D1-S",
            drain="D2-D",
            active="D2-A",
            topic="/r9_lab/measurement",
            hz=200,
            drain_s=0.3,
            stream_s=1.0,
            receiver="single thread, MpcObservation QoS 10",
            control=False,
        ),
    )


if __name__ == "__main__":
    card = contract()
    with stage("M0", ["A0"], card["provider"]) as (out, res):
        save(out / "contract.json", card)
        res.append("Identified MACRO dispatch after B at inherited E_cancel. No live admission.")
