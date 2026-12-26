"""Immutable allocation, time in centiseconds. Each pair has a unique initialization."""

import random

from trials import save, spec, y


def generate():
    rng = random.Random(31017)
    studies = {
        "primary": ("z", [10, 45, 140, 220, 275, 396, 470, 590, 780, 1130, 1440, 1880]),
        "challenge": ("z", [2170, 2460, 2760]),
        "via": ("via", [60, 397, 750, 1680]),
        "wall": ("z", [610]),
    }
    pool = [
        (ph, shift)
        for ph in range(4)
        for shift in range(-40, 41, 2)
        if (ph, shift) not in {(1, 8), (0, -30), (2, 22), (3, 12), (1, -16), (0, 0)}
    ]
    rng.shuffle(pool)
    result = {}
    for name, (task, waits) in studies.items():
        rows = result[name] = []
        for i, w in enumerate(waits):
            ph, sh = pool.pop()
            for arm in rng.sample("FVRKS", 5):
                rows.append(spec(f"{name[0]}{i:02}", ph, sh, w, arm, task, name == "wall"))
    rows = result["authority"] = []
    for i, task in enumerate(["renew", "change", "expire"]):
        ph, sh = pool.pop()
        rows.append(spec(f"u{i}", ph, sh, 80, "R", task))
    return result


if __name__ == "__main__":
    save(y / "matrix.json", generate())
