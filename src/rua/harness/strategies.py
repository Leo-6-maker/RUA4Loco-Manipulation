"""Matched policy runners. Use public state and Runtime's calls and counters only."""

from dataclasses import asdict

from rua.harness.adaptive import choose, release_alert


def arguments(name):
    return {} if name in ("observe", "retract") else {"object_id": "red_cube"}


def outcome(rt, name, policy, observe):
    result = rt.run_skill(name, arguments(name))
    if policy not in ("repeat", "observe_retry", "adaptive"):
        return result.ok
    while True:
        alert = (
            policy == "adaptive" and result.ok and name == "retract" and release_alert(observe())
        )
        if not alert and (result.ok or not result.retryable):
            return result.ok
        if alert:
            rt.log("release_alert", state=asdict(observe()))
        if rt.retries >= rt.config.max_retries or len(rt.results) >= rt.config.max_calls:
            rt.log("budget_exhausted", pending=name)
            return False
        rt.retries += 1
        cause = result.failure_code or "release_alert"
        if policy == "adaptive":
            waits = 0
            while True:
                state = observe()
                actions = choose(state, name, waits, rt.config.max_calls - len(rt.results))
                rt.log("recovery", cause=cause, actions=actions, state=asdict(state), retry=name)
                if not actions:
                    rt.log("declined", pending=name)
                    return False
                if actions != ("observe",):
                    break
                result = rt.call("observe", {})
                if not result.ok:
                    return False
                waits += 1
        else:
            actions = ("observe", name) if policy == "observe_retry" else (name,)
            if len(rt.results) + len(actions) > rt.config.max_calls:
                rt.log("budget_exhausted", pending=name)
                return False
            rt.log("recovery", cause=cause, actions=actions, retry=name)
        for action in actions:
            result = rt.call(action, arguments(action))
            if not result.ok:
                break


def execute(rt, task, policy, observe):
    for name in task:
        if not outcome(rt, name, policy, observe):
            return False
    return True
