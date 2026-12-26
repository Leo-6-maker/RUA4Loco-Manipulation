from research.r35b.b4 import clocks as c


def state(pad=0, support=4, height=0.52, speed=0):
    r = [0.0] * 64
    r[49:52] = (*c.GOAL, height)
    r[59], r[61], r[56] = pad, support, speed
    return r


def test_earliest_and_last_windows_are_independent(monkeypatch):
    monkeypatch.setattr(c, "ORIGIN", 0)
    monkeypatch.setattr(c, "LIMIT", 110)
    lift = state(3, 0, 0.58)
    rows = [lift] + [state()] * 100 + [state(speed=0.015)] * 9
    r = c.windows(rows)
    assert r["window_end"] == 101 and r["window_last"] == 100 and not r["placed_at42"]
    assert c.windows(rows[:100])["placed_at42"] is None
    assert c.windows(rows[:100])["window_end"] is None
    assert c.windows([state(3, 4, 0.58)] + [state()] * 109)["window_end"] is None
    assert (
        c.windows([state(3, 0, 0.52), state(height=0.58)] + [state()] * 108)["window_end"] is None
    )
    assert c.windows([state()] * 109 + [lift])["window_end"] is None


def test_reverse_schedule_and_censor():
    def row(s, y):
        return dict(
            stage="B3",
            scheduler=s,
            pair_id="pair",
            first_conflict_withdraw_tick=None,
            **{k + "_ms": y for k in c.INTERVALS},
        )

    a = row("R0", 500)
    b = dict(row("R1", 400), claim_ms=None)
    (pair,) = c.pair_deltas([b, a])
    assert pair["desc_rx_interval_ms"] == -100
    assert pair["close_rx_interval_ms"] == 0
    assert pair["claim_interval_ms"] is None
