"""Second series: prevent even an old inactive timer target from entering solver storage."""

from adapt29 import source as original


def source():
    s = original()

    def patch(old, new):
        nonlocal s
        assert s.count(old) == 1, old
        s = s.replace(old, new)

    a = s.index("            # Only send")
    b = s.index("        else:\n            if state!=2:", a)
    s = (
        s[:a]
        + """            assert single and len(msg.state_trajectory[0].value)==7
            record("parked",epoch,n,msg.time_trajectory[0],list(msg.state_trajectory[0].value))
            return
"""
        + s[b:]
    )
    patch(
        "        w = msg.plan_target_trajectories",
        """        w = msg.plan_target_trajectories
        if state==2 and len(policies)==first:
            assert len(w.time_trajectory)==1 and len(w.state_trajectory[0].value)==7
            record("observed_reset",epoch,n,msg.init_observation.time,w.time_trajectory[0],owner.target_has_base)
            assert abs(msg.init_observation.time-w.time_trajectory[0])<1e-6
            assert not owner.has_goal() and not owner.trajectory_started and not requests
            # Cache denotes the dimensions of the solver's target. Update only
            # after the real reset payload has been observed in a live policy.
            owner.target_has_base=False""",
    )
    patch(
        '        local.send(struct.pack("15d", epoch, now, len(commands), *u))',
        """        if len(policies)<=first:
            record("no_reset_yet",epoch,n,len(commands))
            return
        local.send(struct.pack("15d", epoch, now, len(commands), *u))""",
    )
    patch(
        "                    and not owner.target_has_base\\n".replace("\\n", "\n"),
        """                    and owner.base_goal is None and not owner.trajectory_started
""",
    )
    patch("        if state==2 and (n<=550 or n%10==0):", "        if state==2 and n<=550:")
    patch(
        "            except BlockingIOError:\n                assert clock() - last",
        """            except BlockingIOError:
                if (expected==1500*int(env["ROUNDS"])+extra and state==3 and
                    Path("markers.csv").read_text().endswith(",simulation_end\\n")):
                    record("recorded_end",expected)
                    break
                assert clock() - last""",
    )
    # Keep solving and applying in real time. Ignore no command and change no age limit.
    patch(
        "            if agent and n in (6280,6318,6320,7019,7082,7282):",
        "            if agent and n in (6280,6318,6320,7019,7081,7082,7282,7490):",
    )
    compile(s, "barrier.py", "exec")
    return s
