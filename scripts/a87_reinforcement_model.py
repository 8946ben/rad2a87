# -*- coding: utf-8 -*-
"""Independent Python reference for the A87 reinforcement / position-swap rules.

Restates docs/30 sections 2.5, 3.4 and 4.1 longhand so the compiled C++
A87::Reinforcements core can be cross-checked case by case
(scripts/verify_a87_reinforcements.py). This deliberately shares no code with
the C++ header: a wrong comparison order or inverted flag must show up as a
mismatch rather than being reproduced on both sides.
"""
from __future__ import annotations

from dataclasses import astuple, dataclass, field

# RankTier encoding, shared with the C++ driver's stdin/stdout.
ROOKIE = 0
VETERAN = 1
ELITE = 2

# VictimKind encoding.
OTHER = 0
UNIT = 1
BUILDING = 2
# 0.8.28 (docs/update_a87_1010 row 9): infantry victims are their own class so the
# A87 tanya can use a separate count table for them.
INFANTRY = 3


@dataclass(frozen=True)
class ReinforceQuery:
    """One death/kill spawn decision, in the C++ declaration order."""

    enabled: bool
    killer_valid: bool
    victim_valid: bool
    kind: int
    affect_units: bool
    affect_buildings: bool
    affect_infantry: bool
    require_different_owner: bool
    same_owner: bool

    def as_ints(self) -> list[int]:
        return [
            int(self.enabled), int(self.killer_valid), int(self.victim_valid), int(self.kind),
            int(self.affect_units), int(self.affect_buildings), int(self.affect_infantry),
            int(self.require_different_owner), int(self.same_owner),
        ]


@dataclass(frozen=True)
class SwapQuery:
    """One Fanchuan position-swap decision, in the C++ declaration order."""

    enabled: bool
    source_valid: bool
    target_valid: bool
    source_ground_foot: bool
    target_ground_foot: bool
    allied: bool
    same_object: bool

    def as_ints(self) -> list[int]:
        return [
            int(self.enabled), int(self.source_valid), int(self.target_valid),
            int(self.source_ground_foot), int(self.target_ground_foot),
            int(self.allied), int(self.same_object),
        ]


@dataclass(frozen=True)
class SwapStateQuery:
    """Raw engine-side state of both objects at the swap gate (docs/44 stage C).

    Declaration order matches ext/a87/A87Reinforcements.h exactly; the driver
    protocol streams these 14 bits positionally."""

    enabled: bool
    source_valid: bool
    source_alive: bool
    source_limbo: bool
    source_transported: bool
    source_ground_kind: bool
    source_airborne: bool
    target_valid: bool
    target_alive: bool
    target_limbo: bool
    target_transported: bool
    target_ground_kind: bool
    target_airborne: bool
    same_object: bool

    def as_ints(self) -> list[int]:
        return [int(value) for value in astuple(self)]


@dataclass(frozen=True)
class BridgeLayerQuery:
    """Bridge-layer guard inputs for the FC07 swap precheck (docs/57 section 3,
    docs/58 section 4.3). Declaration order matches ext/a87/A87Reinforcements.h and
    the driver protocol streams these 8 bits positionally."""

    source_on_bridge: bool
    target_on_bridge: bool
    source_landing_is_bridge: bool
    target_landing_is_bridge: bool
    source_is_unit: bool
    target_is_unit: bool
    source_too_big: bool
    target_too_big: bool

    def as_ints(self) -> list[int]:
        return [int(value) for value in astuple(self)]


# BridgeRejection encoding, in C++ enum declaration order.
BRIDGE_NONE = 0
BRIDGE_SOURCE_TOO_BIG = 1
BRIDGE_TARGET_TOO_BIG = 2
BRIDGE_SOURCE_UNDER_TO_DECK = 3


# SwapRejection encoding, in C++ enum declaration order. The integer values are
# the driver protocol, so they are locked here and by NAMED_SWAP_STATE.
SWAP_NONE = 0
SWAP_DISABLED = 1
SWAP_SOURCE_INVALID = 2
SWAP_SOURCE_DEAD = 3
SWAP_SOURCE_LIMBO = 4
SWAP_SOURCE_TRANSPORTED = 5
SWAP_SOURCE_NOT_GROUND_FOOT = 6
SWAP_SOURCE_AIRBORNE = 7
SWAP_TARGET_INVALID = 8
SWAP_TARGET_DEAD = 9
SWAP_TARGET_LIMBO = 10
SWAP_TARGET_TRANSPORTED = 11
SWAP_TARGET_NOT_GROUND_FOOT = 12
SWAP_TARGET_AIRBORNE = 13
SWAP_SAME_OBJECT = 14


@dataclass
class RankedCounts:
    """Ranked count vectors that line up with the type vector."""

    rookie: list[int] = field(default_factory=list)
    veteran: list[int] = field(default_factory=list)
    elite: list[int] = field(default_factory=list)

    def select(self, rank: int) -> list[int]:
        if rank == ELITE:
            return self.elite
        if rank == VETERAN:
            return self.veteran
        return self.rookie


def counts_for_rank(counts: RankedCounts, rank: int, type_count: int) -> list[int]:
    """Return one non-negative count per spawn type (docs/30 section 4.1).

    Missing entries are zero, values past ``type_count`` are dropped, and
    negative INI values clamp to zero.
    """
    selected = counts.select(rank)
    result = [0] * type_count
    for index in range(min(type_count, len(selected))):
        value = selected[index]
        result[index] = value if value > 0 else 0
    return result


def should_spawn_on_kill(query: ReinforceQuery) -> bool:
    """docs/30 sections 2.4 and 3.8/3.9: kill spawns need a valid killer, a
    Unit/Building victim and the matching victim switch; ownership is compared by
    owner object identity, not alliance."""
    if not query.enabled or not query.killer_valid or not query.victim_valid:
        return False
    if query.require_different_owner and query.same_owner:
        return False
    if query.kind == UNIT:
        return query.affect_units
    if query.kind == BUILDING:
        return query.affect_buildings
    if query.kind == INFANTRY:
        return query.affect_infantry
    return False


def should_swap_positions(query: SwapQuery) -> bool:
    """docs/30 section 2.5 as amended 2026-10-04 (docs/43 section 11): two live,
    distinct ground Foot objects may exchange cells; allied targets are allowed
    because friendlies can never be auto-acquired - only an explicit player
    attack order reaches this gate with one."""
    return (
        query.enabled
        and query.source_valid
        and query.target_valid
        and query.source_ground_foot
        and query.target_ground_foot
        and not query.same_object
    )


def fold_swap_state(state: SwapStateQuery) -> SwapQuery:
    """Collapse raw state into the aggregate SwapQuery surface: a side counts as
    a ground foot only when alive, present, not in limbo, not transported, of an
    infantry/vehicle kind and not airborne."""
    return SwapQuery(
        enabled=state.enabled,
        source_valid=state.source_valid,
        target_valid=state.target_valid,
        source_ground_foot=(
            state.source_alive and not state.source_limbo
            and not state.source_transported and state.source_ground_kind
            and not state.source_airborne
        ),
        target_ground_foot=(
            state.target_alive and not state.target_limbo
            and not state.target_transported and state.target_ground_kind
            and not state.target_airborne
        ),
        allied=False,
        same_object=state.same_object,
    )


def explain_swap_rejection(state: SwapStateQuery) -> int:
    """Detailed rejection for the FC06 logs (docs/44 stage C). Source side is
    explained before the target side; within one side the order is invalid ->
    dead -> limbo -> transported -> not ground foot -> airborne. Must agree with
    should_swap_positions(fold_swap_state(state)) on every input."""
    if not state.enabled:
        return SWAP_DISABLED

    if not state.source_valid:
        return SWAP_SOURCE_INVALID
    if not state.source_alive:
        return SWAP_SOURCE_DEAD
    if state.source_limbo:
        return SWAP_SOURCE_LIMBO
    if state.source_transported:
        return SWAP_SOURCE_TRANSPORTED
    if not state.source_ground_kind:
        return SWAP_SOURCE_NOT_GROUND_FOOT
    if state.source_airborne:
        return SWAP_SOURCE_AIRBORNE

    if not state.target_valid:
        return SWAP_TARGET_INVALID
    if not state.target_alive:
        return SWAP_TARGET_DEAD
    if state.target_limbo:
        return SWAP_TARGET_LIMBO
    if state.target_transported:
        return SWAP_TARGET_TRANSPORTED
    if not state.target_ground_kind:
        return SWAP_TARGET_NOT_GROUND_FOOT
    if state.target_airborne:
        return SWAP_TARGET_AIRBORNE

    if state.same_object:
        return SWAP_SAME_OBJECT

    return SWAP_NONE


def explain_bridge_rejection(query: BridgeLayerQuery) -> int:
    """Bridge-layer guard for the FC07 swap precheck (docs/58 section 4.3). A mover
    lands on the other object's layer: if the target stays on the ground and the
    source's landing cell really carries a bridge, a source Unit marked
    TooBigToFitUnderBridge would end up under a bridge it cannot fit beneath. Source
    side is explained before the target side, matching the runtime order.

    0.8.18 (docs/67 section 1.1) closes the under->deck direction: a source that
    really stands beneath a deck cannot be swapped up onto it. Both landing cells
    must carry a bridge, so a plain ground swap next to a deck stays allowed."""
    if not query.target_on_bridge and query.source_landing_is_bridge \
            and query.source_is_unit and query.source_too_big:
        return BRIDGE_SOURCE_TOO_BIG

    if not query.source_on_bridge and query.target_landing_is_bridge \
            and query.target_is_unit and query.target_too_big:
        return BRIDGE_TARGET_TOO_BIG

    if not query.source_on_bridge and query.target_on_bridge \
            and query.target_landing_is_bridge and query.source_landing_is_bridge:
        return BRIDGE_SOURCE_UNDER_TO_DECK

    return BRIDGE_NONE