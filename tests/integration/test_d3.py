import hashlib

import mujoco as mj
import numpy as np
import pytest

from rua.studio.sample_v2 import decode_rows, encode_rows, layout


@pytest.mark.parametrize(
    ("fingers", "object_actor"),
    [(["left"], False), (["right", "left"], True), (["left", "right"], True)],
)
def test_d3(fingers, object_actor):
    digits = "".join(
        f'<body pos="0 {i * 0.2} 0"><joint name="{n}" type="slide" axis="0 1 0"/><geom name="pad_{n}" type="box" size=".01 .02 .01" mass=".1"/></body>'
        for i, n in enumerate(fingers)
    )
    obj = (
        '<body pos="0 0 .2"><freejoint name="object"/><geom type="sphere" size=".04" mass=".1"/></body>'
        if object_actor
        else ""
    )
    drive = "".join(f'<motor name="{n}" joint="{n}"/>' for n in fingers)
    xml = f'<mujoco><worldbody>{obj}{digits}</worldbody><actuator>{drive}</actuator><sensor><jointpos name="encoder" joint="left"/></sensor></mujoco>'
    model = mj.MjModel.from_xml_string(xml)
    data = mj.MjData(model)
    spec = layout(model, hashlib.sha256(xml.encode()).hexdigest(), {}, ["object"] if obj else [])
    rows = []
    for n in range(1, 4):
        data.ctrl[model.actuator("left").id] = 0.1
        mj.mj_step(model, data)
        rows.append(
            dict(
                seq=n,
                mono_ns=n * 2000000,
                sim=data.time,
                control=data.time,
                valid=1,
                rx=[0, 0, n],
                applied=[0, 0, n],
                coast=0,
                safety=0,
                qpos=data.qpos.copy(),
                qvel=data.qvel.copy(),
                ctrl=data.ctrl.copy(),
                actuator_force=data.actuator_force.copy(),
                sensors=data.sensordata.copy(),
                opening=[data.joint("left").qpos[0]],
                mocap=[],
            )
        )
    blob = encode_rows(spec, rows)
    result = decode_rows(blob, spec)[-1]
    assert result["qpos"][spec["joints"]["left"][1]] == data.joint("left").qpos[0] > 0
    assert result["ctrl"][model.actuator("left").id] == 0.1
    if obj:
        np.testing.assert_equal(result["oracle"]["object"], data.joint("object").qpos)
    for bad in (blob[:-1], blob[:8] + b"\x03" + blob[9:], blob + b"\x00"):
        with pytest.raises(ValueError):
            decode_rows(bad, spec)
    with pytest.raises(ValueError):
        decode_rows(blob, {**spec, "model": "0" * 64})
    for change in [dict(seq=1), dict(mono_ns=1), dict(sim=float("nan")), dict(sim=0)]:
        with pytest.raises(ValueError):
            decode_rows(encode_rows(spec, [rows[0], {**rows[1], **change}]), spec)
