"""Mark original handoff events and group labels for the existing Studio player."""

from pathlib import Path

from handoff_archive import DISPLAY, pack
from handoff_data import Trace, csvout, read, sha
from home_history import ROOT
from home_summary import cohort

from rua.evaluation.record import run_dir, write_json
from rua.studio.native import SCENE, NativeModel

if __name__ == "__main__":
    out = run_dir(DISPLAY, "archive")
    print(out, flush=True)
    model = NativeModel(Path("../wbc_mujoco_minimal") / SCENE)
    index = {}
    events = []
    for _, p, doc, q in cohort():
        x = Trace(ROOT, doc)
        code = "预检" if q["stage"] == "preflight" else f"P{q['pair']}"
        name = f"{code} · {q['arm']} · " + ("HOME" if q["arm"] == "B" else "编码器")
        index[x.key] = pack(x, out, model, events, extra=read(p / "events.json"), label=name)
    write_json(out / "index.json", index)
    csvout(out / "replay.csv", events)
    print(sha(out / "index.json"), [v["count"] for v in index.values()])
