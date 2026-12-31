"""Synthetic packet checks. No XR runtime, plant or decisions needed."""

import json
import math

import pytest

from research.r34.common34 import DeployableObsFilter
from research.r36b.vision import FEED, N_FEEDS, VisionStream

SEED = 191382323


def row(t, x=0.0):
    frame = [0.0] * 52
    frame[:7] = t, 1 + t * 0.01, 1 + t * 0.01, 1000 * t, 2, 1, 1000 + t
    frame[24] = frame[25] = 0.022
    frame[30:38] = x + t * 0.01, 0.89, 0.52, 0.0, 0.01, 0.02, 1.0, 2.0
    frame[44] = 0.22
    frame[48:52] = 1.0, 0.01, 0.0, -0.05
    return tuple(frame)


def test_bitwise_r34_complete_stream_and_clock():
    stream = VisionStream(SEED)
    reference = DeployableObsFilter(SEED)
    samples = []
    for i in range(N_FEEDS):
        frame = row(i)
        x = stream.push(frame, 1000 * i + 3, 1000 * i + 6)
        assert FEED.pack(*x.row) == FEED.pack(*reference.apply(frame))
        assert x.source_tick <= max(0, i - 3)
        assert x.proprio_age_ms == 0 and abs(x.vision_age_ms - 10 * x.lag_ticks) < 1e-8
        assert x.source_visible_ns == 1000 * x.source_tick + 6
        assert abs(math.hypot(*x.row[48:52]) - 1.0) < 1e-12
        if i < 32:
            samples.append(x)
    assert [v.source_tick for v in samples[:5]] == [0, 0, 0, 0, 1]
    assert samples[18].dropped and samples[18].source_tick == 14
    assert samples[18].drop_age_ms == 10.0 and samples[18].vision_age_ms == pytest.approx(40.0)
    assert samples[19].source_tick == 16 and samples[19].drop_age_ms == 0.0
    assert set(samples[18].audit()).isdisjoint({"seed", "vision_seed", "row", "future"})
    json.dumps(samples[18].audit(), allow_nan=False)


def test_overwrite_oracle_and_preserve_command_gate_fields():
    streams = VisionStream(SEED), VisionStream(SEED)
    a = list(row(0))
    b = a.copy()
    b[36:38] = 0.0, 0.0
    left = streams[0].push(tuple(a), 4, 5)
    right = streams[1].push(tuple(b), 4, 5)
    assert left == right
    assert left.row[36:38] == (3.0, 4.0)
    assert left.row[:30] == tuple(a[:30]) and left.row[38:48] == tuple(a[38:48])
    a = list(row(1))
    a[44] = 0.20
    a[2] = a[1] - 0.005
    x = streams[0].push(tuple(a), 1001)
    assert x.row[36] == 0.0 and x.proprio_age_ms == pytest.approx(5.0)
    # True state from this future release is not visible at t=1.
    assert x.row[30:36] == left.row[30:36]


def test_real_packet_gap_and_skipped_policy_calls_are_distinct():
    nominal = VisionStream(SEED)
    sparse = VisionStream(SEED)
    other = VisionStream(SEED)
    for i in range(32):
        a = nominal.push(row(i), 1000 * i)
        c = other.push(row(i, x=0.10), 1000 * i)
        assert c.dropped == a.dropped and c.row[30] - a.row[30] == pytest.approx(0.10)
        if i != 8:
            b = sparse.push(row(i), 1000 * i)
            if i == 9:
                assert b.gap == 1
            if i == 11:
                assert b.missing and not b.dropped and b.source_tick == 7 and b.drop_age_ms == 10.0
            else:
                assert b.row == a.row
    assert nominal.tape_sha256 == sparse.tape_sha256 == other.tape_sha256


def test_no_startup_invention_and_hard_protection():
    s = VisionStream(SEED)
    for i in range(1, 4):
        x = s.push(row(i), 1000 * i)
        assert x.row is None and x.missing and x.source_tick is None
    x = s.push(row(4), 4000)
    assert x.source_tick == 1
    last = list(row(4))
    last[29] = 1
    x = s.push(last, 4010)
    assert x.protected and x.row is None and x.source_tick is None
    with pytest.raises(ValueError):
        s.push(row(5), 5000)


def test_no_duplicate_or_regressing_clock():
    s = VisionStream(SEED)
    s.push(row(0), 100, 110)
    for t, a, v in [
        (0, 100, 110),
        (1, 99, 110),
        (1, 105, 104),
        (1, 104, 109),
        (N_FEEDS, 10000, None),
    ]:
        with pytest.raises(ValueError):
            s.push(row(t), a, v)
    with pytest.raises(ValueError):
        s.push(row(1)[:-1], 1000, 1100)
    assert s.push(row(1), 1000, 1100).tick == 1
