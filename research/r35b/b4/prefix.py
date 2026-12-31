"""B4.3 descriptive comparison. Read only. No simulator or transport.

Prefix ends on the selected proposal, before its local write verdict. At k =
5750+5*t the plant publishes FEED before draining packets or solving. Compare
completed rows [0,k), plus k's pre-drain physical fields and visible feedback.
Pure solve durations and wall clocks have separate provenance, never rounded
into simulator time. Full public evidence validation precedes normalization.
"""

import hashlib
import json
import sqlite3
import struct
from itertools import zip_longest
from pathlib import Path

from rua.harness.mobile import MobileRequest

from .. import b13_evidence as evidence
from .. import judge
from ..b2.intake import ORIGIN, digest, load, require
from ..b2.provider import provider
from . import descent as ds

# R34 plant34.cpp row[2:4] (mode/sequence) and [39:49] (effort/encoder)
# can include same-step effects. Mode before drain is also in FEED.
PRE = (0, 1, *range(4, 39), *range(49, 63))
STATE = tuple(range(63))
CONTROL = (0, 1, 2, *range(4, 24))
VISIBLE = (0, 1, 2, *range(4, 52))


def _pack(row, cols):
    return struct.pack(f"<{len(cols)}d", *(row[k] for k in cols))


def _canonical(row):
    return json.dumps(row, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()


def _summary(a, b, fields=None):
    """Bitwise equality. Report the earliest missing or unequal row and column."""
    hashes = [hashlib.sha256(), hashlib.sha256()]
    first = None
    for i, pair in enumerate(zip_longest(a, b)):
        encoded = []
        for h, v in zip(hashes, pair, strict=True):
            if v is not None:
                data = v if fields else _canonical(v)
                h.update(len(data).to_bytes(4, "little") + data)
                encoded.append(data)
        if first is not None or (len(encoded) == 2 and encoded[0] == encoded[1]):
            continue
        first = {"row": i}
        if None in pair:
            first.update(field="length", left=len(a), right=len(b))
        elif fields:
            x, y = pair
            for j, c in enumerate(fields):
                off = 8 * j
                if x[off : off + 8] != y[off : off + 8]:
                    first.update(
                        field=c,
                        left=struct.unpack_from("<d", x, off)[0],
                        right=struct.unpack_from("<d", y, off)[0],
                    )
                    break
        else:
            x, y = pair
            field = next(k for k in x if _canonical(x[k]) != _canonical(y[k]))
            first.update(field=field, left=x[field], right=y[field])
    return dict(
        equal=first is None and bool(a),
        first=first,
        counts=[len(a), len(b)],
        sha256=[h.hexdigest() for h in hashes],
    )


def _physical(states, controls, tick):
    k = ORIGIN + 5 * tick
    require(len(states) > k and len(controls) > 2 * (k // 5), "short physical prefix")
    # judge._records validated exact sample indices and monotonic order.
    return dict(
        states=[_pack(r, STATE) for r in states[:k]],
        pre_drain=[_pack(states[k], PRE)],
        controls=[_pack(r, CONTROL) for r in controls[: 2 * (k // 5)]],
    )


def _authority(s, tick, packet):
    """Require the actual owner within each run, compare its role across runs."""
    cid, epoch = map(int, packet[1:3])
    entry = next(x for x in s.journal.entries() if x["request"] == cid)
    require(
        s.initial_owner == entry["owner"]
        and entry["owner"]
        and entry["epoch"] == epoch
        and entry["session"] == s.session_id
        and entry["tick"] == tick,
        "owner mismatch",
    )
    return dict(cid=cid, role="initial_xr_owner", epoch=epoch)


def _logic(s, target):
    """Recompute prefix hashes before EACH disposition, not just at the target."""
    cutoff = target["tick"]
    veto, _ = ds.frozen._transactions(s)
    policy = provider(MobileRequest(s.task_id))
    fsm, authority, observed, gates = [], [], [], []
    chain = b""
    for row, d in zip(ds.frozen._select(s), s.decisions, strict=True):
        t, _, decided, _, packet = d
        observed.append(dict(tick=t, epoch=int(row[5])))
        before = ds.frozen._state(policy)
        staged, policy, proposal = ds._step(policy, row, veto.get(t))
        stage = ds.frozen._state(staged)
        chain = ds._chain(chain, t, before, proposal, stage)
        fsm.append(
            dict(
                tick=t,
                pre=before,
                phase=staged.phase,
                proposal=ds.frozen.PACKET.pack(*proposal).hex(),
                staged=stage,
            )
        )
        if packet[0]:
            authority.append(_authority(s, t, packet))
        if t == cutoff:
            require(chain.hex() == target["fsm_prefix_sha256"], "proposal digest mismatch")
            break
        if packet[0]:
            g = s.checks[int(packet[1])]
            require(
                g["owner"] == g["active_owner"] == g["host_owner"] == s.initial_owner, "gate owner"
            )
            gates.append(
                {
                    k: g[k]
                    for k in (
                        "proposal_tick",
                        "latest_tick",
                        "epoch",
                        "current_epoch",
                        "prior_id",
                        "prior_seen",
                        "seen_tick",
                        "active_cmd",
                        "arm_busy",
                        "state",
                        "reason",
                    )
                }
            )
    else:
        raise ValueError("target not observed")
    require(not any(f["ns"] <= decided for f in s.fences), "fence inside prefix")
    rows = [r for (r, _), ns in zip(s.rows, s.visibility_ns, strict=True) if ns <= decided]
    complete = [r[0] for r in rows] == list(range(cutoff + 1))
    return dict(
        fsm=fsm,
        authority=authority,
        observed=observed,
        gates=gates,
        visible=[_pack(r, VISIBLE) for r in rows],
    ), complete


def _actions(records, target, packets):
    """Exclude assigned receive delay. Keep vetoes, rejected and ineffective actions.

    Compare through the first committed GRIP. Relative tick and request ordinal
    remove differing session origins. Preserve epoch. Separate changed payloads
    from changes in discrete actions and relative decision times.
    """
    steps = []
    complete = False
    for r in records:
        if r["tick"] < target["tick"] or (not r["op"] and r["phase_in"] == r["phase_out"]):
            continue
        if r["phase_in"] == ds.CLOSE and r["phase_out"] != ds.CLOSE:
            break
        event = r.get("event")
        if r["op"] and (
            event in (None, "missing")
            or r.get("level") == "unknown"
            or (event != "withdrawn" and not r.get("level"))
        ):
            break
        payload = None
        if r["op"]:
            packet = packets[r["cid"]]
            payload = struct.pack("<9d", *packet[3:]).hex()
        steps.append(
            dict(
                tick=r["tick"] - target["tick"],
                op=r["op"],
                rx_delta=r["rx_tick"] - target["tick"]
                if r.get("rx_tick") is not None and r["tick"] != target["tick"]
                else None,
                apply_delta=r["apply_step"] - ORIGIN - 5 * target["tick"]
                if r.get("apply_step") is not None and r["tick"] != target["tick"]
                else None,
                relative_id=r["cid"] - target["cid"] if r["op"] else None,
                epoch=r["epoch"],
                phase=r["phase_out"],
                event=event,
                level=r.get("level"),
                veto=r.get("reason"),
                payload=payload,
            )
        )
        if r["phase_in"] == ds.CLOSE and r["op"] == 3 and not r["rolled_back"]:
            complete = True
            break
    return steps, complete


def _read(folder, ordinal):
    folder = Path(folder).absolute()
    trace = ds.replay(folder)
    target = next((x for x in trace["decisions"] if x["ordinal"] == ordinal), None)
    require(target is not None, "target absent")
    b = load(folder / "binding.json")
    require(
        b["async_rt"] is True and b["transport"] == "xr" and b["transport_id"],
        "expected asynchronous XR",
    )
    data = load(folder / "result.json")
    # replay already independently recomputed score and verified the archive.
    s, _ = evidence.verify_public(folder, data, data["score"], dict(b, pair_id=True))
    states, controls, events = judge._records(folder)
    streams, complete = _logic(s, target)
    streams.update(_physical(states, controls, target["tick"]))
    streams["receipts"] = [
        {k: v for k, v in x.items() if k != "mono_ns"}
        for x in events
        if int(x["tick"]) < target["tick"]
    ]
    packets = {int(p[1]): p for *_, p in s.decisions if p[0]}
    steps, closed = _actions(trace["decisions"], target, packets)
    seal = digest(folder / "hashes.json")
    require(trace["summary"]["seal"] == seal, "changing archive")
    return dict(
        streams=streams,
        steps=steps,
        closed=closed,
        session=s.session_id,
        xr_session=b["transport_id"],
        metadata=dict(
            run_id=folder.name,
            seal=seal,
            target_tick=target["tick"],
            cid=target["cid"],
            epoch=target["epoch"],
            fsm_prefix_sha256=target["fsm_prefix_sha256"],
            visibility_complete=complete,
            action_complete=closed,
        ),
    )


def _effect(left, right):
    a, b = left["steps"], right["steps"]
    complete = left["closed"] and right["closed"]

    def diff(excluded):
        def select(actions):
            return [{k: v for k, v in r.items() if k not in excluded} for r in actions]

        x, y = select(a), select(b)
        first = _summary(x, y)["first"]
        if first is not None and first["field"] == "length" and not complete:
            return None, None
        if first:
            i = first["row"]
            first.update(
                left_action=x[i] if i < len(x) else None, right_action=y[i] if i < len(y) else None
            )
            return True, first
        return (False if complete else None), None

    action, first = diff({"payload"})
    discrete, structural = diff({"payload", "tick", "rx_delta", "apply_delta"})
    _, payload = diff(
        {
            "rx_delta",
            "apply_delta",
            "tick",
            "op",
            "relative_id",
            "epoch",
            "phase",
            "event",
            "level",
            "veto",
        }
    )
    return dict(
        action_changed=action,
        first_action_difference=first,
        discrete_changed=discrete,
        first_discrete_difference=structural,
        first_payload_difference=payload,
    )


def compare(left: Path, right: Path, ordinal: int) -> dict:
    """No treatment claim on unscorable or nonmatching pairs.

    Each metadata seal must additionally match the outer one-use launch ledger.
    No task, session, process or opaque owner ID is compared across trials.
    Within each trial IDs must bind exactly. Numeric H1 IDs are deterministic
    from the shared seed and preserved until the target.
    """
    require(type(ordinal) is int and ordinal in (2, 5), "outside B4 design")
    results = []
    meta = []
    for folder in (left, right):
        try:
            side = _read(folder, ordinal)
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            IndexError,
            StopIteration,
            sqlite3.Error,
            struct.error,
            RuntimeError,
        ) as exc:
            results.append(None)
            meta.append(dict(run_id=Path(folder).name, error=f"{type(exc).__name__}: {exc}"))
        else:
            results.append(side)
            meta.append(side["metadata"])
    report = dict(
        ordinal=ordinal,
        cells=meta,
        matched=False,
        streams={},
        action_changed=None,
        first_action_difference=None,
        discrete_changed=None,
        first_discrete_difference=None,
        first_payload_difference=None,
    )
    a, b = results
    if a is None or b is None:
        return dict(report, status="insufficient_evidence")
    if (
        a["session"] == b["session"]
        or a["xr_session"] == b["xr_session"]
        or any(meta[0][k] == meta[1][k] for k in ("run_id", "seal"))
    ):
        return dict(report, status="duplicate_identity")
    formats = {"states": STATE, "controls": CONTROL, "pre_drain": PRE, "visible": VISIBLE}
    streams = {k: _summary(v, b["streams"][k], formats.get(k)) for k, v in a["streams"].items()}
    complete = all(item["visibility_complete"] for item in meta) and all(
        min(st["counts"]) > 0 for st in streams.values()
    )
    same = complete and all(st["equal"] for st in streams.values())
    return dict(
        report,
        matched=same,
        streams=streams,
        status="matched" if same else ("conditional" if complete else "incomplete_visibility"),
        **_effect(a, b),
    )
