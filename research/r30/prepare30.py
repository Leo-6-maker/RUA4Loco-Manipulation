"""Recheck sealed inputs for the existing natural, uncommanded standing route."""

import json
import os
from pathlib import Path

from branches import check, digest
from prepare28 import main as prepare
from prepare28 import sha


def lineage():
    check()
    o, prior, last = [Path(os.environ[k]) for k in ("O", "P28", "P29")]
    assert (
        digest(last.parent / "SHA256SUMS")
        == "d025584ebe5a4853158ab74ec022f1d2a0442422dd48de0d96e34315434273b8"
    )
    assert (
        digest(prior.parent / "SHA256SUMS")
        == json.loads((last / "identity.json").read_text())["previous_seal"]
    )
    assert (
        digest(Path(os.environ["B"]).parent / "SHA256SUMS")
        == json.loads((prior / "identity.json").read_text())["previous_seal"]
    )
    assert (o / "baseline.log").read_text().splitlines()[1] == "3567 SHA256SUMS"
    assert (o / "r28_check.log").read_text() == "3615 SHA256SUMS\n"
    assert json.loads((prior / "A1/score.json").read_text())["qualified"]
    return o


if __name__ == "__main__":
    o = lineage()
    prepare(o)
    p = o / "observer/online25.py"
    assert sha(p) == sha(Path(os.environ["P28"]) / "observer/online25.py")
    p.write_text(p.read_text().replace("SYS0-R28", "SYS0-R30"))
    f = p.with_name("pin.json")
    pin = json.loads(f.read_text())
    pin[p.name] = sha(p)
    f.write_text(json.dumps(pin, indent=2))
    target = Path(os.environ["T"]) / "identity"
    with target.open("x") as f:
        json.dump(
            dict(
                boot=Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                ns=os.readlink("/proc/self/ns/time"),
            ),
            f,
        )
