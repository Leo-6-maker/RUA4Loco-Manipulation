"""R43 counts have independent denominators, even after an interrupted pair."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/audit_r43_pairs.py"
SPEC = importlib.util.spec_from_file_location("audit_r43_pairs", SCRIPT)
audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit)

COMMON = dict(
    template="SL", block_id="C1", phase="2", shift="0", relative_rl_phase="2", vision_seed="7"
)
BLOCK = dict(COMMON, arm_1="R", arm_2="B", xr_added_ms="40")
BASE = dict(COMMON, stage="C", delay_ms="40", measured_exit42="1")
R = dict(BASE, arm="R", position="1", order="1", run_id="r", at42="1", full_acceptance="NA", J="NA")
B = dict(BASE, arm="B", position="2", order="2", run_id="b", at42="0", full_acceptance="0", J="0")


def test_known_delivery_unknown_receipt():
    result = audit.audit("C", [BLOCK], [R, B])["all"]
    assert result["at42"]["wins"] == 1
    assert result["J"]["known_pairs"] == 0
    assert result["J"]["net_bounds_all"] == [0, 1]
    assert audit.audit("C", [BLOCK], [R])["all"]["at42"]["net_bounds_all"] == [0, 1]
    assert audit.audit("C", [BLOCK], [])["all"]["J"]["net_bounds_all"] == [-1, 1]


def test_exact_discordance():
    pairs = [(0, 1)] * 17 + [(1, 0)] * 3 + [(1, 1)] * 22 + [(0, 0)] * 22
    assert audit.stats(pairs)["p_exact_known"] == pytest.approx(0.0025768280029296875)


@pytest.mark.parametrize("bad", [R, dict(B, vision_seed="1"), dict(B, J="1"), dict(B, run_id="r")])
def test_mismatch(bad):
    with pytest.raises(ValueError):
        audit.audit("C", [BLOCK], [R, bad])
