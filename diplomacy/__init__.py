"""Diplomacy Protocol: treaty negotiation between simulated services.

Simulation research example with simulated actors -- not a production
governance system and not an IETF document.
"""

from .core import (
    BASELINE_RATE,
    DEFAULT_SANCTION_TICKS,
    OPPORTUNISTIC_DEFECT_MULTIPLIER,
    OPPORTUNISTIC_REPUTATION_THRESHOLD,
    REPUTATION_RECOVERY_RATE,
    SELFISH_MULTIPLIER,
    Actor,
    Alliance,
    Treaty,
    ViolationProof,
    World,
    make_world,
)

__all__ = [
    "Actor",
    "Treaty",
    "ViolationProof",
    "Alliance",
    "World",
    "make_world",
    "BASELINE_RATE",
    "SELFISH_MULTIPLIER",
    "OPPORTUNISTIC_DEFECT_MULTIPLIER",
    "OPPORTUNISTIC_REPUTATION_THRESHOLD",
    "REPUTATION_RECOVERY_RATE",
    "DEFAULT_SANCTION_TICKS",
]
