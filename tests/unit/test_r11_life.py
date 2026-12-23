"""Fail closed even if launch succeeds and command publishers have no listeners."""

import pytest


def test_output_proof(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    from r11_life import TOPIC, silent
    from r11_stream import PORTS

    assert len(set(PORTS)) == 11
    ctf = dict(
        discard_zero=True,
        remaining=0,
        unmatched_rcl_join_by_message={},
        counts={"ros2:rcl_node_init": 2},
        publishers=["/r11/target", "/r11/planned_path", "/r11/base_planned_path", TOPIC],
        rcl_publishes={TOPIC: 300},
        rmw_publish={TOPIC: 300},
        subscriptions=[TOPIC],
        rmw_take={TOPIC: 261},
    )
    silent(ctf)
    for bad in (
        dict(discard_zero=False),
        dict(remaining=1),
        dict(rmw_publish={"/r11/target": 1}),
        dict(rcl_publishes={"/r11/base_planned_path": 1}),
        dict(rmw_take={"/r11/ee_state": 1}),
    ):
        with pytest.raises(ValueError):
            silent(ctf | bad)
    logs = ctf | dict(
        rcl_publishes={TOPIC: 300, "UNKNOWN": 2},
        rmw_publish={TOPIC: 300, "/rosout": 2},
        unmatched_rcl_join_by_message={"/rosout": 2},
    )
    silent(logs)
    for target in ("/r11/target", "NON_RCL", "/r11/planned_path"):
        with pytest.raises(ValueError):
            silent(logs | dict(unmatched_rcl_join_by_message={target: 2}))
    with pytest.raises(ValueError):
        silent(logs | dict(rmw_publish={TOPIC: 300, "/rosout": 1}))
