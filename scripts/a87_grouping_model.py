# -*- coding: utf-8 -*-
"""Deterministic reference model for A87 weighted K-Means splitting.

This Python implementation is not the game runtime hook.  It defines the exact
grouping behaviour and test vectors that the later C++ engine extension must
match, using rational weighted centroids and stable object-id tie breaking.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Iterable, Sequence


@dataclass(frozen=True, order=True)
class Member:
    object_id: int
    x: int
    y: int
    value: int


@dataclass(frozen=True)
class Group:
    members: tuple[Member, ...]
    center_x: Fraction
    center_y: Fraction

    @property
    def total_value(self) -> int:
        return sum(member.value for member in self.members)

    @property
    def anchor_id(self) -> int:
        return min(member.object_id for member in self.members)


Center = tuple[Fraction, Fraction, int]


def _distance(member: Member, center: Center) -> Fraction:
    dx = Fraction(member.x) - center[0]
    dy = Fraction(member.y) - center[1]
    return dx * dx + dy * dy


def _centroid(members: Sequence[Member]) -> Center:
    total = sum(member.value for member in members)
    if total <= 0:
        raise ValueError("cluster has no positive member value")
    return (
        Fraction(sum(member.x * member.value for member in members), total),
        Fraction(sum(member.y * member.value for member in members), total),
        min(member.object_id for member in members),
    )


def _farthest_seeds(members: Sequence[Member], k: int) -> list[Center]:
    ordered = sorted(members, key=lambda member: member.object_id)
    selected = [ordered[0]]
    while len(selected) < k:
        centers = [(Fraction(item.x), Fraction(item.y), item.object_id) for item in selected]
        choices = [item for item in ordered if item not in selected]
        candidate = min(
            choices,
            key=lambda item: (
                -min(_distance(item, center) for center in centers),
                item.object_id,
            ),
        )
        selected.append(candidate)
    return [(Fraction(item.x), Fraction(item.y), item.object_id) for item in selected]


def _assign(members: Sequence[Member], centers: Sequence[Center]) -> list[list[Member]]:
    clusters: list[list[Member]] = [[] for _ in centers]
    for member in sorted(members, key=lambda item: item.object_id):
        index = min(
            range(len(centers)),
            key=lambda current: (_distance(member, centers[current]), centers[current][2], current),
        )
        clusters[index].append(member)
    return clusters


def _repair_empty_clusters(clusters: list[list[Member]], centers: Sequence[Center]) -> None:
    for empty_index, cluster in enumerate(clusters):
        if cluster:
            continue
        donors = [index for index, items in enumerate(clusters) if len(items) > 1]
        if not donors:
            raise RuntimeError("cannot repair an empty cluster")
        donor_index, member = min(
            (
                (index, candidate)
                for index in donors
                for candidate in clusters[index]
            ),
            key=lambda pair: (
                -_distance(pair[1], centers[pair[0]]),
                pair[1].object_id,
                pair[0],
            ),
        )
        clusters[donor_index].remove(member)
        clusters[empty_index].append(member)


def _kmeans(
    members: Sequence[Member],
    k: int,
    initial: Sequence[Center] | None = None,
    max_iterations: int = 32,
) -> list[Group]:
    centers = list(initial or _farthest_seeds(members, k))
    previous: tuple[tuple[int, ...], ...] | None = None
    for _ in range(max_iterations):
        clusters = _assign(members, centers)
        _repair_empty_clusters(clusters, centers)
        signature = tuple(tuple(item.object_id for item in cluster) for cluster in clusters)
        centers = [_centroid(cluster) for cluster in clusters]
        if signature == previous:
            break
        previous = signature
    return [
        Group(tuple(sorted(cluster, key=lambda item: item.object_id)), center[0], center[1])
        for cluster, center in zip(clusters, centers)
    ]


def _split_group(group: Group) -> tuple[Group, Group]:
    if len(group.members) < 2:
        raise ValueError("an overweight singleton cannot be split")
    pairs = [
        (left, right)
        for index, left in enumerate(group.members)
        for right in group.members[index + 1 :]
    ]
    left, right = min(
        pairs,
        key=lambda pair: (
            -((pair[0].x - pair[1].x) ** 2 + (pair[0].y - pair[1].y) ** 2),
            min(pair[0].object_id, pair[1].object_id),
            max(pair[0].object_id, pair[1].object_id),
        ),
    )
    initial = [
        (Fraction(left.x), Fraction(left.y), left.object_id),
        (Fraction(right.x), Fraction(right.y), right.object_id),
    ]
    first, second = _kmeans(group.members, 2, initial=initial)
    return first, second


def cluster_members(members: Iterable[Member], capacity: int = 30) -> tuple[Group, ...]:
    """Cluster members deterministically and recursively split overweight groups."""
    ordered = tuple(sorted(members, key=lambda member: member.object_id))
    if capacity <= 0:
        raise ValueError("capacity must be positive")
    if not ordered:
        return ()
    if len({member.object_id for member in ordered}) != len(ordered):
        raise ValueError("object IDs must be unique")
    for member in ordered:
        if not 1 <= member.value <= capacity:
            raise ValueError(f"member {member.object_id} value is outside 1..{capacity}")

    total = sum(member.value for member in ordered)
    k = max(1, (total + capacity - 1) // capacity)
    groups = _kmeans(ordered, k)
    while any(group.total_value > capacity for group in groups):
        overweight = [group for group in groups if group.total_value > capacity]
        target = min(
            overweight,
            key=lambda group: (-(group.total_value - capacity), group.anchor_id),
        )
        groups.remove(target)
        groups.extend(_split_group(target))

    groups.sort(key=lambda group: (group.center_x, group.center_y, group.anchor_id))
    return tuple(groups)


def signature(groups: Iterable[Group]) -> tuple[tuple[int, ...], ...]:
    """Stable test/debug representation using only member object IDs."""
    return tuple(tuple(member.object_id for member in group.members) for group in groups)

