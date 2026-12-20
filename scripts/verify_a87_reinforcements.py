# -*- coding: utf-8 -*-
"""Cross-check the C++ reinforcement / position-swap rule against docs/30.

Three things are asserted so a shared bug cannot hide on both sides:

1. The Python reference model (scripts/a87_reinforcement_model.py) must
   reproduce the scenarios written out in docs/30 sections 2.5, 3.4-3.9 and 4.1.
   Those expectations are transcribed here from the document, so they are ground
   truth rather than a restatement of either implementation.
2. The compiled C++ A87::Reinforcements core must agree with the Python model on
   every case, enumerated exhaustively over the documented inputs.
3. The C++ core must also agree on shapes the document only describes in prose:
   empty / shorter / equal / longer count vectors and negative clamping.

Style mirrors scripts/verify_a87_mining.py.
"""
from __future__ import annotations

import argparse
import itertools
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import a87_reinforcement_model as model  # noqa: E402


# docs/30 section 3.4-3.9 count vectors, transcribed from the tables.
NAMED_COUNTS: list[tuple[str, int, int, "model.RankedCounts", list[int]]] = [
    ("Kuang death rookie 1 blue", model.ROOKIE, 1, model.RankedCounts(rookie=[1]), [1]),
    ("Kuang death veteran 3 blue", model.VETERAN, 1, model.RankedCounts(veteran=[3]), [3]),
    ("Kuang death elite 5 blue", model.ELITE, 1, model.RankedCounts(elite=[5]), [5]),
    ("Kuang kill rookie blue", model.ROOKIE, 2, model.RankedCounts(rookie=[1,0]), [1,0]),
    ("Kuang kill veteran yellow", model.VETERAN, 2, model.RankedCounts(veteran=[0,1]), [0,1]),
    ("Kuang kill elite yellow", model.ELITE, 2, model.RankedCounts(elite=[0,1]), [0,1]),
    ("Tianyin rookie 8+2", model.ROOKIE, 2, model.RankedCounts(rookie=[8, 2]), [8, 2]),
    ("Tianyin elite still 8+2", model.ELITE, 2, model.RankedCounts(elite=[8, 2]), [8, 2]),
    ("Wanxiang rookie 3+0", model.ROOKIE, 2, model.RankedCounts(rookie=[3, 0]), [3, 0]),
    ("Wanxiang veteran 2+1", model.VETERAN, 2, model.RankedCounts(veteran=[2, 1]), [2, 1]),
    ("Wanxiang elite 0+3", model.ELITE, 2, model.RankedCounts(elite=[0, 3]), [0, 3]),
    ("Caviar rookie 10", model.ROOKIE, 1, model.RankedCounts(rookie=[10]), [10]),
    # Rank falls back to the rookie vector when only that one is set.
    ("veteran rank, rookie-only config", model.VETERAN, 1, model.RankedCounts(rookie=[4]), [0]),
    # Empty selected vector and vectors of the wrong width.
    ("empty selected vector", model.ROOKIE, 2, model.RankedCounts(), [0, 0]),
    ("shorter vector pads with zero", model.ROOKIE, 3, model.RankedCounts(rookie=[7]), [7, 0, 0]),
    ("longer vector is truncated", model.ROOKIE, 1, model.RankedCounts(rookie=[1, 2, 3]), [1]),
    ("negative clamps to zero", model.ROOKIE, 3, model.RankedCounts(rookie=[-5, 4, -1]), [0, 4, 0]),
    ("zero type vector", model.ELITE, 0, model.RankedCounts(elite=[9]), []),
]


def kill(**kwargs) -> model.ReinforceQuery:
    base = dict(
        enabled=True, killer_valid=True, victim_valid=True, kind=model.UNIT,
        affect_units=True, affect_buildings=True, affect_infantry=True,
        require_different_owner=True, same_owner=False,
    )
    base.update(kwargs)
    return model.ReinforceQuery(**base)


# docs/30 sections 2.4 and 3.8/3.9, transcribed as ground truth.
NAMED_KILL: list[tuple[str, model.ReinforceQuery, bool]] = [
    ("Wanxiang kills enemy unit", kill(), True),
    ("Wanxiang kills enemy building", kill(kind=model.BUILDING), True),
    ("Wanxiang kills infantry", kill(kind=model.OTHER), False),
    ("same owner object is not a kill", kill(same_owner=True), False),
    ("same owner when different-owner not required", kill(same_owner=True, require_different_owner=False), True),
    ("units switch off", kill(affect_units=False), False),
    ("buildings switch off", kill(kind=model.BUILDING, affect_buildings=False), False),
    ("no killer", kill(killer_valid=False), False),
    ("no victim", kill(victim_valid=False), False),
    ("killer has no config", kill(enabled=False), False),
    ("other victim kind", kill(kind=model.OTHER), False),
    # 0.8.28 (docs/update_a87_1010 row 9): infantry is gated by its own switch.
    ("tanya kills enemy infantry", kill(kind=model.INFANTRY), True),
    ("infantry switch off", kill(kind=model.INFANTRY, affect_infantry=False), False),
    ("infantry victim with units switch off still converts",
     kill(kind=model.INFANTRY, affect_units=False), True),
]


def swap(**kwargs) -> model.SwapQuery:
    base = dict(
        enabled=True, source_valid=True, target_valid=True,
        source_ground_foot=True, target_ground_foot=True,
        allied=False, same_object=False,
    )
    base.update(kwargs)
    return model.SwapQuery(**base)


# docs/30 section 2.5, transcribed as ground truth.
NAMED_SWAP: list[tuple[str, model.SwapQuery, bool]] = [
    ("enemy ground vehicle", swap(), True),
    ("enemy ground infantry", swap(), True),
    ("allied target swaps since 0.8.8", swap(allied=True), True),
    ("self", swap(same_object=True), False),
    ("aircraft source", swap(source_ground_foot=False), False),
    ("aircraft target", swap(target_ground_foot=False), False),
    ("building target", swap(target_ground_foot=False), False),
    ("transported / limbo source", swap(source_valid=False), False),
    ("dead target", swap(target_valid=False), False),
    ("swap switch off", swap(enabled=False), False),
]


def swap_state(**kwargs) -> model.SwapStateQuery:
    """A healthy distinct ground pair (the allowed case) unless overridden."""
    base = dict(
        enabled=True,
        source_valid=True, source_alive=True, source_limbo=False,
        source_transported=False, source_ground_kind=True, source_airborne=False,
        target_valid=True, target_alive=True, target_limbo=False,
        target_transported=False, target_ground_kind=True, target_airborne=False,
        same_object=False,
    )
    base.update(kwargs)
    return model.SwapStateQuery(**base)


# docs/44 stage C: every FC06 branch must produce its own distinguishable
# rejection. Expectations pin the C++ SwapRejection enum values (declaration
# order), which are also the driver protocol ids in a87_reinforcement_model.py.
NAMED_SWAP_STATE: list[tuple[str, model.SwapStateQuery, int]] = [
    ("healthy pair swaps", swap_state(), model.SWAP_NONE),
    ("FC06 target transported", swap_state(target_transported=True), model.SWAP_TARGET_TRANSPORTED),
    ("FC06 target limbo", swap_state(target_limbo=True), model.SWAP_TARGET_LIMBO),
    ("FC06 target dead (zero health)", swap_state(target_alive=False), model.SWAP_TARGET_DEAD),
    ("FC06 target airborne", swap_state(target_airborne=True), model.SWAP_TARGET_AIRBORNE),
    ("building target is not a ground foot", swap_state(target_ground_kind=False), model.SWAP_TARGET_NOT_GROUND_FOOT),
    ("source limbo beats target state", swap_state(source_limbo=True, target_transported=True), model.SWAP_SOURCE_LIMBO),
    ("invalid target", swap_state(target_valid=False), model.SWAP_TARGET_INVALID),
    ("same object", swap_state(same_object=True), model.SWAP_SAME_OBJECT),
    ("switch off", swap_state(enabled=False), model.SWAP_DISABLED),
]


def bridge(**kwargs) -> model.BridgeLayerQuery:
    """A natural top->under bridge state (source on the deck, target under)."""
    base = dict(
        source_on_bridge=True, target_on_bridge=False,
        source_landing_is_bridge=True, target_landing_is_bridge=True,
        source_is_unit=True, target_is_unit=False,
        source_too_big=True, target_too_big=False,
    )
    base.update(kwargs)
    return model.BridgeLayerQuery(**base)


# docs/57 section 3 / docs/58 section 4.3: the FC07 bridge-layer guard. The
# top->under reject must name the source, and every layer/kind/size bit is swept
# exhaustively below. 0.8.18 (docs/67 section 1.1) adds the closed under->deck
# direction, which must fire for the real bridge pair and stay silent for an
# ordinary ground swap that merely happens to sit beside a deck.
NAMED_BRIDGE: list[tuple[str, model.BridgeLayerQuery, int]] = [
    ("FC07 source too big under bridge", bridge(), model.BRIDGE_SOURCE_TOO_BIG),
    ("source not a unit is allowed", bridge(source_is_unit=False), model.BRIDGE_NONE),
    ("source not too big is allowed", bridge(source_too_big=False), model.BRIDGE_NONE),
    ("target on bridge is allowed", bridge(target_on_bridge=True), model.BRIDGE_NONE),
    ("landing cell not a bridge is allowed", bridge(source_landing_is_bridge=False), model.BRIDGE_NONE),
    ("target too big from under bridge", bridge(
        source_on_bridge=False, target_on_bridge=True,
        source_is_unit=False, target_is_unit=True,
        source_too_big=False, target_too_big=True), model.BRIDGE_TARGET_TOO_BIG),
    ("source rejection wins over target", bridge(
        source_on_bridge=False, target_on_bridge=False,
        source_is_unit=True, target_is_unit=True,
        source_too_big=True, target_too_big=True), model.BRIDGE_SOURCE_TOO_BIG),
    # 0.8.18: the source starts under a real deck, the target stands on one.
    ("FC07 under to deck is refused", bridge(
        source_on_bridge=False, target_on_bridge=True,
        source_is_unit=True, target_is_unit=False,
        source_too_big=True, target_too_big=False), model.BRIDGE_SOURCE_UNDER_TO_DECK),
    ("FC07 under to deck wins over source too big", bridge(
        source_on_bridge=False, target_on_bridge=True), model.BRIDGE_SOURCE_UNDER_TO_DECK),
    ("under to deck needs a real bridge on the source side", bridge(
        source_on_bridge=False, target_on_bridge=True,
        target_landing_is_bridge=False), model.BRIDGE_NONE),
    ("under to deck needs a real bridge on the target side", bridge(
        source_on_bridge=False, target_on_bridge=True,
        source_landing_is_bridge=False), model.BRIDGE_NONE),
    ("deck to deck stays allowed", bridge(
        source_on_bridge=True, target_on_bridge=True), model.BRIDGE_NONE),
    ("plain ground swap stays allowed", bridge(
        source_on_bridge=False, target_on_bridge=False,
        source_landing_is_bridge=False, target_landing_is_bridge=False), model.BRIDGE_NONE),
]


def counts_cases() -> list[tuple[int, int, list[int], list[int], list[int]]]:
    """Exhaustive sweep: rank x typeCount x every vector length 0..3.

    Vector values are index-1 so a negative always appears at position 0 and the
    clamping path is exercised on every case.
    """
    cases = []
    for rank in (model.ROOKIE, model.VETERAN, model.ELITE):
        for type_count in (0, 1, 2, 3):
            for rookie_len, veteran_len, elite_len in itertools.product(range(4), repeat=3):
                def build(length: int) -> list[int]:
                    return [index - 1 for index in range(length)]

                cases.append((rank, type_count, build(rookie_len), build(veteran_len), build(elite_len)))
    return cases


def kill_cases() -> list[model.ReinforceQuery]:
    cases: list[model.ReinforceQuery] = []
    for enabled, killer, victim, kind, units, buildings, infantry, require_diff, same in itertools.product(
        (False, True), (False, True), (False, True),
        (model.OTHER, model.UNIT, model.BUILDING, model.INFANTRY),
        (False, True), (False, True), (False, True), (False, True), (False, True),
    ):
        cases.append(model.ReinforceQuery(
            enabled=enabled, killer_valid=killer, victim_valid=victim, kind=kind,
            affect_units=units, affect_buildings=buildings, affect_infantry=infantry,
            require_different_owner=require_diff, same_owner=same,
        ))
    return cases


def swap_cases() -> list[model.SwapQuery]:
    cases: list[model.SwapQuery] = []
    for values in itertools.product((False, True), repeat=7):
        cases.append(model.SwapQuery(*values))
    return cases


def swap_state_cases() -> list[model.SwapStateQuery]:
    """Exhaustive sweep over all 2^14 raw states: the detailed report and the
    aggregate fold must agree everywhere, not only on the named branches."""
    cases: list[model.SwapStateQuery] = []
    for values in itertools.product((False, True), repeat=14):
        cases.append(model.SwapStateQuery(*values))
    return cases


def bridge_cases() -> list[model.BridgeLayerQuery]:
    """Exhaustive sweep over all 2^8 bridge-layer states for the FC07 guard."""
    cases: list[model.BridgeLayerQuery] = []
    for values in itertools.product((False, True), repeat=8):
        cases.append(model.BridgeLayerQuery(*values))
    return cases


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", required=True, type=Path)
    args = parser.parse_args()

    # 1. The Python model must reproduce the document's ground-truth observations.
    for name, rank, type_count, counts, want in NAMED_COUNTS:
        got = model.counts_for_rank(counts, rank, type_count)
        if got != want:
            raise AssertionError(f"counts scenario {name!r}: model={got} expected={want}")

    for name, query, want in NAMED_KILL:
        got = model.should_spawn_on_kill(query)
        if got != want:
            raise AssertionError(f"kill scenario {name!r}: model={got} expected={want}")

    for name, query, want in NAMED_SWAP:
        got = model.should_swap_positions(query)
        if got != want:
            raise AssertionError(f"swap scenario {name!r}: model={got} expected={want}")

    for name, state, want in NAMED_SWAP_STATE:
        got = model.explain_swap_rejection(state)
        if got != want:
            raise AssertionError(f"swap state scenario {name!r}: model={got} expected={want}")
        folded_allowed = model.should_swap_positions(model.fold_swap_state(state))
        if folded_allowed != (got == model.SWAP_NONE):
            raise AssertionError(
                f"swap state scenario {name!r}: explain={got} disagrees with folded allow={folded_allowed}")

    for name, query, want in NAMED_BRIDGE:
        got = model.explain_bridge_rejection(query)
        if got != want:
            raise AssertionError(f"bridge scenario {name!r}: model={got} expected={want}")

    # 2/3. Drive every case through the compiled C++ core.
    counts = counts_cases()
    kills = kill_cases()
    swaps = swap_cases()
    swap_states = swap_state_cases()
    bridges = bridge_cases()

    expected = []
    lines = [str(len(counts))]
    for rank, type_count, rookie, veteran, elite in counts:
        parts = [str(rank), str(type_count)]
        for vector in (rookie, veteran, elite):
            parts.append(str(len(vector)))
            parts.extend(str(value) for value in vector)
        lines.append(" ".join(parts))
        expected.extend(model.counts_for_rank(
            model.RankedCounts(rookie=rookie, veteran=veteran, elite=elite), rank, type_count))

    lines.append(str(len(kills)))
    for query in kills:
        lines.append(" ".join(str(value) for value in query.as_ints()))
        expected.append(int(model.should_spawn_on_kill(query)))

    lines.append(str(len(swaps)))
    for query in swaps:
        lines.append(" ".join(str(value) for value in query.as_ints()))
        expected.append(int(model.should_swap_positions(query)))

    lines.append(str(len(swap_states)))
    for state in swap_states:
        lines.append(" ".join(str(value) for value in state.as_ints()))
        expected.append(model.explain_swap_rejection(state))

    lines.append(str(len(bridges)))
    for query in bridges:
        lines.append(" ".join(str(value) for value in query.as_ints()))
        expected.append(model.explain_bridge_rejection(query))

    completed = subprocess.run(
        [str(args.exe)],
        input="\n".join(lines) + "\n",
        text=True,
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        raise SystemExit(f"C++ driver failed ({completed.returncode}): {completed.stderr}")

    tokens = completed.stdout.split()
    if len(tokens) != len(expected):
        raise AssertionError(f"C++ returned {len(tokens)} tokens, expected {len(expected)}")

    for index, (raw, want) in enumerate(zip(tokens, expected)):
        try:
            got = int(raw)
        except ValueError:
            raise AssertionError(f"case {index}: C++ emitted non-integer {raw!r}") from None
        if got != want:
            raise AssertionError(f"case {index}: C++={got} expected={want}")

    print(
        f"PASS: reinforcement rule matches across {sum(len(c) for c in counts)} counts cases "
        f"({len(NAMED_COUNTS)} documented), {len(kills)} kill cases, {len(swaps)} swap cases "
        f"({len(NAMED_KILL) + len(NAMED_SWAP)} documented), {len(swap_states)} swap-state "
        f"rejection cases ({len(NAMED_SWAP_STATE)} documented) and {len(bridges)} bridge-layer "
        f"cases ({len(NAMED_BRIDGE)} documented)"
    )


if __name__ == "__main__":
    main()
