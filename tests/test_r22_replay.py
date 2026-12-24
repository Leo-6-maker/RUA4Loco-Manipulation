"""Only data fixtures. No ROS node or controller."""

import pytest


def test_raw_succession(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    from r22_replay import replay

    rows = [
        dict(
            event="COMMIT",
            key=k,
            wall=200,
            lo=1,
            hi=2,
            dds=200,
            header=None,
            seq=1,
            ns=3,
            source=1,
            gid=k,
        )
        for k in ("ac", "bc")
    ]
    rows.append(dict(event="ARM", ns=5, epoch="e", gids={"ac": "ac", "bc": "bc"}))
    for t in [6, 7]:
        rows.append(
            dict(
                event="WATCH",
                ns=t,
                ages=dict(ac=t - 1, bc=t - 1),
                real_ages=dict(ac=2, bc=2) if t == 6 else dict(ac=-1, bc=-1),
                seq=dict(ac=1, bc=1),
            )
        )
    rows.append(dict(event="TRIP", reason="stale or child exit", ns=8, request_return=10, due=None))
    out = replay(rows, "e", lambda t: True)
    assert [x["decision"] for x in out] == [True, False]
    assert [x["stop"] for x in out] == [0, 1]
    assert out[-1]["called_alive"] is False
    with pytest.raises(ValueError):
        replay(rows[:-1], "e", lambda t: True)
    late = dict(rows[1], seq=2, dds=205, lo=11, hi=12, ns=13, wall=205, source=11)
    assert replay([*rows, late, dict(event="HOLD", ns=14)], "e", lambda t: True) == out
    rows[3]["real_ages"]["ac"] += 1
    with pytest.raises(ValueError):
        replay(rows, "e", lambda t: True)
