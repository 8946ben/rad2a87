# -*- coding: utf-8 -*-
"""Regression vectors for the deterministic A87 grouping reference model."""
from __future__ import annotations

from a87_grouping_model import Member, cluster_members, signature


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> None:
    one_group = cluster_members(
        [Member(3, 8, 8, 10), Member(1, 0, 0, 10), Member(2, 1, 0, 10)]
    )
    require(len(one_group) == 1, "total value 30 must remain one group")
    require(one_group[0].total_value == 30, "one-group total is wrong")

    spatial = [
        Member(1, 0, 0, 10), Member(2, 1, 0, 10), Member(3, 2, 0, 10),
        Member(4, 100, 100, 10), Member(5, 101, 100, 10), Member(6, 102, 100, 10),
    ]
    two_groups = cluster_members(spatial)
    require(signature(two_groups) == ((1, 2, 3), (4, 5, 6)), "spatial split regressed")

    weighted = cluster_members(
        [
            Member(1, 0, 0, 20), Member(2, 1, 0, 20),
            Member(3, 100, 0, 5), Member(4, 101, 0, 5),
        ]
    )
    require(all(group.total_value <= 30 for group in weighted), "overweight group survived split")
    require(len(weighted) >= 2, "weighted split did not create enough groups")

    forward = signature(cluster_members(spatial))
    backward = signature(cluster_members(reversed(spatial)))
    require(forward == backward, "input order changed deterministic result")

    try:
        cluster_members([Member(1, 0, 0, 31)])
    except ValueError:
        pass
    else:
        raise AssertionError("member value above capacity was accepted")

    require(cluster_members([]) == (), "empty input should produce no groups")
    print(f"PASS: deterministic A87 weighted K-Means split vectors; sample={forward}")


if __name__ == "__main__":
    main()
