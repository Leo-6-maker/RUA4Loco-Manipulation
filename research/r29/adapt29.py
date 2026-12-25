"""Assemble a versioned experiment from the local R28 runner, never the installed files."""

from pathlib import Path

here = Path(__file__).parent


def source():
    s = (here.parent / "r28/ros28.py").read_text()

    def patch(old, new):
        nonlocal s
        assert s.count(old) == 1, old
        s = s.replace(old, new)

    patch(
        "    from geometry_msgs.msg import PoseStamped",
        "    from guard29 import Binding,FinalGate\n    from session29 import Contract, ScriptAgent, toward",
    )
    s = s[: s.index("    topic = ")] + "    goal=None\n" + s[s.index("    clock = ") :]
    patch("== int(study == 7)", "== 0")
    patch("== int(study == 14)", "== 0")
    s = (
        s[: s.index("                if goal and not sent")]
        + (here / "static.inc").read_text()
        + s[s.index("            if op and epoch and state == 2:") :]
    )
    patch(
        "    paths = []",
        """    op=env["OP"]
    import gc
    gc.collect()
    gc.disable()
    queued=[]
    agent=None
    history=[]
    witness=[]
    flow=[]
    guard=None
    emit=owner._send
    def deliver(msg):
        single=len(msg.time_trajectory)==1
        if not owner.reference_enabled:
            # Only send current inactive holds in the inactive epoch. Quiesce
            # well before reset. This has no effect on the local HOLD servo.
            if state==2 or (epoch==0 and (-32<=n<0 or n>=1468)):
                record("retired-hold",epoch,n,msg.time_trajectory[0])
                return
            assert single and len(msg.state_trajectory[0].value)==7
        else:
            if state!=2:
                record("retired-window",epoch,n)
                return
            assert not single and paths and not requests and exclusive()
            if not fresh_enough(row):
                record("not_fresh",n,clock()-row[3],clock()-commands[-1][0],clock()-policies[-1][0],owner.observation.time-owner.ee_time,row[86])
                assert not queued
                queued.append((clock(),epoch,len(paths),msg))
                return
            assert abs(owner.observation.time-msg.time_trajectory[0])<.03
            # Bound the actual window about its authorized, fixed measurement.
            anchor=history[paths[-1][1]+100][:3] if False else release_anchor[-1]
            assert all(len(v.value)==14 and math.dist(v.value[:3],anchor)<=.010001 and
                math.dist(v.value[7:],paths[-1][-1][7:])<1e-6 for v in msg.state_trajectory[1:])
            assert len(msg.state_trajectory[0].value)==14 and math.dist(msg.state_trajectory[0].value[:3],anchor)<=.010001
            assert math.dist(row[77:80],anchor)<=.020 and owner.observation.time>=msg.time_trajectory[0]-.000001
            flow.append([clock(),epoch,n,len(paths),msg.time_trajectory[0],msg.time_trajectory[-1],list(msg.state_trajectory[-1].value)])
        emit(msg)
    owner._send=deliver
    release_anchor=[]
    paths = []""".replace("history[paths[-1][1]+100][:3] if False else ", ""),
    )
    patch("    def offer(n, row):", "    def offer(n, row, reverse=False):")
    patch(
        '        if op in ("R", "Z", "Q", "Y") and n > 1000:',
        """        if reverse:
            amount=-3
            end[2]=old[2]-.003
        elif op in ("R", "Z", "Q", "Y", "D") and n > 1000:""",
    )
    patch('else (-3 if op in ("D", "A") else 0)', "else 0")
    patch(
        'if op == "Q" or math.dist(xyz, target) <= 0.008:',
        'if op == "Q" or (op!="D" and math.dist(xyz,target)<=.008):',
    )
    patch(
        "if math.dist(old[:3], end[:3]) < 0.0004:",
        'if op!="D" and math.dist(old[:3],end[:3]) < .0004:',
    )
    patch(
        "        gap = math.dist(old[:3], xyz)",
        """        if n>1000 and op=="D":
            end[3:7]=toward(old[3:7],policies[0][5][3:7],.026)
        gap = math.dist(old[:3],xyz)""",
    )
    patch(
        "            pts.append(wp(v, i * 0.05))",
        """            if n>1000 and op=="D":
                v[3:7]=toward(old[3:7],policies[0][5][3:7],.026*u**3*(10-15*u+6*u*u))
            pts.append(wp(v,i*.05))""",
    )
    patch(
        "not owner.has_goal() or len(set(v[4] for v in policies[first:] if v[5] == old)) < 2",
        """owner.has_goal() or guard is None or guard.flight or not ready or len(set(v[4] for v in policies[first:] if v[5] == old))!=1""",
    )
    patch("tail = samples[-761:-60]", "tail = samples[-(n-prev_n+1):-(n-prev_n-700)]")
    patch(
        "        paths.append([clock(), n, amount, old, doc, end])",
        """        release_anchor.append(tuple(xyz))
        paths.append([clock(), n, amount, old, doc, end])""",
    )
    patch(
        "        w = msg.plan_target_trajectories",
        """        w = msg.plan_target_trajectories
        if state==2 and (n<=550 or n%10==0):
            # Save early and periodic policy arm position for independent interpolation against commands.
            witness.append([len(policies),epoch,clock(),msg.init_observation.time,list(msg.time_trajectory),
                [list(x.value[6:]) for x in msg.state_trajectory[:26]]])""",
    )
    patch(
        "            feed(s)",
        """            history.append([*xyz,*row[81:84],row[80]])
            feed(s)""",
    )
    patch(
        "                    first = len(policies)",
        """                    first = len(policies)
                    ready=False""",
    )
    patch(
        "            if op and epoch and state == 2:",
        (here / "decide.inc").read_text() + "            if op and epoch and state == 2:",
    )
    patch(
        "                if n == 1000 or (paths and n == 1000 + 760 * len(paths) and n < 1000 + extra):",
        """                if n==1000 or (paths and n==1000+760*len(paths) and n<1000+extra and not (agent and n>=6320)):""",
    )
    patch(
        '            ("paths", paths),',
        """            ("paths", paths),("flow",flow),("witness",witness),("history",history),""",
    )
    patch(
        '            Path(key + ".json").write_text(json.dumps(value, allow_nan=False))',
        '            Path(key+".json").write_text(json.dumps(value,allow_nan=False,separators=(",",":")))',
    )
    patch(
        "            if n == 1015 + epoch * extra:",
        """            if queued:
                queued_at,lease,index,msg=queued[0]
                if state!=2 or epoch!=lease:
                    record("cancel_queued",n)
                    queued.clear()
                else:
                    assert clock()-queued_at<.020 and index==len(paths)
                    if fresh_enough(row):
                        queued.clear()
                        deliver(msg)
            if n == 1015 + epoch * extra:""",
    )
    patch(
        "                    active = policies[-1][5]",
        """                    if not fresh_enough(row):
                        record("lag",n,clock()-row[3],clock()-commands[-1][0],clock()-policies[-1][0],owner.observation.time-owner.ee_time)
                    active = policies[-1][5]""",
    )
    compile(s, "ros29.py", "exec")
    return s
