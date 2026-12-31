"""Independent J1 offline review of a clean checkout or a pinned git archive.

Run from the checkout root under -I -B. Never starts SDK, a runner or a plant.
Fixture, archived deployment and geometry expectations are derived separately.
Only the historical H1 arm ever ran. Active CID is a proxy, not a drive or ACK.
No receipt, new physical result, deployment authorization or grant is produced.
"""

import argparse
import csv
import hashlib
import io
import json
import math
import struct
import subprocess
import sys
import tarfile
import tempfile
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from research.r35b.b2.provider import _pinned
from research.r36a.g1 import selector_h2_v2 as a
from research.r36b.allocation import active_goal, goal_version
from research.r36b.g1 import grade
from research.r36b.g1.provider import Common, Descent
from research.r36b.policy import H2Plugin
from research.r36b.vision import VisionStream
from rua.harness.mobile import MobileRequest
from rua.harness.receipts import Unresolved

ROOT = Path(__file__).resolve().parents[2]


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


A_COMMIT = "a614740bacc8ec641f329bbf538db3e7d5f4ccd5"
HISTORICAL = {
    "D34_F3_far_misalign_A_gust_s0_H1": {
        "scenario.json": "33473fb08d4c9cc52313e1070b44025cb8a6bee0bab9ba237f529db9d030e4e3",
        "markers.csv": "28b2d2c09fb0a69a1971a68e0eb6fb7166c5d9f91268f419fccaec9dfca72df1",
        "events.csv": "d7a8385fcdcec553f60ebf9f9fb36e9a2cbc400d134b40ba599681a093bb0ca5",
        "ticks.bin": "c6ee640106638b3280335739cf92d04a00d8cbf9a8f00b6ccf11bca148b2d10a",
        "states.bin": "bcc74bf3610c94deac9cf570dcd10364c5cfbe53340912373f88b77a252956b2",
        "agent_report.json": "deaa60ef26fc9182b8c93574616b720a8f0140f41481c090ecf11da058b988d8",
    },
    "D34_F3_far_misalign_A_gust_s1_H1": {
        "scenario.json": "f125d875d6b18c0832214fc3f931a6619186d9de683b3291afb67eea0799722a",
        "markers.csv": "d42e601a95b5e9fd74e0dafee5d7441910905f55676506952a8e47117ff64a44",
        "events.csv": "8a140739195044a6339ebbac6934a2dce0ad2c1c71a48328ff14c349de342ed5",
        "ticks.bin": "611e2b51c6d99409b3ef4ce45a04e13455987fc3ba6ce1e6e831769a05a89d60",
        "states.bin": "6f755de4ee95510d0dc4df65f0a4b4bedf16b646b092b39ce8c7e704180e003a",
        "agent_report.json": "760974caef368bd820f25c4019248ae86703272d205e81e82809edae4e40122a",
    },
}
FROZEN = {
    "reports/r36a/g1/params_v2.json": "f37b13fd8312856ab62cb26bd168983b5473124f1147cb534d8a9c7e3735fa9b",
    "reports/r36a/g1/expected.json": "09d74c635f2456c86415b62f48bd5a320fbbb3dae9169117aa58f7f1ffa3abf4",
    "reports/r36a/g1/inputs.json": "933f2041b64e1be08a934550410d8c6ffa7b70d4cc00b79195a318dc7a7f3571",
    "research/r36a/g1/selector_h2_v2.py": "2e58491096795ead520936aed01c62a668ed46299c874067f41d98b194bd85bd",
    "research/r36a/g1/contract_v2.py": "9b5f214cec0d910fbe9f9c1ce7edd496fd490cf9e27fb657e65b439d540e97b5",
    "research/r34/policies34.py": "79240c9e577fc33687b3334f12a983740edb2716b88a8fe653df0ceab436f854",
    "research/r34/common34.py": "7c596c54fde214dd531349b2cfa06715e1966eaf42e2a21ef2e633e56b0a88ca",
}

GEOMETRY = "18a96c3b30bb6414b680cab144f81f42b4324f35:reports/r35a/a2_cf/prelaunch_7state_table.csv"
G_DIGEST = "f996ff7cce142e05f764010e838501cff0e2e46c776e8f78d6d5d38e5db8e762"


def git(repo, *args):
    return subprocess.check_output(["git", "--no-replace-objects", "-C", str(repo), *args])


def check_files(repo, commit):
    """Path and bytes relative to git archive. Debug trees have no binding."""
    if not commit:
        return
    checked = set()
    with tarfile.open(fileobj=io.BytesIO(git(repo, "archive", commit))) as archive:
        for member in archive:
            if member.isdir():
                continue
            path = ROOT / member.name
            if member.issym():
                assert path.is_symlink() and str(path.readlink()) == member.linkname
            else:
                assert member.isfile() and path.is_file() and not path.is_symlink()
                assert path.read_bytes() == archive.extractfile(member).read(), member.name
            checked.add(member.name)
    assert Path(__file__).resolve().relative_to(ROOT).as_posix() in checked
    # The evidence comes only from repo modules in this exact snapshot.
    for module in list(sys.modules.values()):
        name = getattr(module, "__name__", "")
        if name.split(".")[0] in ("rua", "research") and getattr(module, "__file__", None):
            assert Path(module.__file__).resolve().relative_to(ROOT).as_posix() in checked, name


def accept(m, p):
    m.commit(p)
    if p.cid:
        ns = m.current.arrival_ns
        m.sent(p, dict(send_ns=ns + 5, end_ns=ns + 8, latest_tick=p.tick))


def historic(root, plugin, rid):
    """One unmodified chronological R34 history. Stop before either changed command is committed."""
    p = (root / "confirm34_deployable" if (root / "confirm34_deployable").is_dir() else root) / rid
    selected = (
        "scenario.json",
        "markers.csv",
        "events.csv",
        "ticks.bin",
        "states.bin",
        "agent_report.json",
    )
    hashes = {name: sha(p / name) for name in selected}
    assert hashes == HISTORICAL[rid]
    cfg = json.loads((p / "scenario.json").read_text())
    assert cfg["id"] == rid and cfg["arm"] == "H1" and cfg["obs_mode"] == "deployable"
    assert cfg["public_task"] == dict(slot_b_xy=[0.425, 0.9]) and cfg["duration_ticks"] == 4200
    goal = tuple(cfg["public_task"]["slot_b_xy"])
    seed = int(hashlib.sha256(("obs_" + cfg["scenario_key"]).encode()).hexdigest()[:8], 16)
    marks = list(csv.DictReader((p / "markers.csv").read_text().splitlines()))
    [start] = [int(z["step"]) for z in marks if z["event"] == "origin"]
    assert start == (2300 + cfg["shift"]) * 5 // 2
    event_rows = list(csv.DictReader((p / "events.csv").read_text().splitlines()))
    indexed = {int(x["tick"]): x for x in event_rows}
    assert len(indexed) == len(event_rows)
    state = np.fromfile(p / "states.bin", dtype="<f8").reshape(-1, 64)
    ticks = np.fromfile(p / "ticks.bin", dtype="<f8").reshape(-1, 24)
    assert np.array_equal(state[:, 0], np.arange(len(state))) and np.array_equal(
        ticks[:, 1], np.arange(len(ticks))
    )
    # Use k-2 and k-1 for the IMU. Only the projection at k enters that tick.
    q0, q1 = state[:-2, 11:15], state[1:-1, 11:15]
    r, v = q0[:, 1:], q1[:, 1:]
    w = q1[:, :1]
    d = q0[:, :1] * v - w * r - np.cross(r, v)
    length = np.linalg.norm(d, axis=1, keepdims=True)
    angle = np.arctan2(length, (q0 * q1).sum(axis=1, keepdims=True)) * 2
    omega = d * np.divide(angle, length * 0.002, out=np.zeros_like(length), where=length > 0)
    e = np.cross(omega, [-0.02557, 0, 0.04232])
    linear = (
        (state[1:-1, 8:11] - state[:-2, 8:11]) / 0.002 + e + 2 * np.cross(v, w * e + np.cross(v, e))
    )
    speeds = np.linalg.norm(linear[:, :2], axis=1)
    # The historical policy and joint detector use speed, yaw and gyro z.
    # [11:15], [39:41] lack original FEED. They are not used by this route.
    eye = VisionStream(seed)
    ref_eye = _pinned("common34").DeployableObsFilter(seed)
    frozen = _pinned("policies34").EqualSkillDecisionController(
        dict(arm="H1", slot_b_xy=goal, duration_ticks=4200), 0
    )
    models = [
        Common(MobileRequest("independent", goal_xy=goal), k, h2=plugin if k == "H2" else None)
        for k in ("H1", "H2")
    ]
    active = grace = 0
    stable = None
    walk_until = None
    epoch = 1
    seen = set()
    peak = 0.0
    codes = {1: "submit", 2: "cancel", 3: "grip", 4: "release", 5: "walk"}
    stable_samples = []
    prior = {}
    common_packets = hashlib.sha256()
    visible = hashlib.sha256()
    for k in range(2, len(state)):
        s = state[k]
        speed, yaw_rate = speeds[k - 2], omega[k - 2, 2]
        if walk_until is not None:
            stable = 0
        else:
            grace = max(0, grace - 1)
            if s[4] != 15 or speed >= 0.035 or abs(yaw_rate) >= 0.08:
                stable = 0
            elif stable is not None:
                stable += 1
        if k < start:
            continue
        # This history has no natural expiry before the first difference.
        assert walk_until is None or s[1] < walk_until - 1e-6, "unexpected walk expiry"
        if (k - start) % 5:
            continue
        t = (k - start) // 5
        drive = 2300 + cfg["shift"] + 2 * t
        assert stable is not None and ticks[drive, 0] == k and abs(s[1] - k * 0.002) < 1e-8
        assert not int(s[7]) & 2 and s[2] == 2
        before = ticks[drive - 1]
        w0, x, y, z = state[k - 1, 11:15]
        yaw = math.atan2(2 * (w0 * z + x * y), 1 - 2 * (z * z + y * y))
        # Logical stamps are for ordering only. No recovered wall or drive times.
        ns = 1_000_000_000 + t * 10_000_000
        vals = [0.0] * 52
        vals[:8] = [
            t,
            s[1],
            s[1],
            ns,
            2,
            epoch,
            active,
            int(before[6] > 1.5 and s[1] < before[8] - 1e-6),
        ]
        vals[8:11] = s[15:18]
        vals[15:18] = s[8:11]
        vals[18:24] = s[27:33]
        vals[24:28] = state[k - 1, 45:49]
        vals[28] = s[4]
        vals[30:33], vals[33:36] = s[49:52], s[56:59]
        vals[38] = int(walk_until is not None or grace > 380)
        vals[41:46] = yaw_rate, yaw, speed, s[60], stable
        vals[47] = s[62]
        vals[48:52] = s[52:56]
        raw = tuple(map(float, vals))
        f = eye.push(raw, ns)
        legacy = ref_eye.apply(raw)
        assert struct.pack("<52d", *legacy) == struct.pack("<52d", *f.row), "deployable projection"
        visible.update(struct.pack("<52d", *legacy))
        stable_samples.append(
            (t, f.source_tick, legacy[37], math.dist(legacy[33:36], (0.0, 0.0, 0.0)))
        )
        reference = frozen.step(legacy)
        proposals = []
        for m in models:
            m.ingest(f, 1)
            proposals.append(
                m.propose(
                    f.row,
                    goal_xy=goal,
                    goal_version=1,
                    vision_tick=f.source_tick,
                    vision_age_ms=f.vision_age_ms,
                )
            )
        h1, h2 = proposals
        assert (
            struct.pack("<12d", *h1.packet) == struct.pack("<12d", *reference)
            and h1.phase == frozen.phase
        )
        # Check received historical H1 command only after calculating both proposals.
        ev = indexed.get(t)
        assert (ev is not None) == bool(h1.cid), (t, ev, h1.packet)
        if ev:
            op = int(h1.packet[0])
            assert h1.cid not in seen and int(ev["id"]) == h1.cid and codes[op] == ev["event"]
            assert int(ev["step"]) == k and abs(float(ev["sim_time"]) - s[1]) < 1e-8
            assert h1.epoch == epoch and int(ev["epoch"]) == epoch + int(op in (2, 4))
            fields = {1: ("dx", "dy", "dz", "dur"), 5: ("dx", "dy", "dz", "dur"), 3: ("grip",)}.get(
                op, ()
            )
            begin = 7 if op == 3 else 3
            for i, name in enumerate(fields, begin):
                logged = float(ev[name])
                obs = h1.packet[i]
                peak = max(peak, abs(logged - obs))
                assert float(format(obs, ".12g")) == logged, (t, name, obs, logged)
            seen.add(h1.cid)
        if struct.pack("<12d", *h1.packet) != struct.pack("<12d", *h2.packet):
            wire = models[1].choices[-1]["wire"]
            lad = wire["last_applied_descent"]
            assert (
                h1.packet[0] == 1
                and h1.packet[5] < 0
                and h2.packet[0] == 0
                and h2.phase == "RELEASE"
            )
            assert (
                lad["ack_tick"] is None and lad["status"] == "accepted" and lad["cmd_id"] == active
            )
            assert wire["row"][0] == t and wire["goal_version"] == 1
            assert wire["vision_last_update_tick"] == t
            delta = 1000 * (lad["start_ee_z_m"] - f.row[10])
            assert (
                delta < 2 and 0.53 < f.row[10] <= 0.548 and math.dist(f.row[30:32], goal) <= 0.009
            )
            support = stable_samples[-6:]
            assert len(support) == 6 and all(
                src == j - 3 and sup == 4 and speed < 0.025 for j, src, sup, speed in support
            )
            assert wire["sub_iters"] >= 2 and lad["target_ref_dz_m"] <= -0.002
            assert prior[active] == (lad["sent_tick"], lad["start_ee_z_m"], lad["target_ref_dz_m"])
            assert wire["phase"] == "DESCEND_PLACE" and "RELEASE" in wire["available"]
            earlier = [
                v for v in json.loads((p / "agent_report.json").read_text())["trace"] if v[0] <= t
            ]
            assert earlier == [list(z) for z in frozen.trace]
            assert hashes == {name: sha(p / name) for name in selected}
            return dict(
                id=rid,
                raw_sha256=hashes,
                seed=seed,
                origin_step=start,
                frames=t + 1,
                matches_before=t,
                matched_H1_commands=len(seen),
                peak_saved_error=peak,
                visible_sha256=visible.hexdigest(),
                prefix_packet_sha256=common_packets.hexdigest(),
                tick=t,
                source=f.source_tick,
                phase=[h1.phase, h2.phase],
                h1=h1.packet,
                h2=h2.packet,
                previous=lad,
                support=support,
                progress_mm=delta,
                observation=f.row,
                projection="Pre-write estimated 52d. Unused and unarchived EE quaternion, base velocity XY and flags masked; wall time synthetic. No actual H2 packet, GRIP, receipt, drive or physical outcome inferred.",
            )
        common_packets.update(struct.pack("<12d", *h1.packet))
        for m, q in zip(models, proposals, strict=True):
            accept(m, q)
        if ev:
            if op == 1:
                prior[h1.cid] = (t, legacy[10], h1.packet[5])
            if op in (1, 2, 5):
                active = h1.cid
            if op == 5:
                walk_until = s[1] + float(ev["dur"])
            if op == 2:
                epoch += 1
                if walk_until is not None:
                    walk_until = None
                    grace = 450
    raise ValueError("no historical packet difference")


def main():
    if not __debug__ or Path.cwd() != ROOT or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Run from the snapshot root with python -I -B and assertions enabled")
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--history-root", required=True, type=Path)
    cli.add_argument("--geometry", type=Path)
    cli.add_argument("--git-source", type=Path, help="for a clean git archive without .git")
    cli.add_argument("--archive-sha", help="full execution SHA for --git-source")
    args = cli.parse_args()
    if bool(args.git_source) != bool(args.archive_sha):
        cli.error("--git-source and --archive-sha must be supplied together")
    repo = args.git_source or ROOT
    commit = args.archive_sha
    if (ROOT / ".git").exists():
        assert not commit
        commit = git(ROOT, "rev-parse", "HEAD").decode().strip()
    if commit:
        assert len(commit) == 40 and all(x in "0123456789abcdef" for x in commit)
        check_files(repo, commit)
    csv_bytes = args.geometry.read_bytes() if args.geometry else git(repo, "show", GEOMETRY)
    assert hashlib.sha256(csv_bytes).hexdigest() == G_DIGEST
    assert all(sha(k) == v for k, v in FROZEN.items())
    selector = json.loads(Path("reports/r36_joint/selector.json").read_text())
    assert selector["commit"] == selector["fixture_commit"] == A_COMMIT
    plugin = H2Plugin(a.select, sha(a.__file__), 18, False)
    A = Path("reports/r36a/g1")
    cases = json.loads((A / "inputs.json").read_text())["fixtures"]
    out = dict(
        actor="joint_readonly",
        new_starts=0,
        scope="independent CPU, FX, synthetic transactions, A2CF geometry and archived R34 prefix",
        source={
            str(p): sha(p)
            for p in [
                A / "inputs.json",
                A / "expected.json",
                "reports/r36_joint/selector.json",
                "research/r36b/vision.py",
                "research/r34/policies34.py",
                "research/r36b/g1/provider.py",
                "research/r36a/g1/selector_h2_v2.py",
                "research/r36b/g1/grade.py",
            ]
        },
    )

    def model(k, goal, phase, t, it=0, n=0, epoch=1):
        m = Common(MobileRequest("ind", goal_xy=goal), k, h2=plugin if k == "H2" else None)
        c = m._model
        c._go(phase, t)
        c.sub_iters = it
        c.last_cmd_tick = t - 60
        c.recovery_attempts = n
        m._last = (t - 35, 0.0, epoch)
        m._selected_at = t - 35
        return m

    def frame(m, r, t, s, v=1, select=True, goal=(0.425, 0.9)):
        z = list(r)
        z[0] = t
        z[1] = z[2] = (5750 + 5 * t) * 0.002
        z[3] = int(1e9 + 1e7 * t)
        f = SimpleNamespace(
            tick=t,
            source_tick=s,
            dropped=t != s + 3,
            missing=False,
            row=tuple(z),
            gap=0,
            protected=False,
            arrival_ns=int(z[3]),
            vision_age_ms=(t - s) * 10.0,
        )
        m.ingest(f, v)
        if select:
            return m.propose(
                f.row, goal_xy=goal, goal_version=v, vision_tick=s, vision_age_ms=f.vision_age_ms
            )

    def fx(case, k):
        z = case["initial_state"]
        frames = case["frames"]
        m = model(
            k,
            tuple(case["goal_xy"]),
            z["phase"],
            z["phase_enter_tick"],
            z["sub_iters"],
            z["attempts"],
        )
        ctrl = m._model
        ctrl.cid = z["cid"]
        ctrl.last_cmd_tick = z["last_cmd_tick"]
        m._last = (ctrl.last_cmd_tick, 0.0, z["epoch"])
        m._selected_at = ctrl.last_cmd_tick
        m._selected = tuple(z["last_observed_active"])
        m.scope = (z["epoch"], 1, 0)
        m._previous = (ctrl.cid, 1, z["epoch"], "sent")
        if d := z["last_applied_descent"]:
            m.descent = m.last_active_descent = Descent(
                ctrl.cid,
                z["epoch"],
                1,
                ctrl.last_cmd_tick,
                (None, None, d["start_ee_z_m"]),
                (None, None, d["target_ref_dz_m"]),
                active_tick=m._selected[-1],
            )
            m.sent_bound = (ctrl.last_cmd_tick, None)
        for h in z["initial_d2_history"]:
            rr = [0.0] * 52
            rr[33:36] = h["obj_vel_ms"]
            rr[37] = h["obj_support_est"]
            m.sources.push(
                SimpleNamespace(
                    tick=h["tick"],
                    row=rr,
                    source_tick=h["vision_source_tick"],
                    dropped=False,
                    missing=False,
                    gap=0,
                ),
                m.scope,
            )
        m.samples = tuple(z["initial_d2_history"])
        if not m.samples and not frames[0]["vision_usable"]:
            m.sources._last, m.sources._published = (
                frames[0]["vision_source_tick"],
                frames[0]["vision_last_update_tick"],
            )
        reference = deepcopy(ctrl)
        result = []
        for f in frames:
            row = f["row"]
            assert abs((5750 + 5 * f["tick"]) * 0.002 - row[1]) < 1e-12
            p = frame(m, row, f["tick"], f["vision_source_tick"])
            result.append((p.tick, p.phase, p.epoch, p.cid, list(p.packet)))
            if k != "H2":
                expected = reference.step(tuple(row))
                assert (
                    struct.pack("<12d", *expected) == struct.pack("<12d", *p.packet)
                    and p.phase == reference.phase
                )
            if p.cid:
                break
            m.commit(p)
        return result

    assert len(cases) == 5
    traces = {c["fixture_id"]: {k: fx(c, k) for k in ("B1", "H1", "H2")} for c in cases}
    for e in json.loads((A / "expected.json").read_text())["cases"]:
        for k, seq in traces[e["fixture_id"]].items():
            ref = e["by_policy"]["H2_full" if k == "H2" else k]["trace"]
            for (tick, phase, epoch, cid, pkt), row in zip(seq, ref, strict=True):
                assert (tick, phase, epoch, cid) == (
                    row["tick"],
                    row["phase_after"],
                    row["epoch"],
                    row["cid"],
                )
                assert [round(x, 12) for x in pkt] == row["packet_12d"]
    out["fx"] = {key: {k: seq[-1] for k, seq in v.items()} for key, v in traces.items()}

    predicted_fx = [(2629, 3), (2055, 3), (2307, 3), (2740, 4), (3000, 4)]
    assert [(v["H2"][0], int(v["H2"][4][0])) for v in out["fx"].values()] == predicted_fx
    out["fx_ticks"] = {key: {k: len(seq) for k, seq in v.items()} for key, v in traces.items()}
    out["fx_prefix_hash"] = {
        key: {
            k: hashlib.sha256(json.dumps(seq, separators=(",", ":")).encode()).hexdigest()
            for k, seq in v.items()
        }
        for key, v in traces.items()
    }

    def new_descent(t=2600, goal=(0.425, 0.9)):
        m = model("H2", goal, "DESCEND_PLACE", t - 70, it=3)
        row = cases[0]["frames"][0]["row"][:]
        row[6] = 0
        row[9] = goal[1]
        row[31] = goal[1] + 0.001
        for j in range(t - 7, t):
            frame(m, row, j, j - 3, select=False)
        p = frame(m, row, t, t - 3, goal=goal)
        assert p.packet[0] == 1
        return m, row, p

    def test_wait(dz):
        m, r, p = new_descent()
        accept(m, p)
        start = r[10]
        for i in range(1, 47):
            r[7] = int(i <= 45)
            r[6] = p.cid
            r[10] = start - dz * min(i, 45) / 45000
            q = frame(m, r, 2600 + i, 2597 + i)
            if i <= 45:
                assert not q.cid and m.descent.start_xyz_m[2] == start
                accept(m, q)
        if not q.cid:
            accept(m, q)
            q = frame(m, r, 2647, 2644)
        assert (q.tick, q.packet[0]) == ((2647, 3) if dz < 2 else (2646, 1))
        return dict(
            busy_ticks=45,
            expected_op=3 if dz < 2 else 1,
            start=start,
            end=r[10],
            dz_mm=dz,
            op=q.packet[0],
            tick=q.tick,
        )

    out["busy"] = [test_wait(d) for d in (0.7, 3.1, -2.7)]
    m, r, p = new_descent()
    m.withdraw(p, "arm_busy")
    r[5] = 2
    q = frame(m, r, 2601, 2598)
    assert q.epoch == 2 and q.cid == p.cid + 1
    try:
        m.commit(p)
    except Unresolved as e:
        out["retired"] = dict(error=str(e), old=[p.epoch, p.cid], new=[q.epoch, q.cid])
    else:
        raise AssertionError
    accept(m, q)
    assert m.descent.cid == q.cid

    def f4(switch):
        m, r, p = new_descent(1058, (0.425, 1.18))
        accept(m, p)
        r[6:8] = [p.cid, 1]
        q = frame(m, r, 1059, 1056, goal=(0.425, 1.18))
        accept(m, q)
        t = 1060 if switch else 1059
        w = frame(m, r, 1060, 1057, goal_version("F4", t), goal=active_goal("F4", t))
        return [p.packet, q.packet, w.packet]

    out["F4"] = [f4(False), f4(True)]
    left, right = out["F4"]
    assert left[:2] == right[:2] and left[2][0] == 0 and right[2][0] == 2

    out["geometry"] = {}
    for row in csv.DictReader(csv_bytes.decode().splitlines()):
        key = row["candidate_id"]
        out["geometry"][key] = []
        t = int(row["fork_tick"])
        goal = tuple(json.loads(row["effective_slot_b_xy"]))
        obs = cases[3]["frames"][0]["row"][:]
        obs[15], obs[16], obs[42], obs[30], obs[31], obs[32] = [
            float(row["world_" + x])
            for x in ("base_x", "base_y", "base_yaw_rad", "obj_x", "obj_y", "obj_z")
        ]
        obs[28], obs[36], obs[37] = [
            int(row[name]) for name in ("feet_mask", "pad_contacts", "sup_mask")
        ]
        assert (
            obs[28] == 15
            and obs[36] == 0
            and obs[37] == 4
            and 0.37 <= obs[30] <= 0.77
            and 0.66 <= obs[31] <= 1.28
            and 0.49 <= obs[32] <= 0.56
        )
        for extra in [0, 1, 2, 5]:
            m = model(
                "H2",
                goal,
                "VERIFY_TERMINAL",
                t - 70,
                n=int(row["recovery_attempts_before"]),
                epoch=2,
            )
            for tt in range(t - extra - 2, t):
                frame(m, obs, tt, min(tt, t - extra) - 3, select=False)
            q = frame(m, obs, t, t - extra - 3, goal=goal)
            c, s = math.cos(obs[42]), math.sin(obs[42])
            x, y = obs[30] - obs[15], obs[31] - obs[16]
            dx, dy = c * x + s * y, c * y - s * x
            assert (
                math.dist((dx, dy), (float(row["body_dx_m"]), float(row["body_dy_m_signed"])))
                < 1e-10
            )
            arm = (
                abs(obs[42]) <= 0.35
                and 0.36 + 0.002 * extra <= dx <= 0.46 - 0.002 * extra
                and abs(dy) <= 0.165 - 0.004 * extra
                and 4200 - t >= 1020 + 10 * extra
            )
            xx, yy = min(0.01, obs[30] - 0.415), obs[31]
            assert (
                math.dist(
                    (xx, yy),
                    (float(row["feasible_base_dock_x"]), float(row["feasible_base_dock_y"])),
                )
                < 1e-10
            )
            need = 1500 if abs(yy - obs[16]) > 0.08 or obs[15] > 0.03 else 1120
            if abs(yy - goal[1]) > 0.165 or not 0.36 <= goal[0] - xx <= 0.46:
                need += 250
            base = 4200 - t >= need + 10 * extra and -0.25 <= xx <= 0.015 and 0.25 <= yy <= 1.35
            predicted = "ARM" if arm else "BASE" if base else "HOLD"
            actual = m.choices[-1]["action"]
            if not q.cid:
                accept(m, q)
                q = frame(m, obs, t + 1, t - 2, goal=goal)
            assert (
                predicted == actual and q.packet[0] == {"ARM": 3, "HOLD": 4, "BASE": 5}[predicted]
            ), (
                key,
                predicted,
                actual,
            )
            out["geometry"][key].append(actual)
    assert len(out["geometry"]) == 7
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        design = grade.allocations()
        grade.assign(path, design)
        c = design[2]
        folder = grade.begin(path, c)
        grade.freeze(folder, c, exit_code=None, summary={"case": "independent absent"})
        g = grade.finish(folder, c)
        sums = grade.aggregate([g["row"]])["arms"][c["arm"]]
        assert (
            g["row"]["at42"] is None
            and sums["assigned"] == 32
            and sums["successes"] == 0
            and g["stop_review"] is True
        )
        out["missing"] = [None, sums["assigned"], sums["successes"], g["stop_review"]]
    out["script_sha256"] = sha(__file__)

    out["geometry_source"] = GEOMETRY
    out["geometry_sha256"] = G_DIGEST
    out["a_sha"] = A_COMMIT
    out["source"].update(FROZEN)
    out["expected"] = {
        "fx": predicted_fx,
        "fx_check": "Frozen R34 B1/H1 12d bytes each frame and all three A projections to declared precision",
        "busy": "45 busy ticks preserve start. At <2 mm signed progress release then grip, otherwise descend.",
        "geometry": "Parallel station body frame, dock, age and remaining ticks independently recomputed at additional ages 0/1/2/5; ARM, else feasible BASE, else HOLD",
        "retired": "Withdrawn proposal cannot be committed across epoch, fresh one may be committed",
        "F4": "Common packets before 1060, no switch NOOP versus switched cancel",
        "missing": "at42 null, 32 assigned, zero confirmed, stop review",
        "history": "Two F3 historical H1 prefixes match frozen 12d packets and logged .12g payloads. Test first H2 difference separately under six fresh support samples and stalled descent. Stop at difference.",
    }
    out["history"] = [historic(args.history_root, plugin, rid) for rid in HISTORICAL]
    out["command"] = 'python -I -B tests/r36_joint/offline_independent.py --history-root "$R34"'
    if args.git_source:
        out["command"] += ' --git-source "$REPO" --archive-sha "$E"'
    if args.geometry:
        out["command"] += ' --geometry "$GEOMETRY_CSV"'
    out["identity"] = (
        "independent read-only Codex subagent joint_readonly, no role in the execution implementation"
    )
    out["snapshot"] = "full archive byte verification" if commit else "unbound development only"
    check_files(repo, commit)
    print(
        json.dumps(
            {
                "group": "independent",
                "execution_sha": commit,
                "pass": bool(commit),
                "records": [out],
            },
            sort_keys=True,
            indent=2,
            allow_nan=False,
        )
    )


if __name__ == "__main__":
    main()
