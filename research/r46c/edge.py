"""Trajectory diagnostics independent of the historical 'midgap' policy label."""

from .onset import STATE, read_at


def mm(x):
    return round(1000 * x, 4)


def geometry(rows):
    """World coordinates. Centre margins, not full-body or cube clearance."""

    def at(pred):
        return next((j for j, r in enumerate(rows) if pred(r)), None)

    off = at(lambda r: r[59] == 0)
    impact = at(lambda r: int(r[61]) & 1)
    floor = at(lambda r: int(r[61]) & 2)
    w = rows[: floor + 1] if floor is not None else rows
    peak = max(r[50] for r in w)
    out = dict(
        x0=mm(rows[0][49]),
        base_x0=mm(rows[0][8]),
        tcp_dx100=mm(rows[50][15] - rows[0][15]),
        base_dx100=mm(rows[50][8] - rows[0][8]),
        vx100=mm(rows[50][56]),
        dx100=mm(rows[50][49] - rows[0][49]),
        max_y_until_floor=mm(peak),
        x420=mm(rows[210][49]),
        y420=mm(rows[210][50]),
    )
    for name, j in (("off", off), ("impact", impact), ("floor", floor)):
        if j is not None:
            r = rows[j]
            out.update(
                {
                    name + "_ms": 2 * j,
                    name + "_mx": mm(r[49] - 0.390),
                    name + "_my": mm(0.220 - r[50]),
                    name + "_vx": mm(r[56]),
                }
            )
    if floor is not None:
        out["floor_region"] = (
            "gap"
            if 0.22 < rows[floor][50] < 0.68
            else "A_side"
            if rows[floor][50] <= 0.22 and rows[floor][49] < 0.39
            else "other"
        )
    return out


def read_edge(states, k):
    # 2 s following SL. A later fall belongs to downstream analysis.
    return geometry([read_at(states, STATE, i) for i in range(k, k + 1001)])
