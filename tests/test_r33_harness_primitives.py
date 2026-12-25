"""Unit tests for SYS0-R33 core Execution Harness primitives and Go2X5SocketBackend."""

from __future__ import annotations

import ast
import socket
import threading
from pathlib import Path

from rua.backends.go2x5_socket import (
    CMD_STRUCT,
    FEED_STRUCT,
    OP_CANCEL,
    OP_GRIP,
    OP_MOVE_ARM,
    OP_WALK,
    Go2X5SocketBackend,
    decode_feed_packet,
)
from rua.core.types import (
    BackendCapabilities,
    Command,
    FailureCode,
    HarnessConfig,
    ObjectState,
    Observation,
    Pose,
    RobotState,
    SkillRequest,
    SkillStatus,
    Step,
)
from rua.harness.checks import (
    arbitrate_base_vs_arm,
    check_freshness,
    check_gait_settled,
    diagnose_mobile_fault,
)
from rua.harness.runtime import Runtime


class _MobileStubBackend:
    """Deterministic stub exercising freshness, gait-settle, base reposition, cancel, and floor refusal."""

    identity = "mobile-stub"
    capabilities = BackendCapabilities(
        skills=frozenset({"observe", "approach_object", "reach", "grasp", "lift", "place"}),
        dt=0.01,
        reach_m=0.45,
        base_limit_m=2.0,
    )

    def __init__(self, obs: Observation, *, monitor_slip_on_step: bool = False) -> None:
        self._obs = obs
        self._cmd: Command | None = None
        self._step_i = 0
        self._monitor_slip = monitor_slip_on_step
        self.cancelled = 0
        self.started_skills: list[str] = []

    def reset(self, seed: int = 0) -> Observation:
        return self._obs

    def observe(self) -> Observation:
        return self._obs

    def start(self, command: Command) -> FailureCode | None:
        self._cmd = command
        self._step_i = 0
        self.started_skills.append(command.request.skill_name)
        return None

    def step(self) -> Step:
        assert self._cmd is not None
        self._step_i += 1
        t = self._obs.timestamp + self.capabilities.dt
        name = self._cmd.request.skill_name
        robot = self._obs.robot
        objs = dict(self._obs.objects)

        if name == "observe":
            self._obs = Observation(
                timestamp=t,
                robot=RobotState(
                    base=robot.base,
                    ee=robot.ee,
                    gripper_width=robot.gripper_width,
                    feet_mask=15,
                    loco_settled_steps=100,
                    walk_busy=False,
                ),
                objects=objs,
                place_target=self._obs.place_target,
                obs_timestamp=t,
            )
            return Step(completed=True)

        if name == "approach_object" and self._cmd.goal is not None:
            new_base = self._cmd.goal
            self._obs = Observation(
                timestamp=t,
                robot=RobotState(base=new_base, ee=robot.ee, gripper_width=robot.gripper_width),
                objects=objs,
                place_target=self._obs.place_target,
                obs_timestamp=t,
            )
            return Step(completed=True)

        if name == "reach" and self._cmd.goal is not None:
            self._obs = Observation(
                timestamp=t,
                robot=RobotState(
                    base=robot.base, ee=self._cmd.goal, gripper_width=robot.gripper_width
                ),
                objects=objs,
                place_target=self._obs.place_target,
                obs_timestamp=t,
            )
            return Step(completed=True)

        if name == "lift" and self._monitor_slip:
            obj_id = self._cmd.request.arguments["object_id"]
            objs[obj_id] = ObjectState(pose=Pose(0.42, 0.45, 0.02), held=False, support_mask=2)
            self._obs = Observation(
                timestamp=t,
                robot=robot,
                objects=objs,
                place_target=self._obs.place_target,
                obs_timestamp=t,
            )
            return Step(completed=(self._step_i >= 3))

        self._obs = Observation(
            timestamp=t,
            robot=robot,
            objects=objs,
            place_target=self._obs.place_target,
            obs_timestamp=t,
        )
        return Step(completed=True)

    def cancel(self) -> None:
        self.cancelled += 1

    def shutdown(self) -> None:
        pass


def test_freshness_gait_and_arbitration_primitives() -> None:
    stale_obs = Observation(
        timestamp=5.0,
        obs_timestamp=4.2,
        robot=RobotState(
            base=Pose(0.0, 0.0, 0.32),
            ee=Pose(0.38, 0.0, 0.58),
            gripper_width=0.044,
            feet_mask=6,
            loco_settled_steps=10,
            walk_busy=True,
        ),
        objects={"cube": ObjectState(pose=Pose(0.435, -0.270, 0.522), held=False, support_mask=1)},
        place_target=Pose(0.425, 0.900, 0.522),
    )
    assert check_freshness(stale_obs, 0.025) == FailureCode.STALE_OBSERVATION
    assert check_gait_settled(stale_obs, 55) == FailureCode.GAIT_UNSETTLED
    assert arbitrate_base_vs_arm(Pose(0.0, 0.0, 0.32), Pose(0.435, -0.270, 0.522)) is True
    assert arbitrate_base_vs_arm(Pose(0.01, 0.0, 0.32), Pose(0.435, 0.020, 0.522)) is False
    assert diagnose_mobile_fault(stale_obs, "cube") == FailureCode.BASE_MISALIGNED

    floor_obs = Observation(
        timestamp=5.0,
        obs_timestamp=5.0,
        robot=RobotState(base=Pose(0.0, 0.45, 0.32), ee=Pose(0.36, 0.45, 0.60), gripper_width=0.04),
        objects={"cube": ObjectState(pose=Pose(0.42, 0.46, 0.018), held=False, support_mask=2)},
        place_target=Pose(0.425, 0.900, 0.522),
    )
    assert diagnose_mobile_fault(floor_obs, "cube") == FailureCode.UNRECOVERABLE_FAULT


def test_runtime_freshness_and_gait_settle_gating() -> None:
    obs = Observation(
        timestamp=1.0,
        obs_timestamp=0.5,
        robot=RobotState(
            base=Pose(0.0, 0.0, 0.32),
            ee=Pose(0.38, 0.0, 0.52),
            gripper_width=0.04,
            feet_mask=6,
            loco_settled_steps=5,
            walk_busy=True,
        ),
        objects={"cube": ObjectState(pose=Pose(0.40, 0.0, 0.52), held=False, support_mask=1)},
        place_target=Pose(0.42, 0.90, 0.52),
    )
    # With fault_diagnosis=True, stale obs is rejected before execution and recovered via observe()!
    b_diag = _MobileStubBackend(obs)
    rt_diag = Runtime(
        b_diag,
        HarnessConfig(max_obs_age_s=0.03, require_gait_settle=True, min_settled_steps=55),
    )
    res_single = rt_diag.call("reach", {"object_id": "cube"})
    assert res_single.failure_code == FailureCode.STALE_OBSERVATION
    assert b_diag.started_skills == []

    # With fault_diagnosis=False, stale/unsettled check is bypassed (matching H_no_diag ablation!)
    b_nodiag = _MobileStubBackend(obs)
    rt_nodiag = Runtime(
        b_nodiag,
        HarnessConfig(fault_diagnosis=False, max_obs_age_s=0.03, require_gait_settle=True),
    )
    res_bypass = rt_nodiag.call("reach", {"object_id": "cube"})
    assert res_bypass.ok
    assert b_nodiag.started_skills == ["reach"]


def test_runtime_base_reposition_arbitration_and_active_cancel() -> None:
    far_obs = Observation(
        timestamp=1.0,
        obs_timestamp=1.0,
        robot=RobotState(base=Pose(0.0, 0.0, 0.0), ee=Pose(0.30, 0.0, 0.0), gripper_width=0.04),
        objects={"cube": ObjectState(pose=Pose(0.80, 0.0, 0.0), held=False, support_mask=1)},
        place_target=Pose(0.42, 0.90, 0.0),
    )
    # base_reposition=True -> Runtime automatically repairs TARGET_UNREACHABLE with approach_object!
    b_full = _MobileStubBackend(far_obs)
    rt_full = Runtime(b_full, HarnessConfig(base_reposition=True))
    res_full = rt_full.run_skill("reach", {"object_id": "cube"})
    assert res_full.status == SkillStatus.VERIFIED
    assert b_full.started_skills == ["approach_object", "reach"]
    assert rt_full.replans == 1

    # base_reposition=False (H_no_base_replan ablation!) -> refuses base move and fails reach!
    b_nobase = _MobileStubBackend(far_obs)
    rt_nobase = Runtime(b_nobase, HarnessConfig(base_reposition=False))
    res_nobase = rt_nobase.run_skill("reach", {"object_id": "cube"})
    assert res_nobase.failure_code == FailureCode.TARGET_UNREACHABLE
    assert b_nobase.started_skills == []

    # active_cancel=True vs False on mid-flight object slip!
    held_obs = Observation(
        timestamp=1.0,
        obs_timestamp=1.0,
        robot=RobotState(base=Pose(0.0, 0.0, 0.0), ee=Pose(0.35, 0.0, 0.0), gripper_width=0.0),
        objects={"cube": ObjectState(pose=Pose(0.35, 0.0, 0.0), held=True, support_mask=0)},
        place_target=Pose(0.42, 0.90, 0.0),
    )
    b_can = _MobileStubBackend(held_obs, monitor_slip_on_step=True)
    res_can = Runtime(b_can, HarnessConfig(active_cancel=True)).call("lift", {"object_id": "cube"})
    assert res_can.failure_code == FailureCode.OBJECT_SLIPPED
    assert b_can.cancelled == 1

    b_nocan = _MobileStubBackend(held_obs, monitor_slip_on_step=True)
    res_nocan = Runtime(b_nocan, HarnessConfig(active_cancel=False)).call(
        "lift", {"object_id": "cube"}
    )
    assert res_nocan.failure_code == FailureCode.UNRECOVERABLE_FAULT
    assert b_nocan.cancelled == 0
    assert res_nocan.retryable is False


def test_go2x5_socket_backend_isolation_and_loopback() -> None:
    # 1. Static AST audit: ZERO mujoco, rclpy, or ocs2 imports in go2x5_socket.py!
    src_path = Path(__file__).resolve().parents[1] / "src/rua/backends/go2x5_socket.py"
    tree = ast.parse(src_path.read_text())
    forbidden = {"mujoco", "rclpy", "ocs2", "pinocchio", "torch", "numpy"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] not in forbidden
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split(".")[0] not in forbidden

    # 2. Live SOCK_SEQPACKET loopback verifying 48-double feed decode & 12-double cmd encode
    s_cli, s_srv = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    received_ops: list[float] = []

    def _mock_plant() -> None:
        epoch = 0
        for tick in range(8):
            feed = [0.0] * 48
            feed[0] = float(tick)
            feed[1] = 10.0 + tick * 0.01
            feed[2] = 10.0 + tick * 0.01
            feed[4] = 2.0
            feed[5] = float(epoch)
            feed[8:11] = [0.36 + tick * 0.01, 0.0, 0.56]
            feed[11:15] = [0.0, 0.0, 0.0, 1.0]
            feed[15:18] = [0.01, 0.0, 0.32]
            feed[24:26] = [0.044, 0.044]
            feed[28] = 15.0
            feed[30:33] = [0.435, 0.0, 0.522]
            feed[36] = 0.0
            feed[37] = 1.0
            feed[45] = 100.0
            s_srv.sendall(FEED_STRUCT.pack(*feed))
            raw = s_srv.recv(CMD_STRUCT.size)
            if not raw:
                break
            pkt = CMD_STRUCT.unpack(raw)
            received_ops.append(pkt[0])
            if pkt[0] == OP_CANCEL:
                epoch += 1
        s_srv.close()

    t = threading.Thread(target=_mock_plant, daemon=True)
    t.start()

    backend = Go2X5SocketBackend(external_socket=s_cli, token=777)
    obs0 = backend.reset(0)
    assert obs0.robot.feet_mask == 15
    assert obs0.objects["target_cube"].support_mask == 1
    backend.start(
        Command(SkillRequest("r1", "reach", {"object_id": "target_cube"}), Pose(0.435, 0.0, 0.522))
    )
    backend.step()
    backend.start(Command(SkillRequest("w1", "move_base", {"x": 0.0}), Pose(0.0, 0.50, 0.32)))
    backend.step()
    backend.start(
        Command(SkillRequest("g1", "grasp", {"object_id": "target_cube"}), Pose(0.435, 0.0, 0.522))
    )
    backend.step()
    backend.cancel()
    backend.shutdown()
    t.join(timeout=3.0)

    assert OP_MOVE_ARM in received_ops
    assert OP_WALK in received_ops
    assert OP_GRIP in received_ops
    assert OP_CANCEL in received_ops
    obs_dec, meta_dec = decode_feed_packet(FEED_STRUCT.pack(*([0.0] * 48)))
    assert obs_dec.timestamp == 0.0 and meta_dec["tick"] == 0
