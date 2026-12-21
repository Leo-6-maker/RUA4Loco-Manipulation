"""Checks on the public-sized R2 summaries, independent of local model assets."""

import csv
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

DATA = Path("reports/SYS0_R2")


def records(name):
    with (DATA / name).open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_home_selector(tmp_path):
    if not shutil.which("c++"):
        pytest.skip("Native compiler unavailable")
    exe = tmp_path / "window"
    subprocess.run(
        ["c++", "-std=c++17", "-I", "scripts/native", "tests/native/home_window.cpp", "-o", exe],
        check=True,
    )
    # At rest, position error produces +1.25 Nm only on the B gap row.
    text = "1 0 -0.05 0 25 0 -0.05000000074505806\n0 0 -0.05 0 25 1.25 0\n"
    proc = subprocess.run([exe], check=True, text=True, input=text, capture_output=True)
    np.testing.assert_allclose(
        np.fromstring(proc.stdout, sep=" ").reshape(2, 4),
        [[-0.05, 0, 0, 1.25], [0, 1.25, 0, 1.25]],
        atol=1e-6,
    )


def test_paired_blocks_do_not_include_pilots():
    all_runs = records("runs.csv")
    assert len(all_runs) == len({r["run"] for r in all_runs}) == 8
    confirm = [r for r in all_runs if r["stage"] == "confirm"]
    assert "".join(r["arm"] for r in confirm) == "ABBAAB"
    groups = [r for r in records("pairs.csv") if r["stage"] == "confirm"]
    assert len(groups) == 3
    assert [r["comparable"] for r in groups] == ["True", "False", "True"]
    for g in groups:
        a, b = sorted([r for r in confirm if r["pair"] == g["pair"]], key=lambda r: r["arm"])
        assert g["A"] == a["run"][-8:] and g["B"] == b["run"][-8:]
        for k in ("drop", "loss", "rms", "w500_drift", "post_drop"):
            assert float(g[k]) == pytest.approx(float(b[k]) - float(a[k]))


def test_signed_fk_and_torque_closure():
    for q in records("runs.csv"):
        assert float(q["nominal_z"]) + float(q["residual_z"]) == pytest.approx(float(q["actual_z"]))
        assert float(q["rms"]) >= np.linalg.norm([float(q[a]) for a in "xyz"]) - 1e-8
    for row in records("effort.csv"):
        assert float(row["request"]) == pytest.approx(
            sum(float(row[k]) for k in ("position", "velocity", "ff")), abs=1e-5
        )
    for row in records("forecast.csv"):
        for order in (("mount_first", "arm_second"), ("arm_first", "mount_second")):
            assert sum(float(row[k]) for k in order) == pytest.approx(float(row["preview_jump"]))


def test_cold_start_pairs_and_blocked_reach():
    facts = json.loads((DATA / "status.json").read_text())
    for arm in "AB":
        pairs = [r for r in records("F.csv") if r["arm"] == arm]
        assert len(pairs) == 3
        assert sum(r["status"] == "PASS" for r in pairs) == facts["F"][arm]
    assert facts["C"] == "BLOCKED" and not facts["online_C"] and not facts["promote"]
