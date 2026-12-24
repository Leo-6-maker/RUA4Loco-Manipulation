"""Read-only hold variant. Keep the R24 safety gates and take an immutable preview snapshot.
Run the three non-authorizing calculations after teardown instead of in the live interpreter.
"""

import json
import os
from pathlib import Path

from stage import change, digest, main


def derive(o):
    main(o, Path(os.environ["E"]), Path(os.environ["Q"]))
    f = o / "observer"
    p = f / "online25.py"
    s = p.read_text().replace('("N1","N2")', '("S1","S2")').replace("SYS0-R25", "SYS0-R25.1")
    s = change(
        s,
        "self.cursor25=None",
        "self.cursor25=None\n            self.preview25=None\n            self.foreground25=[]",
    )
    s = change(
        s,
        "            super().receive(k,m)",
        """            self.read25=at/1e9
            self.foreground25.append((at,clock(),k,self.rt.queue.qsize()))
            super().receive(k,m)""",
    )
    s = change(
        s,
        """            if k=='phase' and v=='R1_drift':
                # Independent, non-authorizing, one current precheck snapshot.
                self.preview22=threading.Thread(target=self.trajectory22,daemon=True)
                self.preview22.start()""",
        """            if k=='preview_input':
                self.preview25=v""",
    )
    s = change(
        s,
        "                if self.preview22 is not None:self.preview22.join(1)",
        """                with (self.out/'foreground.jsonl').open('x') as f:
                    for row in self.foreground25:print(json.dumps(row),file=f)
                if self.preview25 is not None:
                    import r2_probe
                    result=r2_probe.prior.preview(*self.preview25)
                    (self.out/'postmortem.json').write_text(json.dumps(dict(legacy=result,start_ns=clock())))
                if self.pre22 is not None:self.trajectory22()""",
    )
    s = change(
        s,
        "done=bool(self.preview22 and not self.preview22.is_alive())",
        "done=(len(self.preview_results)==2)",
    )
    s = change(
        s,
        '    assert not Path("/dev/input").exists()',
        """    import sys0_probe
    assert Path(sys0_probe.__file__).parent==here
    assert not Path("/dev/input").exists()""",
    )
    p.write_text(s)
    p = f / "r1_probe.py"
    p.write_text(change(p.read_text(), "self.recv[k] = now()", "self.recv[k] = self.read25"))
    # Same precheck, support scan, readback, stage duration and original feedback checks.
    base = Path("scripts/native/sys0_probe.py").read_text()
    base = change(base, "planned = r2_probe.prior.preview(", "planned = (")
    base = change(base, 'self.log("sys0_preview", planned)', 'self.log("preview_input", planned)')
    (f / "sys0_probe.py").write_text(base)
    for path in f.glob("*.py"):
        compile(path.read_text(), str(path), "exec")
    (f / "pin.json").write_text(json.dumps({p.name: digest(p) for p in f.glob("*.py")}, indent=2))


if __name__ == "__main__":
    derive(Path(os.environ["O"]))
