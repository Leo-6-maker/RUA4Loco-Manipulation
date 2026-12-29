"""Offline regression checks for the R37 allocation and planning arithmetic."""

import importlib.util
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/check_r37_plan.py"
SPEC = importlib.util.spec_from_file_location("r37_design", SCRIPT)
design = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(design)


class DesignTests(unittest.TestCase):
    def test_r37_plan(self):
        grant, blocks = design.verify()
        assert len(blocks["D"]) == 8 and len(blocks["V"]) == 24
        assert sum(len(v) * 4 for v in blocks.values()) == grant["total_cell_cap"] == 128
        assert grant["session"]["max_elapsed_s"] == 12 * 3600
        assert grant["session"]["plant_exit_by_s"] - design.required_seconds("V") == 30300
        assert design.required_seconds("D", 90) == 3180
        for phase, seconds in (("V", 74), ("D", True), ("J1", 75), ("V", 75.5)):
            with self.assertRaises(ValueError):
                design.required_seconds(phase, seconds)

    def test_reject_reordered_plan(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        tmp_path = Path(temp.name)
        grant, _ = design.verify()
        old = "reports/audit_r36/PILOT32.csv"
        if not (design.ROOT / old).exists():
            old = "reports/r36b/inputs/PILOT32.csv"
        files = [old, "reports/audit_r37/CONDITIONAL.json", grant["phases"][0]["path"]]
        for filename in files:
            path = tmp_path / filename
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((design.ROOT / filename).read_bytes())
        rows = path.read_bytes().splitlines(keepends=True)
        rows[1], rows[2] = rows[2], rows[1]
        path.write_bytes(b"".join(rows))
        with self.assertRaisesRegex(ValueError, "DEV8"):
            design.verify(tmp_path)
