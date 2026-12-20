# -*- coding: utf-8 -*-
"""Cross-check the C++ mining-factory entry rule against the docs/28 truth table.

Two independent things are asserted so a shared bug cannot hide:

1. The Python reference model (scripts/a87_mining_model.py) must reproduce every
   named scenario from docs/28 section 7.2 exactly. Those expectations are hard
   coded here from the document, so they are the ground truth, not a restatement.
2. The compiled C++ DecideMiningEntry must agree with the Python model on every
   case, enumerated exhaustively over all six booleans and the FortressCount
   boundaries 14/15/16 and MinerCount boundaries 19/20/21.
3. The managed-miner roster accounting (docs/28 section 7.3) is checked the same
   way: the Python model must reproduce the documented ramps (adds exactly one, no
   growth at 20, 0 -> 20 in 20 conversions, the 21st rejected, dead/respawning nodes
   still counting toward the cap), and the compiled C++ TryAddMinerNode must agree
   with the model on every ramp.

Style mirrors scripts/verify_a87_cross_group.py.
"""
from __future__ import annotations

import argparse
import itertools
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import a87_mining_model as model  # noqa: E402

# Design constants from docs/28 sections 1 and 5.1: both forms hold 15 fortress
# slots and cap managed miners at 20, and they start with no miner at all.
FORTRESS_CAPACITY = 15
MAX_MINERS = 20


def query(
    *,
    factory_enabled=True,
    factory_alive=True,
    same_owner=True,
    may_garrison=True,
    convertible=True,
    has_manager=True,
    fortress_count=0,
    miner_count=0,
) -> model.MiningEntryQuery:
    """Build a query with the design constants baked in."""
    return model.MiningEntryQuery(
        factory_enabled=factory_enabled,
        factory_alive=factory_alive,
        same_owner=same_owner,
        entrant_may_garrison=may_garrison,
        entrant_convertible=convertible,
        has_slave_manager=has_manager,
        fortress_count=fortress_count,
        fortress_capacity=FORTRESS_CAPACITY,
        miner_count=miner_count,
        max_miners=MAX_MINERS,
    )


# docs/28 section 7.2 table, transcribed row by row. The trailing tuple entry is the
# document's expected decision, independent of both the Python model and the C++ rule.
NAMED_CASES: list[tuple[str, model.MiningEntryQuery, int]] = [
    # The two rows that separate this design from the previous one sit at the top: a
    # fresh factory converts immediately instead of garrisoning, and the fortress only
    # fills once the miner roster is capped.
    ("fortress 0/15, miners 0", query(fortress_count=0, miner_count=0), model.CONVERT_TO_MINER),
    ("fortress 0/15, miners 19", query(fortress_count=0, miner_count=19), model.CONVERT_TO_MINER),
    ("fortress 14/15, miners 19", query(fortress_count=14, miner_count=19), model.CONVERT_TO_MINER),
    ("fortress 15/15, miners 19", query(fortress_count=15, miner_count=19), model.CONVERT_TO_MINER),
    ("fortress 0/15, miners 20", query(fortress_count=0, miner_count=20), model.NORMAL_ENTER),
    ("fortress 14/15, miners 20", query(fortress_count=14, miner_count=20), model.NORMAL_ENTER),
    ("fortress 15/15, miners 20", query(fortress_count=15, miner_count=20), model.REJECT),
    ("fortress 15/15, miners 21", query(fortress_count=15, miner_count=21), model.REJECT),
    ("not same owner", query(fortress_count=0, miner_count=0, same_owner=False), model.REJECT),
    # Not convertible: the entrant can never become a miner, so it follows the fortress
    # path -- garrison while a slot is free, refuse once the fortress is full too.
    ("not convertible, room", query(fortress_count=0, miner_count=0, convertible=False), model.NORMAL_ENTER),
    ("not convertible, full", query(fortress_count=15, miner_count=20, convertible=False), model.REJECT),
    # Marked convertible but the factory has no manager to host a miner: graceful
    # degradation to a normal garrison entry, never a swallowed infantry.
    ("no slave manager", query(fortress_count=0, miner_count=0, has_manager=False), model.NORMAL_ENTER),
    ("factory dead", query(fortress_count=0, miner_count=0, factory_alive=False), model.REJECT),
    # Not in the table but required by section 7.2 prose: a non-A87 factory is none of
    # our business, and the caller must fall through to the vanilla enter path.
    ("non-A87 factory", query(factory_enabled=False, fortress_count=0, miner_count=0), model.NOT_HANDLED),
    # Section 5.2 rule 2: an entrant that could never legally garrison is refused even
    # while a fortress slot is free, so it is not silently handed to the vanilla path.
    ("entrant cannot garrison", query(fortress_count=0, miner_count=0, may_garrison=False), model.REJECT),
]


# docs/28 section 7.3 ramps, transcribed from the prose. Each entry is
# (name, initialMinerCount, MaxMiners, attempts, expected_final, expected_successes).
# The expected pair is the document's own ground truth, independent of both the
# Python model and the C++ accounting.
NAMED_ROSTER: list[tuple[str, int, int, int, int, int]] = [
    ("adds exactly one", 0, MAX_MINERS, 1, 1, 1),
    ("no growth at cap", 20, MAX_MINERS, 1, 20, 0),
    ("no growth above cap", 21, MAX_MINERS, 1, 21, 0),
    ("0 -> 20 in 20", 0, MAX_MINERS, 20, 20, 20),
    ("21st rejected", 0, MAX_MINERS, 21, 20, 20),
    ("near cap", 19, MAX_MINERS, 2, 20, 1),
    ("long saturate", 0, MAX_MINERS, 60, 20, 20),
]


def exhaustive_cases() -> list[model.MiningEntryQuery]:
    """Every boolean combination across the capacity/miner boundaries."""
    cases: list[model.MiningEntryQuery] = []
    booleans = (False, True)
    for enabled, alive, owner, garrison, convertible, manager in itertools.product(
        booleans, repeat=6
    ):
        for fortress_count in (14, 15, 16):
            for miner_count in (19, 20, 21):
                cases.append(query(
                    factory_enabled=enabled,
                    factory_alive=alive,
                    same_owner=owner,
                    may_garrison=garrison,
                    convertible=convertible,
                    has_manager=manager,
                    fortress_count=fortress_count,
                    miner_count=miner_count,
                ))
    return cases


def roster_cases() -> list[tuple[str, int, int, int]]:
    """docs/28 7.3 named ramps plus a boundary sweep around the cap.

    The sweep starts are compared C++ vs model only (like the exhaustive entry
    cases); the named ramps above additionally anchor the model to the document.
    """
    cases = [(name, miner_count, max_miners, attempts)
             for name, miner_count, max_miners, attempts, _, _ in NAMED_ROSTER]
    for start in (0, 1, 10, 18, 19, 20, 21):
        for attempts in (0, 1, 2, 20, 21, 25):
            cases.append((f"sweep start={start} attempts={attempts}", start, MAX_MINERS, attempts))
    return cases


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", required=True, type=Path)
    args = parser.parse_args()

    # 1a. The Python model must reproduce the document's ground-truth entry table.
    for name, case, want in NAMED_CASES:
        got = model.decide(case)
        if got != want:
            raise AssertionError(
                f"named scenario {name!r}: python model={model.DECISION_NAMES[got]} "
                f"expected={model.DECISION_NAMES[want]}"
            )

    # 1b. The Python model must reproduce the document's ground-truth roster ramps.
    for name, miner_count, max_miners, attempts, want_count, want_successes in NAMED_ROSTER:
        got = model.simulate_roster(miner_count, max_miners, attempts)
        if got != (want_count, want_successes):
            raise AssertionError(
                f"roster scenario {name!r}: python model={got} "
                f"expected={(want_count, want_successes)}"
            )

    # 2. Feed every case to the compiled C++ core over the two-section protocol the
    #    driver implements -- <decisionCount> + decision lines + <rosterCount> +
    #    roster lines -- and require an item-by-item match with the Python model. The
    #    expected values come from the model, which section 1 already anchored to the
    #    document, so a shared short-circuit bug cannot hide on both sides at once.
    cases = [case for _, case, _ in NAMED_CASES] + exhaustive_cases()
    expected_decisions = [model.decide(case) for case in cases]

    inputs = roster_cases()
    expected_roster = [model.simulate_roster(miner_count, max_miners, attempts)
                       for _, miner_count, max_miners, attempts in inputs]

    lines = [str(len(cases))]
    for case in cases:
        lines.append(" ".join(str(value) for value in case.as_ints()))
    lines.append(str(len(inputs)))
    for _, miner_count, max_miners, attempts in inputs:
        lines.append(f"{miner_count} {max_miners} {attempts}")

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
    expected_tokens = len(cases) + 2 * len(inputs)
    if len(tokens) != expected_tokens:
        raise AssertionError(
            f"C++ returned {len(tokens)} tokens, expected {expected_tokens} "
            f"({len(cases)} decisions + {len(inputs)} roster pairs)"
        )

    for index, (case, raw, want) in enumerate(zip(cases, tokens[:len(cases)], expected_decisions)):
        try:
            got = int(raw)
        except ValueError:
            raise AssertionError(f"decision case {index}: C++ emitted non-integer {raw!r}") from None
        if got != want:
            raise AssertionError(
                f"decision case {index} {case.as_ints()}: "
                f"C++={model.DECISION_NAMES.get(got, got)} "
                f"expected={model.DECISION_NAMES[want]}"
            )

    roster_tokens = tokens[len(cases):]
    for index, ((name, miner_count, max_miners, attempts), want) in enumerate(zip(inputs, expected_roster)):
        raw_count = roster_tokens[2 * index]
        raw_successes = roster_tokens[2 * index + 1]
        try:
            got = (int(raw_count), int(raw_successes))
        except ValueError:
            raise AssertionError(
                f"roster case {index} ({name}): C++ emitted {raw_count!r} {raw_successes!r}"
            ) from None
        if got != want:
            raise AssertionError(
                f"roster case {index} ({name}) start={miner_count} cap={max_miners}: "
                f"C++={got} expected={want}"
            )

    converted = sum(1 for want in expected_decisions if want == model.CONVERT_TO_MINER)
    print(f"PASS: mining entry rule matches across {len(cases)} cases "
          f"({len(NAMED_CASES)} named, {converted} ConvertToMiner) and roster "
          f"accounting matches across {len(inputs)} ramps "
          f"({len(NAMED_ROSTER)} documented)")


if __name__ == "__main__":
    main()
