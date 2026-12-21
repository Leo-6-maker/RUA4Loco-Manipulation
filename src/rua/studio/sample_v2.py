"""D3 offline fixture codec. No native command or state writer."""

import hashlib
import json
import struct

import numpy as np

HEADER = struct.Struct("<8sHIII32s")
ROW = struct.Struct("<QQddB6QII")
MAGIC = b"RUA_SIM2"


def layout(model, fingerprint, assets, objects=()):
    joints = {}
    for i in range(model.njnt):
        j = model.joint(i)
        kind = int(model.jnt_type[i])
        nq, nv = ((7, 6), (4, 3), (1, 1), (1, 1))[kind]
        if not j.name or j.name in joints:
            raise ValueError("Joint names must be unique")
        joints[j.name] = [kind, int(model.jnt_qposadr[i]), nq, int(model.jnt_dofadr[i]), nv]
    if any(joints[name][0] != 0 for name in objects):
        raise ValueError("Oracle object must have free joint")
    if any(len(bytes.fromhex(h)) != 32 for h in [fingerprint, *assets.values()]):
        raise ValueError("Missing SHA256")
    return dict(
        model=fingerprint,
        assets=assets,
        nq=model.nq,
        nv=model.nv,
        nu=model.nu,
        joints=joints,
        mocap=model.nmocap,
        objects=list(objects),
        actuators=[
            [
                model.actuator(i).name,
                int(model.actuator_trntype[i]),
                *model.actuator_trnid[i].tolist(),
            ]
            for i in range(model.nu)
        ],
        sites=[model.site(i).name for i in range(model.nsite)],
        sensors=[
            [model.sensor(i).name, int(model.sensor_adr[i]), int(model.sensor_dim[i])]
            for i in range(model.nsensor)
        ],
        channels=["arm", "base", "gripper"],
        units="SI rad",
        frame="world wxyz / model joint coordinates",
        fields=dict(
            qpos=model.nq,
            qvel=model.nv,
            ctrl=model.nu,
            actuator_force=model.nu,
            sensors=model.nsensordata,
            opening=1,
            mocap=7 * model.nmocap,
        ),
    )


def header(spec):
    meta = json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()
    stride = ROW.size + 8 * sum(spec["fields"].values())
    return HEADER.pack(
        MAGIC, 2, 0x01020304, len(meta), stride, hashlib.sha256(meta).digest()
    ) + meta, stride


def encode_rows(spec, records):
    head, _ = header(spec)
    data = bytearray(head)
    for rec in records:
        data.extend(
            ROW.pack(
                rec["seq"],
                rec["mono_ns"],
                rec["sim"],
                rec["control"],
                rec["valid"],
                *rec["rx"],
                *rec["applied"],
                rec["coast"],
                rec["safety"],
            )
        )
        for k, n in sorted(spec["fields"].items()):
            values = np.asarray(rec[k], dtype="<f8")
            if values.shape != (n,):
                raise ValueError(k)
            data.extend(values.tobytes())
    return bytes(data) + hashlib.sha256(data).digest()


def decode_rows(blob, spec):
    head, stride = header(spec)
    if not blob.startswith(head) or hashlib.sha256(blob[:-32]).digest() != blob[-32:]:
        raise ValueError("Unexpected layout or digest")
    payload = memoryview(blob)[len(head) : -32]
    if len(payload) == 0 or len(payload) % stride:
        raise ValueError("Incomplete trace")
    records = []
    for start in range(0, len(payload), stride):
        seq, ns, sim, control, valid, *rest = ROW.unpack_from(payload, start)
        if (
            seq != len(records) + 1
            or valid > 1
            or not np.isfinite([sim, control]).all()
            or sim < 0
            or not ns
            or (records and (ns <= records[-1]["mono_ns"] or sim < records[-1]["sim"]))
        ):
            raise ValueError("Sequence or clock")
        row = dict(
            seq=seq,
            mono_ns=ns,
            sim=sim,
            control=control,
            valid=valid,
            rx=rest[:3],
            applied=rest[3:6],
            coast=rest[6],
            safety=rest[7],
        )
        offset = start + ROW.size
        for k, n in sorted(spec["fields"].items()):
            v = np.frombuffer(payload, dtype="<f8", count=n, offset=offset)
            offset += 8 * n
            if not np.isfinite(v).all():
                raise ValueError(k)
            row[k] = v
        row["oracle"] = {
            name: row["qpos"][a : a + 7]
            for name in spec["objects"]
            for a in [spec["joints"][name][1]]
        }
        records.append(row)
    return records
