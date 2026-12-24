"""Derive a private observer for native, static OCS2. Controller binaries remain read-only.
The unmodified WBC observer still requires both command topics. Here the base
channel is measured odometry, with an additional independent veto on any base command.
"""

import hashlib
import json
import sys
from pathlib import Path


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def stage(e, o):
    folder = o / "observer"
    folder.mkdir()
    r = Path.cwd()
    lock = json.loads((e / "lock.json").read_text())
    old = e / "tools/online22.py"
    assert lock["program"][str(old)] == digest(old)

    def emit(name, text):
        compile(text, name, "exec")
        (folder / name).write_text(text)

    def script(name):
        return (r / "scripts" / name).read_text()

    # No change to the two-stream ordering, blind interval, heartbeat, time checks or trip rules.
    for name, path in [("channels24", "continuous"), ("early24", "early_guard")]:
        s = (r / "src/rua/harness" / (path + ".py")).read_text()
        s = (
            s.replace("from .continuous", "from channels24")
            .replace("from .revocation", "from rua.harness.revocation")
            .replace('"bc"', '"odom"')
        )
        emit(name + ".py", s)
    for name in ["r17_feed.py", "r21_reader.py", "r22_clock_guard.py"]:
        s = (
            script(name)
            .replace("from rua.harness.continuous", "from channels24")
            .replace("from rua.harness.early_guard", "from early24")
        )
        s = s.replace('"bc"', '"odom"')
        if name == "r17_feed.py":
            s = s.split("def fixture(")[0]
            s = s.replace(
                "if pub.node_name != owner:",
                'if pub.node_name != ("go2_x5_mujoco_ros" if k=="odom" else owner):',
            )
        if name == "r21_reader.py":
            s = s.split("def inspect_shadow(")[0].replace('msg.data == "WBC"', 'msg.data == "OCS2"')
            s = s.replace(
                "        if k in self.topics:",
                """        if k=="bc":
            raise RuntimeError("base command in arm-only graph")
        if k=="ac" and self.early.entered is None:
            raise RuntimeError("arm command before mode")
        if k in self.topics and self.early.entered is not None and not self.early.closed:
            # The first expected arm command starts the 100 ms partial-feed clock.
            # Odom is continuous in HOME. Before first arm require an independently fresh odom.
            if k=="odom" and not self.watch.latest:
                self.previous_odom=now
                self.queue.put((k,msg,now))
                return
            if k=="ac" and not self.watch.latest and now-getattr(self,"previous_odom",0)>100000000:
                raise RuntimeError("missing live base feedback")""",
            )
            s = s.replace(
                '        if k=="bc":',
                '        if k=="odom" and self.early.entered is None: self.previous_odom=now\n        if k=="bc":',
            )
        emit(name, s)
    # Keep original startup and shutdown. Preserve the base subscription and graph identity checks.
    s = (
        script("native/ros_probe.py")
        .replace('"WBC"', '"OCS2"')
        .replace('self.key("5")', 'self.key("4")')
    )
    s = s.replace(
        'min(self.count["ac"], self.count["bc"])', 'min(self.count["ac"], self.count["odom"])'
    ).replace('"ac", "bc", "policy"', '"ac", "odom", "policy"')
    emit("ros_probe.py", s)
    s = (
        script("native/r1_probe.py")
        .replace('"WBC"', '"OCS2"')
        .replace('"ac", "bc", "policy"', '"ac", "policy"')
    )
    s = s.replace(
        "for i in (1, 2, 3, 4, 5)) or rows[-1][6] != rows[0][6]",
        'for i in (1, 2, 3, 4)) or any(r[5] or r[6] for r in rows) or self.count["bc"]',
    )
    emit("r1_probe.py", s)
    s = old.read_text()
    # Import the private observers before the unchanged provider.
    s = """import sys
from pathlib import Path
here=Path(__file__).resolve().parent
root=here.parents[3]
sys.path[:0]=[str(here),str(root/"scripts"),str(root/"src"),str(root/"src/rua/evaluation")]
import r13_online
sys.path.insert(0,str(here))
""" + s[s.index('"""R22') :]
    s = s.replace("from r21_reader import inspect_shadow", "").replace(
        'TOPICS = {"ac": AC, "bc": BC}', 'TOPICS = {"ac": AC, "odom": "/go2_x5/slam/odom_mocap"}'
    )
    s = (
        s.replace('grant["stage22"] not in ("N1",)', 'grant["stage24"] != "A0"')
        .replace('"SYS0-R22"', '"SYS0-R24"')
        .replace('"online22.py"', '"online24.py"')
        .replace('"5"', '"4"')
    )
    s = s.replace("if pre:provider.fresh(h,time.monotonic())", "provider.fresh(h,time.monotonic())")
    s = (
        s[: s.index("            if self.map21 is not None and self.phase")]
        + s[s.index("        def trajectory22") :]
    )
    s = s.replace(
        'if not self.safety.read("GUARD"):', 'if self.count["bc"] or not self.safety.read("GUARD"):'
    )
    s = s.replace(
        "    captured = {}",
        """    import ros_probe,r1_probe,r21_reader,r17_feed,r22_clock_guard,channels24,early24
    for m in (ros_probe,r1_probe,r21_reader,r17_feed,r22_clock_guard,channels24,early24):
        assert Path(m.__file__).parent==here
    assert not Path("/dev/input").exists() and os.statvfs(os.environ["WBC_ROOT_R8"]).f_flag & os.ST_RDONLY
    captured = {}""",
    )
    emit("online24.py", s)
    (folder / "pin.json").write_text(
        json.dumps({p.name: digest(p) for p in folder.glob("*.py")}, indent=2)
    )


if __name__ == "__main__":
    stage(Path(sys.argv[1]), Path(sys.argv[2]))
