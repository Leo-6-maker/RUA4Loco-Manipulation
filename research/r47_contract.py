"""Shared, motion-free R47 decision boundary. No simulator, authority or task writer."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from math import isfinite


class Route(StrEnum):
    CARRY = "carry"
    PREPARE = "prepare_then_carry"
    ARM = "arm_recovery"
    DOCK = "coupled_recovery"


@dataclass(frozen=True, slots=True)
class View:
    """One visible snapshot. XY in current yaw-aligned body frame, Z in world, SI."""

    tick: int
    vision_tick: int
    goal_version: int
    retries_left: int
    tcp_xy_m: tuple[float, float]
    tcp_z_m: float
    cube_xy_m: tuple[float, float]
    cube_z_m: float
    goal_xy_m: tuple[float, float]
    pad_proxy: int
    support_proxy: int
    grip_force_n: float
    yaw_error_rad: float

    @property
    def remaining_s(self) -> float:
        return (4200 - self.tick) / 100


@dataclass(frozen=True, slots=True)
class Menu:
    """Built by agy after all shared checks. No menu on halt, veto or a pending write."""

    view: View
    baseline: Route
    alternative: Route | None

    def __post_init__(self):
        allowed = {
            Route.CARRY: Route.PREPARE,
            Route.ARM: Route.DOCK,
            Route.DOCK: Route.ARM,
        }
        if not isinstance(self.baseline, Route) or self.baseline not in allowed:
            raise ValueError("invalid baseline")
        if self.alternative is not None and self.alternative is not allowed[self.baseline]:
            raise ValueError("invalid route pair")

    def fixed(self) -> Route:
        """Arm A prefers preparation at A and a shared dock at B when offered."""
        if self.alternative is None:
            return self.baseline
        return Route.PREPARE if self.baseline is Route.CARRY else Route.DOCK


@dataclass(frozen=True, slots=True)
class Estimate:
    """Missing estimates are unknown. Duration is conditional on timely delivery."""

    route: Route
    p_at42: float | None
    seconds_if_delivered: float | None
    support: int

    def __post_init__(self):
        p, t = self.p_at42, self.seconds_if_delivered
        if not isinstance(self.route, Route) or type(self.support) is not int or self.support < 0:
            raise ValueError("invalid support or route")
        if p is not None and (not isfinite(p) or not 0 <= p <= 1 or not self.support):
            raise ValueError("unsupported probability")
        if t is not None and (not isfinite(t) or t < 0 or not p):
            raise ValueError("unsupported time")


@dataclass(frozen=True, slots=True)
class Selection:
    """Codex returns a route recommendation. Only the host can commit an action."""

    menu: Menu
    route: Route
    estimates: tuple[Estimate, ...]
    reason: str

    def resolve(self, current: Menu) -> Route:
        """Call within the same proposal transaction, then recheck native guards."""
        if self.menu != current:
            raise ValueError("stale view or menu")
        if self.route is not current.baseline and self.route is not current.alternative:
            raise ValueError("route not offered")
        if not isinstance(self.route, Route) or not self.reason.strip():
            raise ValueError("invalid recommendation")
        estimates = {e.route: e for e in self.estimates}
        offered = {current.baseline}
        if current.alternative is not None:
            offered.add(current.alternative)
        if len(estimates) != len(self.estimates) or set(estimates) != offered:
            raise ValueError("one estimate per offered route required")
        if any(e.p_at42 is None for e in self.estimates) and self.route is not current.baseline:
            raise ValueError("unknown comparison must keep V")
        return self.route
