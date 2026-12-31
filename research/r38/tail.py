"""Build an isolated R38 recorder. No simulator is started by this module."""

import shutil
import subprocess
import sys
from pathlib import Path

from research.r35b import island13
from research.r37.records import ROOT, check, save, sha

SOURCE = ROOT / "research/r34/testbed"
STATE = Path.home() / ".local/state/rua/r38-effects-20261229-v1"
PLANT = STATE / "extended/testbed34"
COUNT = "hold_countdown = 120;"
UNTIL = "hold_countdown = std::max(120, duration_ticks * 5 - rel_step);"
STOP = """      break;
    }

    // Apply armed Newtonian disturbances"""
# Read contact IDs only after the native stop and its packet, before breaking.
RECORD = (
    """      std::ofstream alarm("alarm-contacts.csv");
      alarm << "step,geom1,geom2,kind1,kind2,distance_m\\n";
      for (int j = 0; j < data->ncon; ++j) {
        auto &c = data->contact[j];
        int a = c.geom[0], b = c.geom[1];
        alarm << k << "," << a << "," << b << "," << geom_kind[a] << ","
              << geom_kind[b] << "," << std::setprecision(17) << c.dist << "\\n";
      }
"""
    + STOP
)


def extend(text):
    check(
        text.count(COUNT) == text.count(STOP) == 1 and text.count("hold_countdown") == 5,
        "exit sites",
    )
    out = text.replace(COUNT, UNTIL).replace(STOP, RECORD)
    check(out.replace(UNTIL, COUNT).replace(RECORD, STOP) == text, "unexpected diff")
    return out


def end(origin, hold):
    full = origin + 21300
    return full if hold is None else min(full, max(hold + 120, origin + 21000))


def build():
    originals = island13.validate_assets()
    assets = island13._paths()
    ref = assets["testbed34"].parent
    ws = assets["policy.pt"].parents[6]
    src = (SOURCE / "plant34.cpp").read_text()
    check(all(sha(SOURCE / k) == originals[k] for k in ("plant34.cpp", "solver34.cpp")), "source")
    proof = dict(original=originals, builder=sha(SOURCE / "build34.py"))
    for name, text in (("stock", src), ("extended", extend(src))):
        out = STATE / name
        out.mkdir(mode=0o700)
        for f in ("solver34.cpp", "build34.py"):
            shutil.copyfile(SOURCE / f, out / f)
        (out / "plant34.cpp").write_text(text)
        subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                "import build34 as b; from pathlib import Path; b.build(Path("
                + repr(str(ws))
                + "), Path.cwd())",
            ],
            cwd=out,
            check=True,
        )
        proof[name] = {
            f: sha(out / f) for f in ("plant34.cpp", "plant34.o", "solver34.o", "testbed34")
        }
        print(name, proof[name], flush=True)
        check(sha(out / "solver34.o") == sha(ref / "solver34.o"), "solver object")
        if name == "stock":
            check(sha(out / "testbed34") == originals["testbed34"], "stock build differs")
    save(STATE / "build.json", proof)


BINARY_SHA = "56174811836ce7f95e439f939f397eb23386672a3a2cde29ec0566046bd52bc7"


def verify_build():
    from research.r37.records import data

    proof = data(STATE / "build.json")
    for name in ("stock", "extended"):
        for f, h in proof[name].items():
            check(sha(STATE / name / f) == h, "build changed")
    original = island13.validate_assets()
    ref = island13._paths()["testbed34"].parent
    check(
        original == proof["original"]
        and original["testbed34"] == proof["stock"]["testbed34"]
        and proof["stock"]["plant34.o"] == sha(ref / "plant34.o")
        and proof["extended"]["solver34.o"]
        == proof["stock"]["solver34.o"]
        == sha(ref / "solver34.o")
        and proof["extended"]["testbed34"] == BINARY_SHA
        and sha(SOURCE / "build34.py") == proof["builder"]
        and extend((SOURCE / "plant34.cpp").read_text())
        == (PLANT.parent / "plant34.cpp").read_text(),
        "hold witness",
    )

    def links(p):
        info = subprocess.check_output(["/usr/bin/readelf", "-d", p], env={"LC_ALL": "C"})
        return [
            x[x.index(b"(") :]
            for x in info.splitlines()
            if any(k in x for k in (b"(NEEDED)", b"(RUNPATH)", b"(RPATH)"))
        ]

    check(links(PLANT) == links(ref / "testbed34") and links(PLANT), "runtime dependencies")
    return proof


def latency_ns(delays):
    """Offline diagnostic only. Launch-era extrema were actually the first and last."""
    from statistics import median

    return dict(min=min(delays), median=median(delays), max=max(delays))


def audit(folder, *, phase, origin):
    """H controls._audit without the old fixed-120 EOF, checking the full tail."""
    from research.r35b import judge, settle
    from research.r36b.g1 import controls

    check(
        all((folder / f).is_file() and not (folder / f).is_symlink() for f in controls.SOURCE),
        "missing originals",
    )
    start, hold, stops, ended, marks = judge._markers(folder)
    check(
        ended and not stops and start == origin and type(phase) is int and phase in range(4),
        "incomplete",
    )
    states, ticks, events = judge._records(folder)
    frames = judge._rows(folder, "feed.bin", settle.FEED)
    entry = (2 * start + 4) // 5
    check(
        2260 <= entry <= 2340
        and entry * 5 // 2 == start
        and [int(m["cycle"]) for m in marks if m["event"] == "origin"] == [entry],
        "origin",
    )
    final = end(origin, hold)
    short = origin + 21300 if hold is None else min(origin + 21300, hold + 120)
    check(
        len(states) == final
        and len(ticks) == int(marks[-1]["cycle"]) == (2 * final + 4) // 5
        and len(frames) == (final - start + 4) // 5
        and frames,
        "R38 coverage",
    )
    if hold is not None:
        check(
            events[-1]["event"] == "release"
            and int(events[-1]["step"]) == hold
            and all(s[2] == 3 and s[3] == states[hold][3] for s in states[hold:]),
            "post-hold authority",
        )
    for j in range(entry, len(ticks)):
        check(ticks[j][4] - ticks[j - 1][4] == int(j % 4 == phase), "actor phase")
    expected = controls._timeline(states, ticks, events, start, marks)
    busy = changed = 0
    previous = arrival = publication = -1
    yaw_error = speed_error = 0.0
    delays = []
    for i, (r, want) in enumerate(zip(frames, expected, strict=True)):
        check(
            r[0] == i and r[29] == 0 and r[3] <= r[-1] and r[3] > publication and r[-1] > arrival,
            "feed sequence",
        )
        publication, arrival = r[3], r[-1]
        delays.append(arrival - int(publication))
        controls._compare(i, r, want)
        yaw_error = max(yaw_error, abs(r[42] - want[42]))
        speed_error = max(speed_error, abs(r[43] - want[43]))
        busy += want[7]
        changed += int(i > 0 and previous != want[6])
        previous = want[6]
    return dict(
        status="verified",
        fields_verified=True,
        frames=len(frames),
        busy_frames=busy,
        active_changes=changed,
        max_yaw_error_rad=yaw_error,
        max_speed_error_m_s=speed_error,
        short_end=short,
        hold_step=hold,
        tail_steps=final - short,
        feed_latency_ns=latency_ns(delays),
        first_drive=controls._first_drive(states, ticks, events, marks, start, hold),
        rejected_mutations={},
    )


if __name__ == "__main__":
    build()
