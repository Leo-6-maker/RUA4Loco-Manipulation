"""Evidence only. Nothing here grants a capability or restores control."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ReferenceEvidence:
    source: str
    authority_generation: int | None
    effector: str
    frame: str
    validity: tuple[float, float]
    first_difference: dict | None
    level: str
    unknowns: tuple[str, ...]
