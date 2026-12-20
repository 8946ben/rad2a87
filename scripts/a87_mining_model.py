# -*- coding: utf-8 -*-
"""Independent Python reference for the A87 mining-factory entry rule.

Restates docs/28 section 5.2 longhand so the C++ DecideMiningEntry can be
cross-checked case by case (scripts/verify_a87_mining.py). This is deliberately a
straight-line decision list that shares no code with the C++ source, so a wrong
short-circuit order or an inverted flag shows up as a mismatch.
"""
from __future__ import annotations

from dataclasses import dataclass

# Decision encoding, shared with the C++ driver's stdout and the C++ enum order.
NOT_HANDLED = 0
NORMAL_ENTER = 1
CONVERT_TO_MINER = 2
REJECT = 3

DECISION_NAMES = {
    NOT_HANDLED: "NotHandled",
    NORMAL_ENTER: "NormalEnter",
    CONVERT_TO_MINER: "ConvertToMiner",
    REJECT: "Reject",
}


@dataclass(frozen=True)
class MiningEntryQuery:
    factory_enabled: bool
    factory_alive: bool
    same_owner: bool
    entrant_may_garrison: bool
    entrant_convertible: bool
    has_slave_manager: bool
    fortress_count: int
    fortress_capacity: int
    miner_count: int
    max_miners: int

    def as_ints(self) -> list[int]:
        return [
            int(self.factory_enabled), int(self.factory_alive), int(self.same_owner),
            int(self.entrant_may_garrison), int(self.entrant_convertible),
            int(self.has_slave_manager), self.fortress_count, self.fortress_capacity,
            self.miner_count, self.max_miners,
        ]

    @classmethod
    def from_ints(cls, values) -> "MiningEntryQuery":
        (factory_enabled, factory_alive, same_owner, may_garrison, convertible,
         has_manager, fortress_count, fortress_capacity, miner_count, max_miners) = values
        return cls(
            bool(factory_enabled), bool(factory_alive), bool(same_owner),
            bool(may_garrison), bool(convertible), bool(has_manager),
            int(fortress_count), int(fortress_capacity), int(miner_count), int(max_miners),
        )


def decide(query: MiningEntryQuery) -> int:
    """Fixed decision order from docs/28 section 5.2."""
    # 1. Not an A87 mining factory: the caller keeps the vanilla enter path.
    if not query.factory_enabled:
        return NOT_HANDLED
    # 2. Gone/off-owner factory, or an entrant that could never garrison.
    if not query.factory_alive or not query.same_owner or not query.entrant_may_garrison:
        return REJECT
    # 3. Conversion comes FIRST: a convertible entrant becomes a miner whenever a
    #    manager can host it and the roster is under the cap, regardless of how many
    #    fortress slots are free. All three conditions must hold together, otherwise
    #    the entrant degrades to a normal garrison entry (step 4) and is never eaten.
    if query.entrant_convertible and query.has_slave_manager and query.miner_count < query.max_miners:
        return CONVERT_TO_MINER
    # 4. Not converting, but a fortress slot is free: vanilla garrison/ride owns it.
    if query.fortress_count < query.fortress_capacity:
        return NORMAL_ENTER
    # 5. Miner cap and fortress capacity both reached.
    return REJECT


def try_add_miner_node(miner_count: int, max_miners: int) -> tuple[int, bool]:
    """Mirror of A87::Mining::TryAddMinerNode.

    Returns (new_count, added). When the roster is already at or above the cap the
    count is returned unchanged and added is False, so dead/respawning nodes still
    count toward MaxMiners and cannot be bypassed by losing miners.
    """
    if miner_count >= max_miners:
        return miner_count, False
    return miner_count + 1, True


def simulate_roster(miner_count: int, max_miners: int, attempts: int) -> tuple[int, int]:
    """Apply ``attempts`` conversions and return (final_count, successes).

    This backs docs/28 section 7.3: the 0->20 ramp, the 21st rejection, and the
    invariant that a full roster never grows.
    """
    successes = 0
    for _ in range(attempts):
        miner_count, added = try_add_miner_node(miner_count, max_miners)
        if added:
            successes += 1
    return miner_count, successes
