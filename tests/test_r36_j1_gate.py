"""Offline checks. No host lock, experiment, networking or consumption."""

import hashlib
import importlib.util
import json
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("night_gate", ROOT / "scripts/r36_j1_gate.py")
gate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gate)
RAW = (ROOT / gate.PERMIT).read_bytes()


class TestConditional(unittest.TestCase):
    def setUp(self):
        self.g = gate._policy(RAW)
        self.ident = {"execution_sha": "e" * 40, "lock_sha256": "a" * 64}
        self.bundles = {
            k: json.dumps(
                {"group": k, "execution_sha": "e" * 40, "pass": True, "records": ["test"]}
            ).encode()
            for k in self.g["evidence_groups"]
        }
        self.row = dict(
            self.ident,
            evidence={k: gate._sha(v) for k, v in self.bundles.items()},
            metrics=self.g["minimums"].copy(),
        )

    def test_policy(self):
        self.assertEqual(self.g["count"], 160)
        self.assertEqual(self.g["a_source"], gate.A)
        self.assertEqual(self.g["b_base"], gate.B)
        self.assertEqual(self.g["robot_starts"], 0)
        self.assertEqual(self.g["reruns"], 0)
        matrix = (ROOT / self.g["pilot"]).read_bytes()
        self.assertEqual(hashlib.sha256(matrix).hexdigest(), self.g["pilot_sha256"])
        with self.assertRaises(ValueError):
            gate._policy(RAW + b" ")
        with self.assertRaises(ValueError):
            gate._read(b'{"a":0,"a":1}')

    def test_time(self):
        start = datetime.fromisoformat(self.g["deadline"]["latest_batch_start"])
        last = datetime.fromisoformat(self.g["deadline"]["last_new_cell_before"])
        gate._clock(self.g, start, first=True)
        gate._clock(self.g, start + timedelta(seconds=1), first=False)
        with self.assertRaises(ValueError):
            gate._clock(self.g, start + timedelta(microseconds=1), first=True)
        with self.assertRaises(ValueError):
            gate._clock(self.g, last, first=False)

    def test_binding(self):
        gate._facts(self.g, self.row, self.ident, self.bundles)
        for key in self.ident:
            with self.assertRaises(ValueError):
                gate._facts(self.g, {**self.row, key: None}, self.ident, self.bundles)
        for key in self.row["metrics"]:
            bad = dict(self.row["metrics"])
            bad[key] -= 1
            with self.assertRaises(ValueError):
                gate._facts(self.g, dict(self.row, metrics=bad), self.ident, self.bundles)
        for key in self.bundles:
            with self.assertRaises(ValueError):
                gate._facts(self.g, self.row, self.ident, {**self.bundles, key: b"{}"})

    def test_remote_must_match(self):
        refs = "a refs/heads/main\nb refs/heads/integration/r36-joint"
        with patch.object(gate, "_text", return_value=refs):
            gate._remote("a", "b")
            with self.assertRaises(ValueError):
                gate._remote("a", "c")
            with self.assertRaises(ValueError):
                gate._remote("c", "b")
