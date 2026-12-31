from dataclasses import replace

from rua.core.types import (
    BackendCapabilities,
    FailureCode,
    HarnessConfig,
    ObjectState,
    Observation,
    Pose,
    RobotState,
    Step,
)
from rua.harness.runtime import Runtime


class FrozenSensor:
    capabilities = BackendCapabilities(frozenset({"observe", "lift"}), 0.01, 1, 1)
    current = Observation(
        1.0,
        RobotState(Pose(0), Pose(0.3), 0.02),
        {"cube": ObjectState(Pose(0.3), True, 0)},
        Pose(0.4),
        1.0,
    )

    def observe(self):
        return self.current

    def start(self, command):
        self.command = command

    def cancel(self):
        pass

    def step(self):
        self.current = replace(
            self.current, timestamp=1.01, objects={"cube": ObjectState(Pose(0.3, 0, 0.08), True, 0)}
        )
        return Step(completed=True)


def test_frozen_sensor_does_not_verify():
    result = Runtime(FrozenSensor(), HarnessConfig(max_obs_age_s=0.025)).call(
        "lift", {"object_id": "cube", "height": 0.08}
    )
    assert result.failure_code == FailureCode.STALE_OBSERVATION
    assert not result.effect_verified


def test_completed_is_not_effect_evidence():
    result = Runtime(FrozenSensor(), HarnessConfig(outcome_verification=False)).call("observe", {})
    assert result.ok and result.effect_verified is None
