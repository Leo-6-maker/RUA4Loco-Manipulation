"""Separate confirmation after observing c01_R. No changes to the primary trial."""

import random
import sys

from group31 import batch
from trials import digest, o, obj, save, setup, spec, verify, y


def design():
    rng = random.Random(3199)
    return [
        spec(f"e{i}", ph, sh, w, arm)
        for i, (ph, sh, w) in enumerate(
            [
                (1, -36, 392),
                (2, 34, 420),
                (3, -4, 490),
                (0, 18, 2180),
                (1, 24, 2320),
                (2, -32, 2430),
            ]
        )
        for arm in rng.sample("RKXT", 4)
    ]


def extended():
    s = (y / "controller.py").read_text()
    a = 'if strategy == "K" or'
    b = 'compensation(c["strategy"], err)'
    assert s.count(a) == s.count(b) == 1
    return s.replace(a, 'if strategy in ("K","X","T") or').replace(
        b,
        'FAR if c["strategy"]=="X" else (compensation("R", 0 if c["wait"]<2100 else 3) if c["strategy"]=="T" else compensation(c["strategy"],err))',
    )


if __name__ == "__main__":
    if len(sys.argv) > 1:
        save(y / "extension.json", design())
    else:
        verify()
        root = o / "extension"
        assert obj(y / "extension.json") == design()
        if not root.exists():
            setup(root)
            (root / "script27.py").write_text(extended())
            (root / "group31.py").write_bytes((y / "group31.py").read_bytes())
        assert (root / "script27.py").read_text() == extended() and digest(
            root / "group31.py"
        ) == digest(y / "group31.py")
        sys.path.insert(0, str(root))
        import launch

        rows = design()
        for i in range(6):
            prefix = f"new{i}"
            if not (root / prefix).exists():
                batch(launch, root, prefix, rows[i * 4 : i * 4 + 4])
