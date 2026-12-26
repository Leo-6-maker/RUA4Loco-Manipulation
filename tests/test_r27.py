import json
from dataclasses import replace

import pytest

from rua.harness.session_tools import Observation, Session, definitions, model_step


def new():
    sent = []
    s = Session(lambda *args: sent.append(args), stop_tick=1500)
    obs = Observation(0, 42, (0.36, 0.0, 0.57), 1, 0, "idle", 0.0, "OCS2")
    assert s.update(obs)
    args = dict(key="a", version=1, start=10, observed=0, z_m=0.004, frame="origin_world")
    return s, sent, obs, args


def test_cache_and_measured_completion():
    s, sent, x, a = new()
    assert s.call("submit_skill", **a)["status"] == "requested"
    assert s.call("submit_skill", **a)["duplicate"]
    assert s.call("verify", key="a")["status"] == "requested"
    assert s.call("submit_skill", **dict(a, z_m=0))["status"] == "conflict"
    assert len(sent) == 1
    assert s.update(replace(x, tick=10, producer_ns=120, admitted=1, effect="moving"))
    assert s.call("submit_skill", **dict(a, observed=10, key="b", start=500))["status"] == "pending"
    assert s.call("verify", key="a")["status"] == "running"
    assert s.update(
        replace(x, tick=370, producer_ns=1000, admitted=1, effect="missed", peak_m=0.0006)
    )
    assert s.call("verify", key="a")["status"] == "missed"


def test_replacement_and_release():
    s, sent, x, a = new()
    s.call("submit_skill", **a)
    assert s.call("cancel", key="r", version=1)["status"] == "revocation_requested"
    assert s.call("submit_skill", **dict(a, key="b"))["status"] == "old_version"
    assert s.update(replace(x, tick=1, producer_ns=60, version=2))
    assert s.call("verify", key="a")["status"] == "retired"
    assert not s.update(replace(x, tick=2, producer_ns=80))
    assert (
        s.call("submit_skill", **dict(a, key="b", version=2, observed=1))["status"] == "requested"
    )
    assert len(sent) == 3
    s.call("release", key="c", version=2)
    assert s.call("submit_skill", **dict(a, key="d", version=2))["status"] == "closed"


@pytest.mark.parametrize(
    "change",
    [
        dict(z_m=0.1),
        dict(z_m=float("nan")),
        dict(version=True),
        dict(frame="guess"),
        dict(observed=-9),
        dict(observed=1),
        dict(start=1201),
        dict(start=0),
        dict(extra=1),
        dict(key=""),
    ],
)
def test_invalid_calls(change):
    s, events, _, a = new()
    assert s.call("submit_skill", **(a | change))["status"] != "requested"
    assert not events


def test_no_model_provider_dependency():
    s, events, _, a = new()
    h = []

    def wrap(messages, tools):
        assert not messages and len(tools) == len(definitions())
        return dict(
            choices=[
                dict(
                    message=dict(
                        role="assistant",
                        tool_calls=[
                            dict(
                                id="t", function=dict(name="submit_skill", arguments=json.dumps(a))
                            )
                        ],
                    )
                )
            ]
        )

    assert model_step(wrap, h, s.call) is None
    assert h[1]["role"] == "tool" and len(events) == 1


def test_repeated_observation_no_effect():
    s, sent, x, a = new()
    assert not s.update(x)
    assert not s.update(replace(x, tick=2, producer_ns=108, peak_m=float("nan")))
    assert s.call("verify", key=a["key"]) == {"status": "unknown"}
    assert not sent


def test_provider_text_is_never_evidence():
    from rua.harness.tool_agent import ToolAgent

    s, sent, _, _ = new()
    agent = ToolAgent(
        lambda **_: {"choices": [{"message": dict(role="assistant", content="done")}]},
        "demo",
        ["one"],
    )
    assert agent.run(s.call)["status"] == "unconfirmed"
    with pytest.raises(RuntimeError):
        agent.turn(s.call)
    assert not sent


def test_provider_turn_limit_and_unresolved_writer():
    from rua.harness.tool_agent import ToolAgent

    s, _, _, a = new()

    def offline(*args):
        raise TimeoutError()

    s.write = offline
    with pytest.raises(TimeoutError):
        s.call("submit_skill", **a)
    assert s.call("submit_skill", **a)["duplicate"]
    assert s.call("submit_skill", **dict(a, key="b"))["status"] == "pending"
    assert ToolAgent(None, "demo", ["a"]).run(s.call, max_turns=0)["status"] == "unconfirmed"


def test_wrong_shape_and_multiple_calls():
    s, sent, _, _ = new()
    for calls in [[{}, {}], [{"function": dict(name="submit_skill", arguments="[]")}]]:
        with pytest.raises(ValueError):
            model_step(
                lambda calls=calls, **_: {"choices": [{"message": dict(tool_calls=calls)}]},
                [],
                s.call,
            )
    assert not sent
