"""Translate observed common-v2 facts to A's published v2 wire fields (7ec92c19).

This module cannot import a policy, see an assignment, issue an action, or access a file.
The consuming selector is present only in a separately pinned joint checkout.
"""

from .interface import VERSION


def sample(f, source, last_cmd_tick):
    row = f.row
    return dict(
        tick=f.tick,
        vision_source_tick=source.source,
        vision_last_update_tick=source.published,
        vision_usable=source.fresh,
        ee_z_m=row[10],
        obj_xyz_m=tuple(row[30:33]),
        obj_vel_ms=tuple(row[33:36]),
        obj_support_est=int(row[37]),
        pad_contacts_est=int(row[36]),
        last_cmd_tick=last_cmd_tick,
    )


def baseline(v):
    if v.phase == "DESCEND_PLACE":
        return "RELEASE" if v.baseline_phase == "RELEASE" else "POLISH"
    return {"WALK_EXEC": "BASE", "REGRASP_B_OPEN": "ARM", "ABORTED": "HOLD"}[v.baseline_phase]


def project(v, samples, stale_count, first_wait, sent_bound):
    t = int(v.row[0])
    if v.contract != VERSION or v.row[3] or v.row[46] or not samples or samples[-1]["tick"] != t:
        raise ValueError("wrong selector projection")
    d2 = v.phase == "DESCEND_PLACE"
    d = v.descent
    record = None
    if d2 and d and sent_bound:
        # plant34 sets active_cmd_id for an ARM ID only in its accepted submit
        # branch. A unique current-epoch ID after send implies receiver selection.
        # Neither a physical drive nor an exact ACK time is visible in this feed.
        selected = (
            d.active_tick is not None
            and sent_bound[0] < d.active_tick <= t
            and d.epoch == v.row[5]
            and d.version == v.goal_version
            and d.tick >= v.phase_enter_tick
        )
        record = dict(
            cmd_id=d.cid,
            epoch=d.epoch,
            goal_version=d.version,
            sent_tick=sent_bound[0],
            ack_tick=None,
            start_ee_z_m=d.start_xyz_m[2],
            target_ref_dz_m=d.ref_delta_m[2],
            status="accepted" if selected else "unknown",
        )
    return dict(
        contract_version=2,
        phase=v.phase,
        row=v.row,
        goal_xy=v.goal_xy,
        goal_version=v.goal_version,
        vision_source_tick=v.vision_tick,
        vision_last_update_tick=v.publication_tick,
        previous=v.previous,
        last_observed_active=v.last_observed_active,
        remaining_ticks=v.remaining_ticks,
        sub_iters=v.sub_iters,
        attempts=v.attempts,
        wait_count=v.wait_count,
        stale_wait_count=stale_count,
        first_wait_tick=first_wait,
        wait_elapsed_ticks=v.wait_elapsed_ticks,
        available=v.available,
        d2_history=samples[:-1] if d2 else (),
        last_applied_descent=record,
        last_cmd_tick=v.last_cmd_tick,
        phase_enter_tick=v.phase_enter_tick,
        h1_default_action=baseline(v),
        station_b_yaw_rad=0.0,
    )
