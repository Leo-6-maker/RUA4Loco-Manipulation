"""Read-only, world-frame hold proposal. No wire format, actuator or command sender."""

from dataclasses import dataclass
from math import dist, isfinite

from .evidence import angle, digest


@dataclass(frozen=True)
class HoldSeed:
    episode: str
    evidence_sha256: str
    tcp: tuple[float, ...]
    mount: tuple[float, ...]

    def propose(
        self,
        *,
        sequence,
        source_s,
        frontier_s,
        received_s,
        ee_s,
        obs_s,
        fk_s,
        measured,
        prior,
        prior_installed=False,
    ):
        """Use an already joined pair. Compare ages only inside each clock domain."""
        for pose in (self.tcp, self.mount, measured):
            if len(pose) != 7 or not all(map(isfinite, pose)):
                raise ValueError("finite pose")
            angle(pose[3:], pose[3:])
        if not 0 <= sequence <= 18 or not all(
            map(isfinite, (source_s, frontier_s, received_s, ee_s, obs_s, fk_s))
        ):
            raise ValueError("hold sequence or clock")
        ages = dict(ee=received_s - ee_s, observation=received_s - obs_s, physics=received_s - fk_s)
        if min(*ages.values(), frontier_s - source_s) < 0:
            raise ValueError("future sample")
        key = dict(
            episode=self.episode,
            evidence=self.evidence_sha256,
            sequence=sequence,
            source_mpc_s=source_s,
            frame="world",
            tcp=self.tcp,
            mount=self.mount,
        )
        # Every knot of the 41-point hold is identical. Never reset the seed on renewal.
        gap = dist(self.tcp[:3], measured[:3])
        offsets = [gap] * 41
        if prior is not None:
            offsets.append(dist(prior[:3], measured[:3]))
        reasons = []
        if max(*ages.values(), frontier_s - source_s) > 0.025:
            reasons.append("STALE")
        if max(offsets) > 0.010:
            reasons.append("REFERENCE_OUT_OF_BOUNDS")
        if prior is None:
            reasons.append("NO_VISIBLE_POLICY")
        if sequence and not prior_installed:
            reasons.append("NO_PRIOR_INSTALL")
        reasons.extend(
            (
                "NO_PAUSE_ACK",
                "NO_EARLY_WRITER_GRANT",
                "NO_INSTALL_CANCEL_CONTRACT",
                "NO_VERIFIED_ONLINE_PATH",
            )
        )
        return dict(
            **key,
            request_id=digest(key),
            scope="PROPOSAL_ONLY",
            decision="DENY",
            reasons=reasons,
            authority="NONE",
            arrival_ages_s=ages,
            controller_lag_s=frontier_s - source_s,
            source_age_at_receiver_s=None,
            deadline_mpc_s=source_s + 0.4,
            applied=False,
            candidate_first_step_m=0.0,
            candidate_max_m=gap,
            gate_max_m=max(offsets),
            previous_visible=prior is not None,
            knots=41,
            mode="M_ASSIST",
        )
