"""E005-only perturbations on the existing MuJoCo backend. No controller or pose edits."""


class Perturbations:
    def __init__(self, spec):
        self.spec = spec
        self.fired = set()
        self.events = []

    def before(self, b):
        body = b.model.body("cube").id
        b.data.xfrc_applied[body, :] = 0
        name = b.pending.request.skill_name
        for i, (skill, tick, kind, amount, repeat) in enumerate(self.spec):
            if skill != name or b.tick + 1 != tick or (i in self.fired and not repeat):
                continue
            self.fired.add(i)
            onset = dict(
                index=i,
                skill=name,
                tick=tick,
                kind=kind,
                amount=amount,
                time=b.data.time,
                before=b.data.qvel[9:12].tolist(),
            )
            if kind in ("limit", "open"):
                for u in b.trace[b.tick :]:
                    u[7:] = amount if kind == "open" else u[7:].clip(max=amount)
            elif kind in ("push_x", "push_y"):
                force = amount * b.model.body_mass[body] / b.capabilities.dt
                b.data.xfrc_applied[body, int(kind == "push_y")] = force
                onset["force_N"] = float(force)
            else:
                raise ValueError(kind)
            self.events.append(onset)
        return True
