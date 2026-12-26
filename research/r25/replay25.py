"""Recompute scores and mechanical predictions in a temporary directory. No native entry."""

import os
import shutil
import tempfile
from pathlib import Path

import assess
import equilibrium
import geometry
import history


def check(root, prior):
    data = root / "c06"
    with tempfile.TemporaryDirectory() as work:
        out = Path(work)
        count = 0
        for f in sorted(root.glob("c*/??/physical.csv")):
            slot = f.parent
            dest = out / slot.name
            assess.assess(slot.parent, slot.name, replay=dest)
            for name in ["physical.csv", "score.json"]:
                assert (dest / name).read_bytes() == (slot / name).read_bytes(), (slot, name)
            count += 1
        assert count == 5
        geometry.main(root, out, prior)
        # equilibrium resolves the case files relative to its output.
        for f in sorted(root.glob("c??")):
            (out / f.name).symlink_to(f.resolve(), target_is_directory=True)
        diag = out / "numeric"
        diag.mkdir()
        for k in ["geometry.json", "historical_inputs.json"]:
            shutil.copyfile(data / k, diag / k)
        equilibrium.main(diag)
        history.test_history(diag)
        for k in [
            "Ledger.csv",
            "geometry.json",
            "binding.json",
            "equilibrium.json",
            "history.json",
        ]:
            assert (data / k).read_bytes() == (
                (out if (out / k).exists() else diag) / k
            ).read_bytes(), k
        print(
            "Identical: five frame traces and scores, ledger, geometry, binding, equilibrium, archival test"
        )


if __name__ == "__main__":
    check(Path(os.environ["O"]).parent, Path(os.environ["Q"]))
