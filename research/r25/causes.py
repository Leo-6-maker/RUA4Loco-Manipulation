"""A final pair with component diagnostics; no replacement samples, voting or retries."""

import json
import os
from pathlib import Path

from stage import change, digest


def version(o):
    f = o / "observer"
    p = f / "online25.py"
    s = change(p.read_text(), '("V1","V2")', '("W1","W2")').replace("SYS0-R25.4", "SYS0-R25.5")
    p.write_text(s)
    pin = f / "pin.json"
    records = json.loads(pin.read_text())
    records[p.name] = digest(p)
    pin.write_text(json.dumps(records, indent=2))


def detail(o):
    p = o / "observer/lease22.py"
    old = """    if not unbroken(fd) or not healthy(kernel) or generation!=proof['generation'] or start-current>3*10**9 or snap()['boot']!=ident.boot:raise ValueError('lost host clock')"""
    new = """    continuous=unbroken(fd)
    state=snap()
    flags=decide25(continuous,healthy(kernel),generation,proof['generation'],start-current,state['boot'],ident.boot)
    if not all(flags.values()):
     raise ValueError('lost host clock',flags,kernel,generation,proof['generation'],start,current,state,ident.boot)"""
    src = change(p.read_text(), old, new)
    src = change(
        src,
        "def past():",
        """def decide25(continuous,healthy_now,ids,reference,age,boot,expected):
 return dict(continuous=continuous,kernel=healthy_now,generation=ids==reference,age=age<=3000000000,boot=boot==expected)
def past():""",
    )
    p.write_text(src)
    import sys

    sys.path.insert(0, str(o / "observer"))
    import itertools

    from lease22 import decide25

    seen = 0
    for c, k, g, age, boot in itertools.product(
        (False, True),
        (False, True),
        ([], ["1", "2"], ["1", "1", "2"], ["1", "3"]),
        (0, 3000000000, 3000000001),
        ("a", "b"),
    ):
        old_ok = not (not c or not k or g != ["1", "2"] or age > 3 * 10**9 or boot != "a")
        assert old_ok == all(decide25(c, k, g, ["1", "2"], age, boot, "a").values())
        seen += 1
    (o / "causes.json").write_text(
        json.dumps(
            dict(
                rows=seen,
                lease=digest(p),
                identity=digest(p.with_name("sync22.py")),
                duplicates="reject",
            )
        )
    )


if __name__ == "__main__":
    detail(Path(os.environ["O"]))
