# -*- coding: utf-8 -*-
"""Compare the exact C++ A87 grouping core with the Python reference model."""
from __future__ import annotations

import argparse
import random
import subprocess
from pathlib import Path

from a87_grouping_model import Member, cluster_members, signature


def encode(groups: tuple) -> str:
    if not groups:
        return "-"
    return "|".join(",".join(str(item) for item in group) for group in signature(groups))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", required=True, type=Path)
    args = parser.parse_args()

    cases: list[tuple[int, list[Member]]] = [
        (30, [Member(3, 8, 8, 10), Member(1, 0, 0, 10), Member(2, 1, 0, 10)]),
        (30, [
            Member(1, 0, 0, 10), Member(2, 1, 0, 10), Member(3, 2, 0, 10),
            Member(4, 100, 100, 10), Member(5, 101, 100, 10), Member(6, 102, 100, 10),
        ]),
        (30, [
            Member(1, 0, 0, 20), Member(2, 1, 0, 20),
            Member(3, 100, 0, 5), Member(4, 101, 0, 5),
        ]),
    ]

    rng = random.Random(0xA87)
    for _ in range(120):
        count = rng.randint(1, 32)
        members = [
            Member(index + 1, rng.randint(-256, 511), rng.randint(-256, 511), rng.randint(1, 30))
            for index in range(count)
        ]
        rng.shuffle(members)
        cases.append((30, members))

    # Large denominators force the C++ comparator through the former 64-bit
    # cross-product overflow boundary.
    cases.append((5000, [
        Member(index + 1, (index * 37) % 512, (index * 97) % 512, 30)
        for index in range(320)
    ]))

    lines = [str(len(cases))]
    expected: list[str] = []
    for capacity, members in cases:
        lines.append(f"{capacity} {len(members)}")
        lines.extend(f"{item.object_id} {item.x} {item.y} {item.value}" for item in members)
        expected.append(encode(cluster_members(members, capacity)))

    completed = subprocess.run(
        [str(args.exe)],
        input="\n".join(lines) + "\n",
        text=True,
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        raise SystemExit(f"C++ driver failed ({completed.returncode}): {completed.stderr}")

    actual = completed.stdout.splitlines()
    if len(actual) != len(expected):
        raise AssertionError(f"C++ returned {len(actual)} cases, expected {len(expected)}")
    for index, (left, right) in enumerate(zip(actual, expected)):
        if left != right:
            raise AssertionError(f"case {index} differs: C++={left!r}, Python={right!r}")

    print(f"PASS: C++/Python A87 grouping parity across {len(cases)} cases; health floor preserved")


if __name__ == "__main__":
    main()
