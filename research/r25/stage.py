"""Derive an R25 read-only entry from the pinned R24 source. No new ROS endpoints."""

import json
import os
import shutil
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent / "r24"))
from native_stage import digest, stage  # noqa: E402


def change(s, x, y):
    assert s.count(x) == 1, x
    return s.replace(x, y)


def main(o, e, q):
    stage(e, o)
    folder = o / "observer"
    pin = json.loads((folder / "pin.json").read_text())
    assert pin == json.loads((q / "observer/pin.json").read_text())
    shutil.copyfile(here / "frames.py", folder / "frames25.py")
    src = (
        (folder / "online24.py")
        .read_text()
        .replace("SYS0-R24", "SYS0-R25")
        .replace("stage24", "stage25")
        .replace("online24.py", "online25.py")
    )
    src = change(src, 'grant["stage25"] != "A0"', 'grant["stage25"] not in ("N1","N2")')
    src = change(src, "import json\n", "import json\nfrom frames25 import Cursor\n")
    src = change(src, "self.map21=None", "self.map21=None\n            self.cursor25=None")
    src = (
        src[: src.index("        def check_frame(")]
        + """
        def check_frame(self,pre=False):
            if pre:
                if self.cursor25 is not None: raise RuntimeError("generation reused")
                self.cursor25=Cursor(self.map21,provider.WIDTH,provider.fresh,self.rt.trip)
                self.cursor25.start()
                self.hand_start=self.cursor25.started
            self.cursor25.check()
            self.last_hand22=self.cursor25.last

"""
        + src[src.index("        def shadow(") :]
    )
    src = change(
        src, "self.rt.meter.thread):", 'self.rt.meter.thread,getattr(self.cursor25,"thread",None)):'
    )
    src = change(
        src,
        '            if self.count["bc"] or not self.safety.read("GUARD"):',
        """            self.check_frame()
            if self.count["bc"] or not self.safety.read("GUARD"):""",
    )
    src = change(
        src,
        "            try:\\n                self.rt.close()".replace("\\n", "\n"),
        """            try:
                self.rt.close()
                if self.cursor25:
                    self.cursor25.finish(self.out)
                    self.last_hand22=self.cursor25.last""",
    )
    src = change(
        src,
        "self.rt.verify('PRE_PUBLISH_'+v)",
        """self.rt.verify('PRE_PUBLISH_'+v)
                if v=='4':self.check_frame()""",
    )
    src = change(
        src,
        "            super().mark(phase)",
        """            if phase in ("B_hold","E_hold","end"):self.check_frame()
            super().mark(phase)
            if phase=="end":
                if self.rt.error or self.safety.failure or self.rt.meter.gate.fault:raise RuntimeError("late veto")
                self.rt.verify("END_HOLD")""",
    )
    # Preserve the original foreground HOLD event. A terminal exception cannot
    # recreate the guard or authorize a new action. Keep taking actual mode callbacks.
    p = folder / "r21_reader.py"
    r = change(
        p.read_text(),
        '            self.record("exception", traceback=traceback.format_exc())',
        """            self.record("exception", traceback=traceback.format_exc())
            if self.early.entered:
                self.passive25=True
                while not self.ended.is_set():
                    self.executor.spin_once(timeout_sec=.003)""",
    )
    r = change(
        r,
        '        if k == "mode":',
        """        if k in ("mode","policy","ee","obs","target") and meta:
            info,take=meta
            self.record("TRANSPORT",channel=k,seq=info["publication_sequence_number"],source=info["source_timestamp"],received=info["received_timestamp"],take=take,wall=__import__("time").time_ns(),value=msg.data if k=="mode" else None)
        if getattr(self,"passive25",False):
            if k=="mode":
                self.record("AFTER_STOP_MODE",mode=msg.data)
                self.queue.put((k,msg,now))
            return
        if k == "mode":""",
    )
    p.write_text(r)
    (folder / "online25.py").write_text(src)
    for p in folder.glob("*.py"):
        compile(p.read_text(), p.name, "exec")
    (folder / "pin.json").write_text(
        json.dumps({p.name: digest(p) for p in folder.glob("*.py")}, indent=2)
    )


if __name__ == "__main__":
    main(*(Path(os.environ[k]) for k in ("O", "E", "Q")))
