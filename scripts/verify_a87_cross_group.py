# -*- coding: utf-8 -*-
"""Cross-check the C++ cross-group rule against an independent reference.

The truth table is enumerated exhaustively over every input combination, so a
wrong short-circuit order or an inverted flag cannot slip through.
"""
from __future__ import annotations

import argparse
import itertools
import subprocess
from pathlib import Path

# Attacker group ids: ungrouped (0) and a grouped unit (7).
ATTACKER_GROUPS = (0, 7)
# Target group ids: ungrouped (0), the attacker's own group (7), another group (9).
TARGET_GROUPS = (0, 7, 9)


def reference(
    attacker_group: int,
    target_group: int,
    allied: bool,
    attacker_safe: bool,
    target_safe: bool,
    safe_enabled: bool,
) -> bool:
    """Restates the intended rule in Python, deliberately written out longhand."""
    if not allied:
        return False
    if attacker_group == 0 or target_group == 0:
        return False
    if attacker_group == target_group:
        return False
    if safe_enabled and (attacker_safe or target_safe):
        return False
    return True


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", required=True, type=Path)
    args = parser.parse_args()

    cases = list(itertools.product(
        ATTACKER_GROUPS, TARGET_GROUPS, (False, True), (False, True), (False, True), (False, True)
    ))

    lines = [str(len(cases))]
    expected: list[bool] = []
    for attacker_group, target_group, allied, attacker_safe, target_safe, safe_enabled in cases:
        lines.append(" ".join(str(int(value)) for value in (
            attacker_group, target_group, allied, attacker_safe, target_safe, safe_enabled
        )))
        expected.append(reference(
            attacker_group, target_group, allied, attacker_safe, target_safe, safe_enabled
        ))

    completed = subprocess.run(
        [str(args.exe)],
        input="\n".join(lines) + "\n",
        text=True,
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        raise SystemExit(f"C++ driver failed ({completed.returncode}): {completed.stderr}")

    actual = completed.stdout.split()
    if len(actual) != len(expected):
        raise AssertionError(f"C++ returned {len(actual)} cases, expected {len(expected)}")

    for case, raw, want in zip(cases, actual, expected):
        got = raw == "1"
        if got != want:
            raise AssertionError(
                f"attackerGroup={case[0]} targetGroup={case[1]} allied={case[2]} "
                f"attackerSafe={case[3]} targetSafe={case[4]} safeEnabled={case[5]}: "
                f"C++={got} expected={want}"
            )

    # The scenarios the stage D handoff calls out by name, asserted explicitly so a
    # future refactor cannot quietly reinterpret them.
    named = {
        "same group, both outside": (7, 7, True, False, False, True, False),
        "other group, both outside": (7, 9, True, False, False, True, True),
        "other group, attacker inside": (7, 9, True, True, False, True, False),
        "other group, target inside": (7, 9, True, False, True, True, False),
        "other group, statue gone": (7, 9, True, False, False, True, True),
        "real enemy": (7, 9, False, False, False, True, False),
        "attacker ungrouped": (0, 9, True, False, False, True, False),
        "target ungrouped": (7, 0, True, False, False, True, False),
        "safe zone disabled": (7, 9, True, True, True, False, True),
    }
    for name, (ag, tg, allied, asafe, tsafe, enabled, want) in named.items():
        got = reference(ag, tg, allied, asafe, tsafe, enabled)
        if got != want:
            raise AssertionError(f"named scenario {name!r} reference says {got}, expected {want}")

    allowed = sum(1 for want in expected if want)
    print(f"PASS: cross-group rule matches across {len(cases)} combinations "
          f"({allowed} allowed) and {len(named)} named scenarios")


if __name__ == "__main__":
    main()
