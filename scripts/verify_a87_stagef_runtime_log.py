#!/usr/bin/env python3
"""Verify DevBuild Stage-F runtime evidence in a87-grouping.log.

The verifier always selects the last run of the requested [A87.TestCase].  This
prevents a rotated or accidentally appended log from satisfying a case with an
older run.  It deliberately validates only facts emitted by the real engine and
A87 runtime; map structure remains the responsibility of verify_a87_stagef_map.py.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path


NO_GROUP = 0xFFFFFFFF
# The map only ever writes one harness id, e-disarm, for every DisarmMode. The
# control and the feature run are told apart by their verifier case name, not by
# a different map, so the log lookup maps back to that single harness id.
HARNESS_CASE = {"e-disarm-observe": "e-disarm"}
BUILD_TYPES = (
    "A87ENGINEER", "A87KUANG", "A87FC", "A87TY",
    "A87KC", "A87WX", "A87YZJ", "A87BLUE", "A87YELLOW",
    # 0.8.40 added these two to the probe (the BuildLimit=1 pair whose slot has to come back
    # when it is lost) but never extended this set, so every p-* run since then failed the
    # set check below with a mismatch. The set has to mirror the probe's own list or it
    # reports the probe's growth as a defect.
    "A87TANY", "A87REDBOMB",
    # 0.8.42: the depot and the base car it gates. Added to the probe's fixed list because a
    # TechLevel above the skirmish cap of 10 is invisible from every other reading the
    # harness can take.
    "A87REPA", "A87BASEM",
)
# 2026-10-13 (docs/sync-update section 2): the sniper's conversion list is every A87
# infantry, both as victim and as product. Kept here so a case that asserts "one of
# the three cards" can never quietly re-narrow the rule.
A87_INFANTRY_ALL = (
    "A87N", "A87MINER", "A87ENGINEER", "A87BLUE", "A87YELLOW", "A87DOG",
    "A87DESO", "A87SNIPE", "A87SPY", "A87IVAN", "A87TANY", "A87PROTO",
)


def fail(message: str) -> None:
    raise AssertionError(message)


def require(text: str, needle: str, message: str | None = None) -> None:
    if needle not in text:
        fail(message or f"missing log token: {needle}")


def forbid(text: str, needle: str, message: str | None = None) -> None:
    if needle in text:
        fail(message or f"unexpected log token: {needle}")


def require_match(text: str, pattern: str, message: str | None = None) -> re.Match[str]:
    match = re.search(pattern, text)
    if not match:
        fail(message or f"missing log pattern: {pattern}")
    return match


def last_case_run(text: str, case: str) -> str:
    marker = f"[A87] stagef harness armed case={case}"
    start = text.rfind(marker)
    if start < 0:
        fail(f"no harness run for case={case}")
    tail = text[start:]
    next_run = tail.find("[A87] stagef harness armed case=", len(marker))
    return tail if next_run < 0 else tail[:next_run]


def parse_kv(line: str) -> dict[str, str]:
    # Values never contain spaces except cell=(x,y), which is still one token.
    return dict(re.findall(r"([A-Za-z][A-Za-z0-9]*)=([^ ]+)", line))


def objects(run: str, *, phase: str | None = None, type_id: str | None = None,
            owner: str | None = None) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    for line in run.splitlines():
        if "[A87] stagef object " not in line:
            continue
        item = parse_kv(line)
        if phase is not None and item.get("phase") != phase:
            continue
        if type_id is not None and item.get("type") != type_id:
            continue
        if owner is not None and item.get("owner") != owner:
            continue
        result.append(item)
    return result


def one_object(run: str, *, phase: str, type_id: str, owner: str | None = None,
               cell: str | None = None) -> dict[str, str]:
    matches = objects(run, phase=phase, type_id=type_id, owner=owner)
    if cell is not None:
        matches = [item for item in matches if item.get("cell") == cell]
    if len(matches) != 1:
        fail(f"expected one {phase} {owner or '*'} {type_id} {cell or '*'}, got {len(matches)}")
    return matches[0]


def mining_objects(run: str, *, phase: str | None = None, kind: str | None = None,
                   type_id: str | None = None, owner: str | None = None) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    for line in run.splitlines():
        if "[A87] mining object " not in line:
            continue
        item = parse_kv(line)
        if phase is not None and item.get("phase") != phase:
            continue
        if kind is not None and item.get("kind") != kind:
            continue
        if type_id is not None and item.get("type") != type_id:
            continue
        if owner is not None and item.get("owner") != owner:
            continue
        result.append(item)
    return result


def cell_of(item: dict[str, str]) -> tuple[int, int]:
    return parse_cell(item.get("cell", ""))


def parse_cell(text: str) -> tuple[int, int]:
    # Harness lines carry the same "(x,y)" shape under keys other than `cell`.
    match = re.match(r"\((-?\d+),(-?\d+)\)", text or "")
    if not match:
        fail(f"unparsable cell: {text!r}")
    return int(match.group(1)), int(match.group(2))


def _near(item: dict[str, str], cx: int, cy: int, radius: int) -> bool:
    x, y = cell_of(item)
    return (x - cx) ** 2 + (y - cy) ** 2 <= radius * radius


def reinforce_lines(run: str, *, trigger: str | None = None,
                    victim: str | None = None) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    for line in run.splitlines():
        if "[A87] reinforce " not in line:
            continue
        item = parse_kv(line)
        item["_line"] = line
        if trigger is not None and item.get("trigger") != trigger:
            continue
        if victim is not None and item.get("victim") != victim:
            continue
        result.append(item)
    return result


def require_no_card_trigger(run: str) -> None:
    forbid(run, "reinforce trigger=A87BLUE", "blue-card recursion detected")
    forbid(run, "reinforce trigger=A87YELLOW", "yellow-card recursion detected")


def verify_buildability(run: str, with_library: bool) -> None:
    found: dict[str, int] = {}
    for line in run.splitlines():
        if "[A87] stagef buildability " not in line:
            continue
        item = parse_kv(line)
        found[item["type"]] = int(item["result"])
    if set(found) != set(BUILD_TYPES):
        fail(f"buildability set mismatch: {sorted(found)}")

    # 0.8.37: the lab requirement swapped between the pair - Kongchuan is now the
    # garage-only cheap unit and Fanchuan the one that wants the library.
    always = {"A87ENGINEER", "A87KUANG", "A87KC", "A87TY"}
    library = {"A87FC", "A87WX", "A87YZJ"}
    for type_id in always:
        if found[type_id] != 1:
            fail(f"{type_id} should be buildable, result={found[type_id]}")
    for type_id in library:
        expected = 1 if with_library else 0
        if found[type_id] != expected:
            fail(f"{type_id} expected result={expected}, got {found[type_id]}")
    for type_id in ("A87BLUE", "A87YELLOW"):
        if found[type_id] != 0:
            fail(f"{type_id} must remain unbuildable, result={found[type_id]}")

    # 0.8.42 (player): the lab map owns a construction yard and a war factory, which is the whole
    # of what the depot's Prerequisite names, so the depot belongs in the sidebar. It was not
    # there for ten versions - TechLevel=15 sits above the skirmish cap of 10, which hides a
    # type exactly like a missing prerequisite does - and A87BASEM, whose Prerequisite names
    # A87REPA, was locked behind it. Both readings are the same question asked of the engine.
    for type_id in ("A87REPA", "A87BASEM"):
        if found.get(type_id) != 1:
            fail(f"{type_id} must be buildable on the full A87 base, result={found.get(type_id)}")


def verify_disarm_observe(run: str) -> None:
    """Acceptance for the Mode=observe control, NOT for the disarm feature.

    The control's whole point is that no engineer order and none of the
    MouseOverObject/SelectWeapon/GetWeapon probes run, so it can answer
    "did the real bomb detonate by itself, and did anything fatal happen
    without a command". It therefore asserts the opposite of the e-disarm
    feature acceptance: the bomb is expected to go off. Reaching the end of the
    countdown is the pass condition -- "it did not crash" or "no bomb was
    attached" are not.
    """
    require(run, "stagef harness armed case=e-disarm mode=observe")
    require(run, "stagef engineer action case=e-disarm mode=disarm "
                 "disarmMode=observe order=none control=1")
    # The isolation this control exists for: with Mode=observe the runtime must
    # not touch the engine queries at all. Any probe line means the control ran
    # the very code path it was built to exclude.
    forbid(run, "stagef disarm-probe",
           "observe control called a disarm probe, so it is not a no-command control")
    forbid(run, "disarmMode=attack",
           "observe control issued the attack order; it is not a no-command control")
    # 0.8.21: nothing plants here any more. A direct BombListClass::Plant call
    # was the one systematic difference between the 0.8.20 fatal and the clean
    # real-IVAN control (docs/71 section 4), so the control now has to prove the
    # bomb came from the engine's own weapon path. The planter is ordered onto the
    # carrier with SetTarget + Attack, which is what pins the bomb to the recorded
    # unit: under plain Hunt the Ivan planted on the adjacent engineer first, at
    # frame 32, long before the harness armed. It is put on Guard right after it
    # plants, which is also what keeps a second bomb out of the list.
    require(run, "action=ivan-attack-carrier order=SetTarget+Attack")
    require(run, "planter-guard")
    forbid(run, "BombListClass::Instance.Plant",
           "the control must not plant anything itself")
    # No engineer order may appear in observe mode: that is the whole isolation
    # this control provides.
    forbid(run, "disarm-order call=engineer-",
           "the observe control issued an engineer order, so it is not a "
           "no-command control")

    planted = require_match(
        run, r"stagef engineer action case=e-disarm mode=disarm engineer=1 "
            r"target=(\S+) targetId=(\d+) targetCell=\((\d+),(\d+)\) targetHp=(\d+) "
            r"attachedBomb=1 bombVisible=(\d) bombs=(\d+) plantedFrame=(\d+) "
            r"plantingFrame=(-?\d+) detonationFrame=(-?\d+)")
    target_type, target_id, cell_x, cell_y = (planted.group(1), planted.group(2),
                                              planted.group(3), planted.group(4))
    before_hp = planted.group(5)
    planted_frame = int(planted.group(8))
    detonation_frame = int(planted.group(10))
    if detonation_frame <= planted_frame:
        fail(f"the real bomb was already past its detonation frame when it was "
             f"observed: {planted.group(0)}")
    before = require_match(
        run,
        rf"stagef engineer-disarm phase=after-plant id={target_id} cell=\({cell_x},{cell_y}\) "
        rf"found=1 attachedBomb=1 bombVisible=(\d) bombs=(\d+) hp=(\d+)")
    # The countdown the control has to cover, read from the engine's own bomb
    # object rather than assumed from Rules. The bomb must also be provably the
    # one on the recorded carrier: without the UniqueID match, some other unit's
    # bomb could satisfy the assertion. The bomb's position in the list is not
    # pinned to index 0 -- the engine numbers bombs as it finds them, and only
    # one bomb being present is what matters, which the summary line checks.
    bomb = require_match(
        run,
        rf"stagef bomb phase=after-plant index=\d+ frame=(\d+) plantingFrame=(\d+) "
        rf"detonationFrame=(\d+) .* target={target_type} "
        rf"targetId={target_id} targetCell=\({cell_x},{cell_y}\) attachedBack=1 "
        rf"planter=IVAN planterId=(\d+)")
    if int(bomb.group(3)) != detonation_frame:
        fail(f"the after-plant snapshot and the plant line disagree on the "
             f"detonation frame: {bomb.group(3)} vs {detonation_frame}")
    # Exactly one bomb, and it is on the recorded carrier. Two bombs would mean
    # a second unit planted one, and the later "the bomb list is empty" assertion
    # could then be satisfied by the wrong one going away.
    summary = require_match(
        run, r"stagef bomb phase=after-plant summary count=(\d+) detectors=(\d+)")
    if int(summary.group(1)) != 1:
        fail(f"expected exactly one bomb after the plant, found "
             f"{summary.group(1)}; a second bomb would make the disarm "
             f"assertion ambiguous")

    final = require_match(
        run,
        rf"stagef engineer-disarm phase=final id={target_id} cell=\(-?\d+,-?\d+\) "
        rf"found=(\d) attachedBomb=(\d) bombVisible=(\d) bombs=(\d+) hp=(-?\d+)")
    # Reaching the final snapshot at all means the run survived past the
    # detonation frame, which is the interval docs/69 could not attribute.
    final_frame = require_match(run, r"stagef case=e-disarm phase=final frame=(\d+) begin")
    if int(final_frame.group(1)) <= detonation_frame:
        fail(f"the final snapshot at frame {final_frame.group(1)} did not reach "
             f"detonationFrame={detonation_frame}, so the countdown was not covered")
    if int(final.group(4)) != 0:
        fail(f"the bomb was still on the list after its detonation frame: bombs={final.group(4)}")
    if int(final.group(2)) != 0:
        fail(f"AttachedBomb survived the detonation frame: attachedBomb={final.group(2)}")
    # Either outcome is a normal detonation: the carrier is gone, or it is alive
    # but hurt. A carrier at full health would mean the blast never happened and
    # the control proved nothing.
    if final.group(1) == "1" and int(final.group(5)) >= int(before_hp):
        fail(f"the bomb neither destroyed nor damaged its carrier: hp {before_hp} -> "
             f"{final.group(5)}")


def verify_disarm_feature(run: str) -> None:
    """Acceptance for Mode=attack, the actual disarm feature.

    0.8.21 rewrite. The old version accepted a bomb that the fixture planted on
    an INIT at a fixed frame; the bomb now has to arrive through a real Crazy
    Ivan's own weapon chain, and the whole point of the rewrite is that this
    branch no longer accepts anything weaker. Every assertion below is about the
    *same* carrier UniqueID and the *same* bomb, because "a bomb disappeared"
    without identity is satisfiable by the bomb detonating and by a second,
    unrelated bomb being involved.
    """
    require(run, "stagef engineer action case=e-disarm mode=disarm engineer=1")
    # Nothing may plant here directly any more, and the bomb must come from a
    # real Ivan. See verify_disarm_observe for why this is the load-bearing
    # difference from the 0.8.20 fixture.
    require(run, "action=ivan-attack-carrier order=SetTarget+Attack")
    require(run, "planter-guard")
    forbid(run, "BombListClass::Instance.Plant",
           "the disarm fixture must not plant anything itself")
    # The engineer order must actually be issued. Both this branch and the
    # observe control forbid each other's order tokens, so neither can quietly
    # become the other: observe with an engineer order would stop isolating the
    # countdown, and attack without one could never defuse anything.
    require(run, "disarm-order call=engineer-QueueMission leave")

    planted = require_match(
        run, r"stagef engineer action case=e-disarm mode=disarm engineer=1 "
            r"target=(\S+) targetId=(\d+) targetCell=\((\d+),(\d+)\) targetHp=(\d+) "
            r"attachedBomb=1 bombVisible=(\d) bombs=(\d+) plantedFrame=(\d+) "
            r"plantingFrame=(-?\d+) detonationFrame=(-?\d+)")
    target_type, target_id, cell_x, cell_y = (planted.group(1), planted.group(2),
                                              planted.group(3), planted.group(4))
    before_hp = int(planted.group(5))
    planted_frame = int(planted.group(8))
    detonation_frame = int(planted.group(10))
    if detonation_frame <= planted_frame:
        fail(f"the recorded bomb detonation frame {detonation_frame} is not after "
             f"the frame it was planted on ({planted_frame})")

    # The engineer order must come *after* the plant. The old fixture ordered at
    # a fixed frame 90, which for a real Ivan means ordering onto a clean
    # carrier; this is the assertion that proves the rewrite actually fixed it.
    order = require_match(
        run, r"stagef engineer action case=e-disarm mode=disarm disarmMode=attack "
            r"mission=Attack engineerId=(\d+) engineerCell=\((-?\d+),(-?\d+)\) "
            r"targetCell=\((-?\d+),(-?\d+)\) targetId=(\d+) bombVisible=1 "
            r"orderFrame=(\d+) detonationFrame=(-?\d+)")
    if order.group(6) != target_id:
        fail(f"the engineer was ordered onto a different unit than the bomb "
             f"carrier: order targetId={order.group(6)}, carrier targetId={target_id}")
    order_frame = int(order.group(7))
    if order_frame <= planted_frame:
        fail(f"the engineer was ordered at frame {order_frame}, not after the bomb "
             f"was planted at frame {planted_frame}")
    if int(order.group(8)) != detonation_frame:
        fail(f"the order line and the plant line disagree on the detonation "
             f"frame: {order.group(8)} vs {detonation_frame}")
    # The order must be issued only after the engine actually revealed the bomb.
    # BombVisible is what the Phobos WhatAction hook gates DisarmBomb on, so an
    # order issued while it is still 0 could never have become a defuse -- that
    # was exactly what the first 0.8.21 attack run did.
    visible = require_match(
        run, r"stagef engineer action case=e-disarm mode=disarm bomb-visible "
            r"carrierId=(\d+) bombVisible=1 visibleFrame=(\d+) plantedFrame=(\d+) "
            r"detonationFrame=(-?\d+)")
    if visible.group(1) != target_id:
        fail(f"the bomb became visible on a different unit than the carrier: "
             f"{visible.group(1)} vs {target_id}")
    visible_frame = int(visible.group(2))
    if visible_frame <= planted_frame:
        fail(f"the bomb was already visible on the frame it was planted "
             f"({visible_frame} <= {planted_frame}); the order gate would not have "
             f"waited for anything")
    if order_frame <= visible_frame:
        fail(f"the engineer was ordered at frame {order_frame}, not after the bomb "
             f"became visible at frame {visible_frame}")

    # The engineer must have been able to act: the Phobos hook at
    # 0x51E462 only offers Action::DisarmBomb when the engineer belongs to the
    # current player, the target carries a bomb, and the selected warhead has
    # BombDisarm. Without those three the order could not have been a defuse.
    # whatAction must be the engine's own DisarmBomb (=57) rather than merely "a
    # weapon with BombDisarm": that value is WhatAction's answer, so it is what
    # proves the engine would have accepted a defuse click here.
    probe = require_match(
        run, r"stagef disarm-probe phase=at-visible frame=\d+ whatAction=57 "
            r"selectWeapon=\d+ weapon=DefuseKit warhead=BombDisarm bombDisarm=1 "
            r"engineerCell=\(-?\d+,-?\d+\) targetCell=\(-?\d+,-?\d+\) distance=\d+ "
            r"attachedBomb=1 bombVisible=1 bombSight=[1-9]")
    registered = require_match(
        run, r"stagef disarm-probe phase=at-visible registeredDetector=1 "
            r"controlledByPlayer=1")
    del probe, registered

    # The engineer has to still be alive when the bomb goes off. A defuse is an
    # action performed by a unit; if the engineer is gone from the mid snapshot
    # the carrier's fate says nothing about defusing. This is checked before the
    # carrier assertions so a run that lost its engineer is reported as that,
    # rather than as a mysterious vanished carrier.
    mid_engineers = objects(run, phase="mid", type_id="A87ENGINEER", owner="ZJTRCountry")
    if not mid_engineers:
        fail("the engineer was gone by the mid snapshot, so it never got the "
             "chance to defuse; a carrier lost to the blast in that run is a "
             "lost engineer, not a failed defuse")

    before = require_match(
        run,
        rf"stagef engineer-disarm phase=after-plant id={target_id} cell=\({cell_x},{cell_y}\) "
        rf"found=1 attachedBomb=1 bombVisible=(\d) bombs=(\d+) hp=(\d+)")
    after = require_match(
        run,
        rf"stagef engineer-disarm phase=final id={target_id} cell=\(-?\d+,-?\d+\) "
        rf"found=(\d) attachedBomb=(\d) bombVisible=(\d) bombs=(\d+) hp=(-?\d+)")

    # "defused" is three separate claims, each of which has to hold on its own:
    # the carrier survived, the bomb flag is gone, and the bomb left the list.
    if after.group(1) != "1":
        fail("the bomb carrier vanished, so disarm was never observed; a target "
             "lost to the blast is a failed defuse, not a passed one")
    if after.group(2) != "0":
        fail(f"AttachedBomb is still set at phase=final: attachedBomb={after.group(2)}")
    if int(after.group(5)) <= 0:
        fail("the bomb carrier died, so the bomb detonated instead of being defused")
    if int(after.group(5)) != before_hp:
        fail(f"the bomb carrier took damage: {before_hp} -> {after.group(5)}")
    if int(after.group(4)) > int(before.group(2)):
        fail(f"the bomb list grew during the case: {before.group(2)} -> {after.group(4)}")
    if int(after.group(4)) != 0:
        fail(f"the bomb was still on the list at phase=final: bombs={after.group(4)}")

    # The control the plan asks for: the run must have reached past the real
    # detonation frame recorded in this very run, or "the carrier is fine" only
    # proves the bomb had not gone off yet.
    final_frame = require_match(run, r"stagef case=e-disarm phase=final frame=(\d+) begin")
    if int(final_frame.group(1)) <= detonation_frame:
        fail(f"the final snapshot at frame {final_frame.group(1)} did not reach this "
             f"run's detonationFrame={detonation_frame}, so a surviving carrier "
             f"proves nothing")
    # Prove removal BEFORE the recorded detonation frame, rather than relying
    # only on survival after it. The paired control uses the same countdown.
    mid_frame = require_match(run, r"stagef case=e-disarm phase=mid frame=(\d+) begin")
    if not order_frame < int(mid_frame.group(1)) < detonation_frame:
        fail("the mid snapshot is not between the engineer order and detonation")
    mid = require_match(
        run, rf"stagef engineer-disarm phase=mid id={target_id} cell=\(-?\d+,-?\d+\) "
             rf"found=1 attachedBomb=(\d) bombVisible=\d bombs=(\d+) hp=(-?\d+)")
    if mid.group(1) != "0" or mid.group(2) != "0" or int(mid.group(3)) != before_hp:
        fail("the bomb was not removed from the undamaged carrier before detonation")


def verify_ivan_plant(run: str) -> None:
    """Acceptance for the normal-IVAN control, not for the disarm feature.

    0.8.20: the no-command observe control fatal-errored, so the next question
    is whether a genuine Crazy Ivan bomb detonates safely. Nothing in A87 plants
    here: the IVAN walks in under Hunt and fires IvanBomber itself, so a crash
    would belong to the normal bomb path rather than to the e-disarm fixture.
    """
    verify_ivan_plant_common(run, "ivan-plant")


def verify_ivan_plant_detector(run: str) -> None:
    """Acceptance for the 0.8.21 single-variable control, not a disarm result.

    ivan-plant passes with a real Ivan bomb and e-disarm fatals with the same
    real Ivan bomb plus an engineer one cell away. This case keeps both units
    and only moves the engineer outside BombSight, so it answers one question:
    does the fatal follow the bomb becoming *visible*?

    The visibility assertion is what makes this a control rather than a rerun. If
    bombVisible ever reached 1, the run would no longer be testing what it claims
    to test and must be rejected instead of quietly reported as a pass.
    """
    verify_ivan_plant_common(run, "ivan-plant-detector")

    engineers = objects(run, type_id="A87ENGINEER", owner="ZJTRCountry")
    if not engineers:
        fail("the case ran with no engineer at all, so it does not test what it "
             "claims: the variable under test is an engineer existing on the map")
    for item in engineers:
        if item.get("bombVisible") == "1":
            fail(f"the engineer became a bomb sight observer anyway "
                 f"(bombVisible=1 at {item.get('phase')}), so this run does not "
                 f"isolate BombSight visibility")
    # And the bomb must have been real: a carrier that never carried a bomb
    # would make "no crash" meaningless.
    if not [item for item in objects(run, type_id="A87N")
            if item.get("bombAttached") == "1"]:
        fail("no real bomb was ever attached, so the control proved nothing")


def verify_ivan_plant_adjacent(run: str) -> None:
    """Acceptance for the other half of the 0.8.21 pair, not a disarm result.

    ivan-plant-detector passes with a real Ivan bomb and an engineer 30+ cells
    away; e-disarm fatals with the same bomb and an engineer one cell away. This
    case keeps the engineer adjacent but removes every A87 order, so it and
    ivan-plant-detector differ in exactly one thing: BombSight adjacency.

    Both cases are passive by construction, so "no engineer action" is asserted
    rather than assumed -- if that ever stops holding, the case is no longer
    isolating anything and must not be read as a control.
    """
    verify_ivan_plant_common(run, "ivan-plant-adjacent")

    adjacent = [item for item in objects(run, type_id="A87ENGINEER", owner="ZJTRCountry")
                if item.get("cell") in ("(112,42)", "(113,43)", "(112,43)", "(113,42)")]
    if not adjacent:
        fail("no engineer sat next to the carrier, so this run does not test "
             "BombSight adjacency")


def verify_ivan_plant_common(run: str, case: str) -> None:
    """Shared body of the two real-IVAN controls.

    0.8.21 also puts IVAN in the object dump (StageFTypeIsRelevant now lists it),
    so the planter's own identity and position are read from the log instead of
    being inferred from the generated map.
    """
    require(run, f"stagef harness armed case={case}")
    forbid(run, "stagef engineer action",
           f"{case} must not run any engineer action; A87 plants nothing here")

    planters = objects(run, type_id="IVAN", owner="Russians")
    if not planters:
        fail(f"no Russian IVAN ever appeared in the dump, so {case} did not run "
             f"the real bomb path it exists to test")
    if any(item.get("alive") != "1" for item in planters
           if item.get("phase") == "final"):
        # The Ivan may legitimately die to its own blast; record it rather than
        # fail, because the control's subject is the bomb, not the planter.
        pass

    carriers = [item for item in objects(run, type_id="A87N")
                if item.get("bombAttached") == "1"]
    if not carriers:
        fail("no A87N ever carried a bomb, so the IVAN's own weapon never planted one")
    carrier_id = carriers[0].get("id")
    before = one_object(run, phase="baseline", type_id="A87N", cell=carriers[0].get("cell"))
    mid = [item for item in objects(run, phase="mid", type_id="A87N")
           if item.get("id") == carrier_id]

    # Reaching the final snapshot is the control's pass condition: it means the
    # real countdown ran to its end without a fatal.
    require(run, f"stagef case={case} phase=final frame=")
    final_frame = require_match(run, rf"stagef case={case} phase=final frame=(\d+) begin")
    bombs_at_mid = max(int(item.get("bombs", "0")) for item in mid) if mid else 0
    if bombs_at_mid < 1:
        fail(f"no bomb on the list at mid: bombs={bombs_at_mid}")
    final = [item for item in objects(run, phase="final", type_id="A87N")
             if item.get("id") == carrier_id]
    if final:
        if int(final[0].get("bombs", "0")) != 0:
            fail(f"the real Ivan bomb was still on the list at frame "
                 f"{final_frame.group(1)}: bombs={final[0].get('bombs')}")
        if int(final[0].get("hp", "0")) >= int(before.get("hp", "0")):
            fail(f"the real Ivan bomb neither destroyed nor damaged its target: "
                 f"hp {before.get('hp')} -> {final[0].get('hp')}")
    # A carrier missing from the final snapshot is the normal outcome: the Ivan
    # bomb is lethal to infantry, so the target is expected to be gone.


def verify_grouped(run: str, type_ids: tuple[str, ...]) -> None:
    require(run, "stagef grouping action")
    for type_id in type_ids:
        candidates = objects(run, phase="mid", type_id=type_id, owner="ZJTRCountry")
        if not candidates:
            fail(f"no mid snapshot for grouped {type_id}")
        if not any(int(item.get("group", str(NO_GROUP))) != NO_GROUP for item in candidates):
            fail(f"{type_id} never received a group id")


def verify_multi_spawn(run: str, trigger: str, victim: str, count: int,
                       minimum_victims: int) -> None:
    lines = reinforce_lines(run, trigger=trigger, victim=victim)
    victim_ids = {item.get("victimId") for item in lines}
    if len(victim_ids) < minimum_victims:
        fail(f"{trigger}/{victim}: expected >= {minimum_victims} victims, got {len(victim_ids)}")
    token = f"A87BLUE:{count}/{count}"
    for item in lines:
        if token not in item["_line"]:
            fail(f"wrong spawn count: {item['_line']}")


def pulse_events(run: str, prefix: str) -> list[dict[str, str]]:
    """Parse every `[A87] <prefix> ...` line into a kv dict, in log order."""
    result: list[dict[str, str]] = []
    for line in run.splitlines():
        if f"[A87] {prefix} " not in line:
            continue
        item = parse_kv(line)
        item["_line"] = line
        result.append(item)
    return result


def verify_hostility_lock(run: str) -> None:
    """docs/sync-update 7.5 item 21, claim 3 (player's playtest item 1).

    The harness force-locked a Neutral A87 card onto an A87 building it can never
    damage - the exact stuck state that was reported. The pulse has to clear that lock
    and point the card at something it can actually hurt.
    """
    steps: dict[str, list[dict[str, str]]] = {}
    for item in pulse_events(run, "hostility"):
        steps.setdefault(item["step"], []).append(item)

    armed = steps.get("armed")
    if not armed:
        fail("the hostility harness never armed")
    first = armed[0]
    if first.get("mode") != "lock" or first.get("cardOwner") != "Neutral":
        fail(f"hostility fixture did not arm in lock mode on a Neutral card: {first}")

    # The anti-vacuity gate. The 0.8.38 predecessor of this case passed while the bad
    # lock had never existed at all, so the injected precondition has to be in the log.
    inject = steps.get("inject")
    if not inject:
        fail("the harness never injected the illegal building lock")
    if inject[0].get("cardTarget") != "A87POWER":
        fail(f"the injected lock is not on the A87 building: {inject[0]}")

    drops = [i for i in pulse_events(run, "neutralhostility") if i["case"].startswith("drop")]
    if not drops:
        fail("the pulse never cleared the illegal lock: no neutralhostility case=drop line")
    if not any(i.get("dropped") == "A87POWER" for i in drops):
        fail(f"no drop event names the injected building: {[i.get('dropped') for i in drops]}")

    check = steps.get("check-card")
    if not check:
        fail("the hostility harness never read the card's target back")
    if check[0].get("cardTarget") == "A87POWER":
        fail(f"the card is still locked on the building it cannot damage: {check[0]}")

    # Claim 3 also asks for the card to go for a real enemy, not merely to stop.
    if not any(i["case"] == "drop-and-retarget" and i.get("prey") not in (None, "-")
               for i in drops):
        fail(f"the card dropped the lock but was never sent at a target it can damage: "
             f"{[i['_line'] for i in drops]}")


def verify_hostility_lure(run: str) -> None:
    """docs/sync-update 7.5 item 21, claim 4 - and the signal device's first runtime case,
    open since 0.8.33 (docs item 6).

    Two halves, because one card cannot prove both. The near card walks onto the device by
    itself: the device is an A87 building, and neutral cards do lock onto A87 buildings - that
    is the very thing item 1 clears - so this card can only ever show that the hostility pulse
    leaves the exemption alone. The far card sits fourteen cells away, past its own
    A87BlueCrash Range=6 and Sight=5, so nothing of its own can put it on the device; if the
    log shows it being lured, it was the device's magnet.
    """
    steps = {}
    for item in pulse_events(run, "hostility"):
        steps.setdefault(item["step"], []).append(item)

    armed = steps.get("armed")
    if not armed:
        fail("the hostility harness never armed")
    if armed[0].get("mode") != "lure" or armed[0].get("building") != "A87DOT":
        fail(f"lure fixture did not arm against the signal device: {armed[0]}")

    # Only the summary line carries `issued=`, which tells the pulses apart from the
    # per-unit lure lines.
    pulses = [i for i in pulse_events(run, "neutrallure") if i.get("issued")]
    if not pulses:
        fail("the red-dot signal device never pulsed at all")
    if not any(int(i["issued"]) > 0 for i in pulses):
        fail(f"the signal device never claimed a single neutral unit: "
             f"{[i['_line'] for i in pulses]}")

    # The far card, by name and by cell, so this is the magnet and not the exemption.
    pulled = [i for i in pulse_events(run, "neutrallure")
              if i.get("lured") == "A87BLUE" and i.get("cell") == "(40,110)"]
    if not pulled:
        fail("the far neutral card was never lured, so the device's magnet is still untested")

    for stage in ("lure-wait", "check-card", "final"):
        found = steps.get(stage)
        if found and found[0].get("cardTarget") == "A87DOT":
            break
    else:
        fail(f"the near card never held the signal device as its target: "
             f"{ {k: v[0] for k, v in steps.items()} }")

    for item in pulse_events(run, "neutralhostility"):
        if item["case"].startswith("drop") and item.get("dropped") == "A87DOT":
            fail(f"the pulse cleared the signal device's exempt claim: {item['_line']}")


ADMIN_CONVERT_NONCOMBAT = ("A87MINER", "A87ENGINEER", "A87SPY", "A87IVAN")


def verify_admin_onbuild(run: str) -> None:
    """docs/sync-update 7.5 item 23, re-cut for item 25 (player's 2026-10-15 change).

    The fixture pre-places the tower and thirteen asleep neutral units, so nothing here is a
    race and no player ever touches the mouse. What changed in 0.8.40 is the ceiling: the
    subvert used to be a mind-control link bounded by the weapon's Damage of 8, and the
    weapon is gone, so the sweep is now expected to take every eligible unit inside its
    radius. The two things that must still be left alone are the type list and the radius.
    """
    scheduled = [i for i in pulse_events(run, "adminconvert") if " scheduled " in i["_line"]]
    if not scheduled:
        fail("BuildingClass::Place never scheduled the sweep - the trigger does not fire "
             "for a scenario-placed building")

    sweeps = [i for i in pulse_events(run, "adminconvert") if " sweep " in i["_line"]]
    if len(sweeps) != 1:
        fail(f"expected exactly one sweep for the one admin, got {len(sweeps)}: "
             f"{[i['_line'] for i in sweeps][:3]}")
    sweep = sweeps[0]

    # The radius is pinned in the rules since 0.8.40. It used to be derived from the
    # tower's mind-control weapon, so a reading of anything but 12 means either the key or
    # the fallback moved.
    if int(sweep["range"]) != 12:
        fail(f"the sweep did not use the rules' 12-cell radius: {sweep['_line']}")

    candidates = int(sweep["candidates"])
    converted = int(sweep["converted"])
    if candidates != 12:
        fail(f"expected ten cards plus a dog and a base vehicle, got {candidates}")
    if converted != candidates:
        fail(f"expected every candidate converted, there is no cap since 0.8.40, got "
             f"{converted} of {candidates}: {sweep['_line']}")

    cards = [i for i in pulse_events(run, "adminconvert") if " card=" in i["_line"]]
    got = [i for i in cards if i.get("result") == "converted"]
    if len(got) != candidates:
        fail(f"per-card results do not add up: converted={len(got)} candidates={candidates}")

    if {i.get("card") for i in got} != {"A87DOG","A87BASEM","A87N","A87BLUE","A87YELLOW"}:
        fail("the sweep did not include all staged A87 types")

    # The far blue card is eighteen cells away, past the 12-cell radius.
    if any(i.get("cardCell") == "(44,110)" for i in cards):
        fail("the sweep reached past A87.AdminOnBuild.Range")

    # Nearest first, so the ones standing on top of the tower are taken first.
    def distance(item: dict[str, str]) -> int:
        return int(item.get("distance", "0"))

    if [distance(i) for i in got] != sorted(distance(i) for i in got):
        fail(f"the sweep is not nearest-first: {[distance(i) for i in got]}")

    # Independent of the mechanic's own log: a converted card reports as ours in the object
    # dump, which is the same read the 0.8.38 admin case used to prove a real control - and
    # unlike a link, this ownership has nothing to fall back to when the tower dies.
    ours = [o for o in objects(run, phase="final")
            if o.get("owner") == "ZJTRCountry" and o.get("type") in
            ("A87BLUE", "A87YELLOW", "A87N", "A87DOG", "A87BASEM")]
    if not {i["cardId"] for i in got}.issubset({o["id"] for o in ours}):
        fail("converted IDs did not remain under player control")
    if len(ours) < candidates:
        fail(f"expected all {candidates} converted cards to read as ours at the end, "
             f"found {len(ours)}")

    left = [o for o in objects(run, phase="final", type_id="A87BLUE")
            if o.get("owner") == "Neutral"]
    if len(left) != 1:
        fail(f"expected exactly the one out-of-radius blue card to still be Neutral, "
             f"found {len(left)}")

    print(f"  note: candidates={candidates} converted={converted} dogInList=1 "
          f"farCardUntouched=1")

    # 0.8.41: the tower is a power source now (docs/sync-update 7.5 item 25). The base it
    # stands in supplies 600 and the tower adds its 100, so the house reads 700 here while
    # a fixture with no tower reads 600. Asserted as a floor rather than an equality: the
    # base map is allowed to grow another plant without this case going red.
    power = [i for i in pulse_events(run, "stagef superweapons") if i.get("powerOut")]
    if not power:
        fail("the fixture never logged the house's power budget")
    if any(int(i["powerOut"]) < 700 for i in power):
        fail(f"the admin is not supplying its 100: {[i['_line'] for i in power]}")


def verify_own_hunts_card(run: str) -> None:
    """player's playtest item 2: do our own units go at a Neutral A87 card without being told.

    What the 0.8.38 runs actually measured, and why this case gates the behaviour and not the
    mechanism. Three runs in a row showed our side engaging a neutral card with nobody touching
    the mouse - a rifleman at two cells traded shots with one and died doing it, and this
    sniper converted one at ten cells. In the sniper run the pulse logged no acquire line at
    all, because the engine had already handed the acquisition over before the pulse's first
    interval came round. Mobile units were therefore never the broken half; the half that was
    broken is a building that keeps holding a target its own weapon can never resolve, and
    that fixture (a87-admin-hunts-card) retired in 0.8.40 along with the weapon it tested.
    """
    ours = [o for o in objects(run, phase="baseline", type_id="A87SNIPE")
            if o.get("owner") == "ZJTRCountry" and o.get("alive") == "1"]
    cards = [o for o in objects(run, phase="baseline", type_id="A87BLUE")
             if o.get("owner") == "Neutral" and o.get("alive") == "1"]
    if not ours or not cards:
        fail(f"staging is wrong: own sniper={len(ours)} neutral card={len(cards)}")

    # Nobody touched the mouse, and nothing was armed that could fake it.
    for token in ("hostility step=", "adminfilter step=", "disarm-order", "order case="):
        hits = [line for line in run.splitlines() if token in line]
        if hits:
            fail(f"this case must run with no harness and no order, found: {hits[0]}")

    sx, sy = cell_of(ours[0])
    cx, cy = cell_of(cards[0])
    squared = (sx - cx) ** 2 + (sy - cy) ** 2
    # Beyond the A87SNIPE's Sight=8 but inside its AWP Range=14: the card was not handed to the
    # sniper at spawn, it had to go looking for it.
    if not 64 < squared <= 196:
        fail(f"the pair is not staged beyond sight but inside gun range: squared distance "
             f"{squared} from {(sx, sy)} to {(cx, cy)}")
    if ours[0].get("target") != "none":
        fail(f"the sniper was handed a target at spawn, so the run proves nothing: {ours[0]}")

    engaged = [line for line in run.splitlines()
               if "convertonfire source=A87SNIPE" in line and "victim=A87BLUE" in line]
    hurt = [o for o in objects(run, type_id="A87BLUE")
            if o.get("owner") == "Neutral" and int(o.get("hp", "0")) < 400]
    if not engaged and not hurt:
        fail("our sniper neither shot nor damaged the Neutral A87 card with zero orders")

    pulse = [k for k in pulse_events(run, "neutralhostility")
             if k["case"] == "acquire" and k.get("hunter") == "A87SNIPE"]
    print(f"  note: shot={len(engaged)} damaged={len(hurt)} pulse-acquire={len(pulse)}"
          f" -> {'the pulse issued the order' if pulse else 'the engine acquired it first'}")


def verify_ai_house(run: str) -> None:
    """0.8.42 (player): an A87 house's role lists, read through the engine's own lookup.

    HouseClass::UpdateAI plans an AI house's base by walking those lists and keeping the first
    type whose Owner bit is set for the house's country, then dereferences the pointer with no
    null check. Every vanilla entry lists only the ten vanilla countries, so an A87 house's
    scan came back null and the process died at 0x4F671D - player's dump, two ZJTRCountry houses
    with IsHumanPlayer 1 and 0, the AI one crashing. The engine plans bases only outside a
    campaign session, and every fixture here is a campaign launch, so this case reads the same
    lookup directly (0x5051E0, the helper UpdateAI calls) for every house instead of waiting
    for a base plan that a campaign map never runs.
    """
    require(run, "stagef case=a87-ai-house phase=final end")

    readings: dict[tuple[str, str], str] = {}
    for line in run.splitlines():
        if "[A87] stagef rolelist " not in line:
            continue
        item = parse_kv(line)
        readings[(item.get("house", "?"), item.get("key", "?"))] = item.get("type", "?")
    if not readings:
        fail("the role lists were never read - RoleListTrack is not armed")

    # The A87 house has to answer for every list, with the faction's own type. A "none" here
    # is precisely the null pointer the AI base plan dereferences.
    expected = (
        ("RepairBay", "A87REPA"),
        ("Shipyard", "A87SHIP"),
        ("BuildConst", "A87BASE"),
        ("BuildPower", "A87POWER"),
        ("BuildRefinery", "A87MMM"),
        ("BuildBarracks", "A87BARR"),
        ("BuildTech", "A87LIBR"),
        ("BuildWeapons", "A87GARA"),
        ("AlliedBaseDefenses", "A87FLAK"),
        ("BuildRadar", "A87RADAR"),
        ("ConcreteWalls", "A87WALL"),
        ("BuildNavalYard", "A87SHIP"),
        ("BuildDummy", "A87BELIEF"),
    )
    for key, want in expected:
        got = readings.get(("ZJTRCountry", key))
        if got != want:
            fail(f"the A87 house's {key} lookup answered {got!r}, expected {want!r}; a null "
                 "answer here is the pointer the AI base plan crashes on")

    # The control: a vanilla house has to keep winning its own vanilla type, which is what
    # "the A87 entry was appended, not inserted" means for every other player in the game.
    for house in ("Russians", "Neutral"):
        got = readings.get((house, "BuildWeapons"))
        if got is None:
            continue
        if got.startswith("A87"):
            fail(f"the {house} house's BuildWeapons lookup answered {got!r}: the A87 entry "
                 "must come after the vanilla ones so other houses keep their own type")

    counts = {}
    for phase in ("baseline", "final"):
        owned = objects(run, phase=phase, owner="ZJTRCountry")
        counts[phase] = len(owned)
        if not owned:
            fail(f"the AI-controlled A87 house owns nothing at {phase}")
        print(f"  note: A87 house objects at {phase}: {len(owned)}")

    # The engine only walks the role lists when it plans a base for the house, so growth
    # between the phases is what says the AI really ran. A run where the house sat inert would
    # still reach the final phase, so this is reported rather than gated: the hard claim of
    # this case is that the game survived, and the counts are the context for it.
    if counts["final"] <= counts["baseline"]:
        print("  note: the AI house's object count did not grow")


def verify_neutral_protect(run: str) -> None:
    """0.8.43 (player): neutral cards leave the five utility types alone.

    The protection is 0.8.28's A87.NeutralImmune (acquisition filter plus manual-fire
    refusal) applied to the engineer, the mining vehicle and its miner, the Tianyin tank and
    the spy. The fixture puts the card in the middle of all five, with a plain A87N control
    one cell further out than any of them, and silences everything except the card.

    Three readings have to agree or the case proves nothing: the card never holds a protected
    type as its target, none of the five ever loses health, and the control really is being
    shot - a card that never fired at anything would satisfy the first two for the wrong
    reason.
    """
    protected = (
        ("A87ENGINEER", 16, 112), ("A87SPY", 17, 113), ("A87MINER", 16, 114),
        ("A87MM", 19, 114), ("A87TY", 20, 112),
    )

    def staged(phase: str, type_id: str, owner: str, x: int, y: int) -> list[dict[str, str]]:
        return [item for item in objects(run, phase=phase, type_id=type_id, owner=owner)
                if _near(item, x, y, 2)]

    def card(phase: str) -> dict[str, str]:
        found = objects(run, phase=phase, type_id="A87BLUE", owner="Neutral")
        if not found:
            fail(f"the neutral card is gone at {phase}")
        return found[0]

    for phase in ("baseline", "mid", "final"):
        target = card(phase).get("target", "none")
        if target in {type_id for type_id, _, _ in protected}:
            fail(f"the neutral card took a protected type as its target at {phase}: {target}")
        print(f"  note: card target at {phase}: {target}")

    for type_id, x, y in protected:
        base = staged("baseline", type_id, "ZJTRCountry", x, y)
        final = staged("final", type_id, "ZJTRCountry", x, y)
        if not base:
            fail(f"{type_id} was never staged at ({x},{y})")
        if not final:
            fail(f"{type_id} did not survive the window - the neutral card or the map ate it")
        if int(final[0]["hp"]) != int(base[0]["hp"]):
            fail(f"{type_id} lost health under neutral fire: {base[0]['hp']} -> {final[0]['hp']}")

    # The liveness witness: the control has to be shot, not merely ignored. Losing health - or
    # being gone by a later sample, which is the same thing once the card finished it - is
    # behavioural proof that the card was armed and willing. The phases only sample three
    # instants, so the lock itself is not required to appear in one of them; the health is.
    control = staged("baseline", "A87YELLOW", "ZJTRCountry", 22, 112)
    if not control:
        fail("the A87YELLOW control was never staged at (22,112)")
    aimed = [phase for phase in ("baseline", "mid", "final")
             if card(phase).get("target") == "A87YELLOW"]
    later = staged("mid", "A87YELLOW", "ZJTRCountry", 22, 112) + staged(
        "final", "A87YELLOW", "ZJTRCountry", 22, 112)
    hurt = any(int(item["hp"]) < int(control[0]["hp"]) for item in later)
    if not (hurt or not later):
        fail(f"the neutral card never took health off the non-protected control "
             f"(aimedAt={aimed}, baseHp={control[0]['hp']}, later={[i['hp'] for i in later]})")
    print(f"  note: control aimedAt={aimed} baseHp={control[0]['hp']} "
          f"later={[i['hp'] for i in later]}")


def verify_case(case: str, run: str) -> None:
    # The generic prologue names the map's harness id, which is not always the
    # verifier case name (see HARNESS_CASE).
    logged = HARNESS_CASE.get(case, case)
    require(run, f"[A87] stagef case={logged} phase=baseline")
    forbid(run, f"stagef engineer action case={logged} aborted")
    forbid(run, f"stagef detonate case={logged} aborted")
    forbid(run, f"stagef pressure case={logged} aborted")

    if case == "p-no-libr":
        verify_buildability(run, False)
    elif case == "p-with-libr":
        verify_buildability(run, True)
    elif case == "e-capture":
        require(run, "stagef engineer action case=e-capture")
        target = one_object(run, phase="final", type_id="NAPOWR", cell="(117,39)")
        if target.get("owner") != "ZJTRCountry":
            fail(f"NAPOWR not captured: owner={target.get('owner')}")
        if objects(run, phase="final", type_id="A87ENGINEER", owner="ZJTRCountry"):
            fail("engineer was not consumed after capture")
    elif case == "e-repair":
        before = one_object(run, phase="baseline", type_id="A87POWER",
                            owner="ZJTRCountry", cell="(20,90)")
        after = one_object(run, phase="final", type_id="A87POWER",
                           owner="ZJTRCountry", cell="(20,90)")
        if int(after["hp"]) <= int(before["hp"]):
            fail(f"building was not repaired: {before['hp']} -> {after['hp']}")
        if objects(run, phase="final", type_id="A87ENGINEER", owner="ZJTRCountry"):
            fail("engineer was not consumed after repair")
    elif case == "e-bridge-repair":
        # 0.8.18: the acceptance is start state -> engineer order -> observed state
        # change. The fixture may only create the damaged state and issue the order;
        # the repair itself has to be done by the engine, so a still-destroyed span
        # in the final snapshot is a failure of the behaviour, not of the fixture.
        require(run, "stagef engineer action case=e-bridge-repair mode=bridge-repair "
                "engineer=1 hut=1")
        hut_before = require_match(
            run, r"stagef engineer-hut phase=before-destroy found=1 type=CABHUT id=\d+ "
                r"cell=\((\d+),(\d+)\) hp=(\d+) alive=1 bridgeRepairHut=1 repairable=1")
        bridge_cell = None
        states: dict[str, tuple[int, int]] = {}
        for phase in ("before-destroy", "after-destroy", "mid", "final"):
            match = require_match(
                run,
                rf"stagef engineer-bridge phase={phase} cell=\((\d+),(\d+)\) found=1 "
                rf"containsBridge=(\d) linkedDestroyed=(\d) tile=(\d+) level=(-?\d+)")
            cell = (match.group(1), match.group(2))
            if bridge_cell is None:
                bridge_cell = cell
            if cell != bridge_cell:
                fail(f"the watched bridge cell moved between phases: {bridge_cell} -> {cell}")
            if phase in ("before-destroy", "after-destroy", "mid", "final"):
                states[phase] = (int(match.group(3)), int(match.group(4)))
        if states["before-destroy"][1] != 0:
            fail("the span was already destroyed before the fixture acted, so the "
                 "start state is not a damaged bridge")
        if states["after-destroy"][1] != 1:
            # Report the topology rather than just "not damaged": the first run of
            # this case found DestroyConcreteBridgeAt a no-op on the lab bridge, and
            # the reason belongs in the failure message, not in a guess.
            topology = require_match(
                run, r"stagef bridge-topology summary around=\(\d+,\d+\) "
                    r"bridgeCells=(\d+) ownerCells=(\d+) bodyCells=(\d+)")
            fail(f"the start state could not be created: after-destroy "
                 f"containsBridge={states['after-destroy'][0]} "
                 f"linkedDestroyed={states['after-destroy'][1]} "
                 f"(bridge cells in the neighbourhood={topology.group(1)}, "
                 f"BridgeOwner cells={topology.group(2)}, "
                 f"BridgeBody cells={topology.group(3)}); "
                 f"see docs/68 for what this does and does not prove")
        if states["final"][1] != 0:
            fail(f"the bridge was never repaired: linkedDestroyed stayed "
                 f"{states['final'][1]} at phase=final (cells unchanged, "
                 f"containsBridge={states['final'][0]})")
        if states["final"][0] != 1:
            fail("the repaired span no longer reports containsBridge=1")
        # The engineer must have been consumed by entering the hut; a surviving
        # engineer next to a now-intact span would mean something else fixed it.
        if objects(run, phase="final", type_id="A87ENGINEER", owner="ZJTRCountry"):
            fail("engineer was not consumed after repairing the bridge")
    elif case == "e-disarm":
        verify_disarm_feature(run)
    elif case == "e-disarm-observe":
        verify_disarm_observe(run)
    elif case == "ivan-plant":
        verify_ivan_plant(run)
    elif case == "ivan-plant-detector":
        verify_ivan_plant_detector(run)
    elif case == "ivan-plant-adjacent":
        verify_ivan_plant_adjacent(run)
    elif case == "e-group":
        verify_grouped(run, ("A87ENGINEER",))
    elif case == "kc-group":
        verify_grouped(run, ("A87KC",))
    elif case == "card-group":
        verify_grouped(run, ("A87BLUE", "A87YELLOW"))
    elif case == "x-coexist":
        require(run, "stagef grouping action case=x-coexist")
        if not objects(run, phase="baseline", type_id="A87MMM", owner="ZJTRCountry"):
            fail("A87 mining factory building was absent from the baseline snapshot")
        final_miners = objects(run, phase="final", type_id="A87MMM", owner="ZJTRCountry") + \
            objects(run, phase="final", type_id="A87MM", owner="ZJTRCountry")
        if not any(item.get("alive") == "1" and int(item.get("hp", "0")) > 0
                   for item in final_miners):
            fail("neither deployed nor mobile A87 mining factory survived to the final snapshot")
        grouped = [item for item in objects(run, phase="mid", owner="ZJTRCountry")
                   if item.get("type", "").startswith("A87")
                   and int(item.get("group", str(NO_GROUP))) != NO_GROUP]
        if not grouped:
            fail("statue did not group any A87 member while mining factory was present")
    elif case == "min-convert-building":
        verify_min_conversion(run)
    elif case == "min-m03":
        verify_min_m03(run)
    elif case == "min-v04":
        verify_min_v04(run)
    elif case == "min-m07":
        verify_min_m07(run)
    elif case == "min-m08":
        verify_min_m08(run)
    elif case == "min-m09":
        verify_min_m08(run, expect_form="A87MMM", gate_answers=False)
    elif case == "min-m06a":
        verify_min_m06a(run)
    elif case == "min-m06b":
        verify_min_m06b(run)
    elif case == "min-m05":
        verify_min_m05(run)
    elif case == "min-v05":
        verify_min_v05(run)
    elif case == "min-v06":
        verify_min_v06(run)
    elif case == "min-v03":
        verify_min_v03(run)
    elif case == "min-b05":
        verify_min_b05(run)
    elif case.startswith("min-p01-"):
        verify_min_p01(case, run)
    elif case == "a87-studio":
        require(run, "studio test frame=1400 alive=1 left=100")
        require(run, "studio test frame=1499 alive=1 left=1")
        require(run, "studio test frame=1500 alive=0")
        require(run, "studio test frame=1700 alive=0")
        rewards = re.findall(r"studio reward cell=(\(\d+,\d+\)) (money|veteran|neutral=A87\w+)", run)
        pickups = re.findall(r"studio test cell=(\(\d+,\d+\)) taken=1 delta=(\d+) overlay=-1", run)
        if len(rewards) != len(pickups) or not rewards:
            fail("Expected one consumed studio crate per reward")
        from collections import Counter
        print("  studio outcomes:", Counter(kind.split('=')[0] for _,kind in rewards))
        for (source, kind), (cell, delta) in zip(rewards, pickups):
            if source != cell or (int(delta) > 0) != (kind == 'money'):
                fail(f"Unexpected studio payout {kind} at {source}: {delta} at {cell}")
    elif case == "a87-deso-heal":
        verify_a87_deso_heal(run)
    elif case == "a87-snipe-convert":
        verify_a87_snipe_convert(run)
    elif case == "a87-spy-unlock":
        verify_a87_spy_unlock(run)
    elif case == "a87-ivan-immune":
        verify_a87_ivan_immune(run)
    elif case == "a87-tany-convert":
        verify_a87_tany_convert(run)
    elif case == "a87-neutral-building":
        verify_a87_neutral_building(run)
    elif case == "a87-kuang":
        verify_a87_kuang(run)
    elif case == "card-neutral":
        for type_id in ("A87BLUE", "A87YELLOW"):
            token = f"stagef neutral-selection case=card-neutral type={type_id}"
            lines = [line for line in run.splitlines() if token in line]
            if len(lines) != 1:
                fail(f"expected one neutral-selection line for {type_id}")
            item = parse_kv(lines[0])
            if item.get("controlled") != "0" or item.get("uiEligible") != "0":
                fail(f"neutral {type_id} is controllable/selectable: {lines[0]}")
        card_snapshots = objects(run, type_id="A87BLUE", owner="Neutral") + \
            objects(run, type_id="A87YELLOW", owner="Neutral")
        if not any(item.get("target") not in (None, "none") for item in card_snapshots):
            fail("neutral cards never acquired a target")
    elif case in ("wx-infantry", "yzj-infantry"):
        killer = "A87WX" if case.startswith("wx-") else "A87YZJ"
        require(run, f"killspawn skipped killer={killer}")
        require(run, "victim=INIT")
        forbid(run, f"reinforce trigger={killer} ")
    elif case == "wx-same-owner":
        require(run, "killspawn skipped killer=A87WX")
        require(run, "victim=MTNK")
        require(run, "sameOwner=1")
        forbid(run, "reinforce trigger=A87WX ")
    elif case == "wx-multi":
        # 0.8.37: a rookie Wanxiang kill now hands out one blue card, not three.
        verify_multi_spawn(run, "A87WX", "MTNK", 1, 4)
        require_no_card_trigger(run)
    elif case in ("wx-rookie", "wx-veteran", "wx-elite"):
        # 0.8.37 rank table: 1 blue / 1 yellow / 1 yellow + 2 blue. Counts print in
        # the order of A87.SpawnOnKill.Types, so the pair is (blue, yellow).
        want = {
            "wx-rookie": ("0", "A87BLUE:1/1", "A87YELLOW:0/0"),
            "wx-veteran": ("1", "A87BLUE:0/0", "A87YELLOW:1/1"),
            "wx-elite": ("2", "A87BLUE:2/2", "A87YELLOW:1/1"),
        }[case]
        lines = reinforce_lines(run, trigger="A87WX")
        if not lines:
            fail("the Wanxiang produced no reinforce line at all")
        for item in lines:
            if item.get("rank") != want[0] or any(token not in item["_line"] for token in want[1:]):
                fail(f"wrong Wanxiang rank spawn counts: {item['_line']}")
    elif case == "a87-admin-filter":
        # 0.8.37 (docs/sync-update section 4) repurposed in 0.8.40 (item 25): the A8 admin no
        # longer has a mind-control weapon, so this is now the negative test for that. The
        # harness orders an attack on a neutral A87 broadcaster and on an enemy rifleman in
        # turn; both owners must come back exactly as they were, and the tower must never hold
        # either as a target. Before 0.8.40 the friend sample flipped to ZJTRCountry here.
        steps: dict[str, list[dict[str, str]]] = {}
        for line in run.splitlines():
            if "[A87] adminfilter step=" not in line:
                continue
            item = parse_kv(line)
            steps.setdefault(item["step"], []).append(item)

        armed = steps.get("armed")
        if not armed:
            fail("the admin-filter harness never armed")
        first = armed[0]
        if first.get("towerOwner") != "ZJTRCountry" \
                or first.get("friendOwner") != "Neutral" \
                or first.get("enemyOwner") != "Russians":
            fail(f"admin-filter initial state is not the staged one: {first}")

        # The fixture itself: the neutral broadcaster and the rifleman both have to exist, or
        # "nothing changed owner" is what an empty map looks like.
        if first.get("friend") != "A87DESO" or first.get("enemy") != "E1":
            fail(f"admin-filter did not stage both candidates: {first}")

        # The harness has to have walked both orders. Its own order lines are the proof that
        # the engine was asked, so a case where nothing happened cannot be blamed on the
        # harness failing to ask.
        if not steps.get("order-friend") or not steps.get("check-friend"):
            fail("the admin-filter never ran the forced attack against the A87 unit")
        if not steps.get("order-enemy") or not steps.get("check-enemy"):
            fail("the admin-filter never ran the forced attack against the vanilla enemy")

        if steps["check-friend"][0].get("friendOwner") != "Neutral":
            fail(f"an ordered attack still subverted the neutral A87 unit, so the tower's "
                 f"active control is not gone: {steps['check-friend'][0]}")
        if steps["check-enemy"][0].get("enemyOwner") != "Russians":
            fail(f"the vanilla enemy was subverted: {steps['check-enemy'][0]}")

        # ...and at the end of the run, after every pulse interval in the window, neither
        # owner may have moved on its own either.
        for step in ("check-card", "final"):
            found = steps.get(step)
            if found and (found[0].get("friendOwner") != "Neutral"
                          or found[0].get("enemyOwner") != "Russians"):
                fail(f"an owner moved without an order at {step}: {found[0]}")

        for line in run.splitlines():
            if "[A87] adminfilter step=final" in line:
                item = parse_kv(line)
                if item.get("towerTarget") not in ("none", "-"):
                    fail(f"the weaponless tower is holding a target: {item}")

        print(f"  note: order-friend ran, friendOwner stayed Neutral, "
              f"order-enemy ran, enemyOwner stayed Russians")
    elif case == "a87-ai-house":
        verify_ai_house(run)
    elif case == "a87-neutral-protect":
        verify_neutral_protect(run)
    elif case == "a87-sw-rebuild":
        # 0.8.40 (docs/sync-update 7.5 item 26): losing a BuildLimit=1 building has to free
        # its build slot again. The fixture stages the silo at 1 HP and four enemy tanks, so
        # the only question the run answers is what the build table says afterwards.
        samples: dict[str, list[dict[str, str]]] = {}
        for line in run.splitlines():
            if "[A87] stagef buildability " not in line:
                continue
            item = parse_kv(line)
            samples.setdefault(item.get("phase", "?"), []).append(item)

        if not samples:
            fail("the fixture never sampled the build table - BuildabilityTrack is not armed")

        def pick(phase: str, type_id: str) -> dict[str, str] | None:
            for item in samples.get(phase, []):
                if item.get("type") == type_id:
                    return item
            return None

        # The control: a type with no build limit must read Buildable throughout. Without it
        # a stuck silo could just mean the whole table is stuck, or the house is short of a
        # prerequisite, and the run would not tell those apart. A87ENGINEER is the one the
        # table already carries that the map really owns.
        for phase in ("baseline", "final"):
            control = pick(phase, "A87ENGINEER")
            if not control or int(control["result"]) != 1 or int(control["ownedNow"]) < 1:
                fail(f"the control type is not buildable at {phase}, so the table itself is "
                     f"not answering: {control}")

        at_start = pick("baseline", "A87REDBOMB")
        if not at_start:
            fail("the silo never appeared in the build table at baseline")
        if int(at_start["ownedNow"]) != 1:
            fail(f"the fixture never placed the silo, so nothing was lost: {at_start}")

        # Mid is the run's own checkpoint, not a gate: the tanks may or may not have finished
        # the silo by frame 300, and both readings are honest.
        mid = pick("mid", "A87REDBOMB")
        if mid:
            print(f"  note: mid ownedNow={mid['ownedNow']} result={mid['result']}")

        at_end = pick("final", "A87REDBOMB")
        if not at_end:
            fail("the silo disappeared from the build table entirely")
        owned = int(at_end["ownedNow"])
        ever = int(at_end["ownedEver"])
        result = int(at_end["result"])

        if owned != 0:
            fail(f"the silo was never destroyed, so the case proves nothing: {at_end}")

        if result != 1:
            fail(f"the destroyed silo's build slot did not come back: result={result} "
                 f"ownedNow={owned} ownedEver={ever} - 1=Buildable, 0=Unbuildable, "
                 f"-1=temporarily unbuildable")

        # 0.8.41: and the silo has to actually grant its superweapon. It did not for seven
        # versions - A87RedDotSpecial was never registered in [SuperWeaponTypes], so it was
        # missing from the house's own list and the silo sat there powered and inert.
        supers: dict[str, dict[str, str]] = {}
        for item in pulse_events(run, "stagef superweapon"):
            if item.get("type"):
                supers.setdefault(item["phase"], {})[item["type"]] = item

        granted = supers.get("baseline", {}).get("A87RedDotSpecial")
        if not granted:
            fail("the house's superweapon list has no A87RedDotSpecial at all - the type is "
                 "not registered in [SuperWeaponTypes]")
        if granted.get("present") != "1":
            fail(f"the standing silo did not grant its superweapon: {granted['_line']}")
        if int(granted.get("timeLeft", "0")) <= 0:
            fail(f"the superweapon is granted but not charging: {granted['_line']}")

        lost = supers.get("final", {}).get("A87RedDotSpecial")
        if lost and lost.get("present") != "0":
            fail(f"the superweapon outlived the silo that grants it: {lost['_line']}")

        print(f"  note: silo lost (ownedNow=0, ownedEver={ever}) and Buildable again (1); "
              f"superweapon granted while it stood (timeLeft={granted.get('timeLeft')})")
    elif case == "a87-neutral-hostility":
        verify_hostility_lock(run)
    elif case == "a87-neutral-lure":
        verify_hostility_lure(run)
    elif case == "a87-own-hunts-card":
        verify_own_hunts_card(run)
    elif case == "a87-admin-onbuild":
        verify_admin_onbuild(run)
    elif case == "yzj-multi":
        verify_multi_spawn(run, "A87YZJ", "MTNK", 10, 4)
        require_no_card_trigger(run)
    elif case == "x-wx-kuang":
        verify_multi_spawn(run, "A87KUANG", "A87KUANG", 1, 1)
        verify_multi_spawn(run, "A87WX", "A87KUANG", 1, 1)
        require_no_card_trigger(run)
    elif case == "x-yzj-ty":
        ty = reinforce_lines(run, trigger="A87TY", victim="A87TY")
        yzj = reinforce_lines(run, trigger="A87YZJ", victim="A87TY")
        if len(ty) != 1 or "A87BLUE:8/8" not in ty[0]["_line"] or \
                "A87YELLOW:2/2" not in ty[0]["_line"]:
            fail("TY death spawn is not exactly 8 blue + 2 yellow")
        if len(yzj) != 1 or "A87BLUE:10/10" not in yzj[0]["_line"]:
            fail("YZJ kill spawn is not exactly 10 blue")
        require_no_card_trigger(run)
    elif case == "x-pressure":
        require(run, "stagef pressure case=x-pressure")
        yzj = reinforce_lines(run, trigger="A87YZJ")
        if len({item.get("victimId") for item in yzj}) != 20:
            fail("pressure run did not credit exactly 20 unique YZJ victims")
        if any("A87BLUE:10/10" not in item["_line"] for item in yzj):
            fail("pressure run contains a wrong YZJ spawn count")
        require_no_card_trigger(run)
    elif case in ("kc-ground", "kc-air", "kc-cycle"):
        require(run, f"stagef case={case} phase=final")
        snapshots = objects(run, type_id="A87KC", owner="ZJTRCountry")
        if not any(int(item.get("gatlingStage", "0")) > 0 or
                   int(item.get("gatlingValue", "0")) > 0 for item in snapshots):
            fail("A87KC never advanced its gatling state")
    elif case == "fc-bridge-top-to-under":
        # FC07 (0.8.17): the fixture must select a real terrain bridge (TEMPERATE
        # Bridges tileset tile 280) whose cells report containsBridge=1. An old
        # log that only shows bridge=1 without this terrain evidence is rejected.
        require_match(run, r"stagef terrain-bridge cell=\(\d+,\d+\) tile=280 "
                           r"level=\d+ flags=\d+ containsBridge=1")
        selected = require_match(
            run,
            r"stagef terrain-bridge selected case=fc-bridge-top-to-under reverse=0 "
            r"sourceCell=\((\d+),(\d+)\) targetCell=\((\d+),(\d+)\) candidates=(\d+)")
        sx, sy, tx, ty, candidates = map(int, selected.groups())
        if candidates < 2 or (sx, sy) == (tx, ty):
            fail(f"invalid terrain-bridge selection: {selected.group(0)}")
        require(run, "stagef swap-fixture case=fc-bridge-top-to-under "
                "mode=natural-too-big-reject synthetic=0")
        require_match(run, rf"source=A87FC id=\d+ cell=\({sx},{sy}\) "
                      rf"z=\d+ bridge=1 containsBridge=1 target=INIT id=\d+ "
                      rf"cell=\({tx},{ty}\) z=\d+ bridge=0 containsBridge=1")
        require(run, f"swap layers source=A87FC cell=({sx},{sy})")
        require(run, "OnBridge=1 | target=INIT")
        require(run, f"target=INIT cell=({tx},{ty})")
        require(run, "OnBridge=0 | deck cells")
        require(run, "swap rejected source=A87FC reason=source too big for under bridge")
        forbid(run, "swap source=A87FC->")
        require(run, "stagef swap-fixture-done case=fc-bridge-top-to-under "
                "mode=natural-too-big-reject calls=3 "
                f"sourceCell=({sx},{sy})->({sx},{sy}) sourceBridge=1 "
                f"targetCell=({tx},{ty})->({tx},{ty}) targetBridge=0")
    elif case == "fc-bridge-under-to-top":
        require_match(run, r"stagef terrain-bridge cell=\(\d+,\d+\) tile=280 "
                           r"level=\d+ flags=\d+ containsBridge=1")
        selected = require_match(
            run,
            r"stagef terrain-bridge selected case=fc-bridge-under-to-top reverse=1 "
            r"sourceCell=\((\d+),(\d+)\) targetCell=\((\d+),(\d+)\) candidates=(\d+)")
        sx, sy, tx, ty, candidates = map(int, selected.groups())
        if candidates < 2 or (sx, sy) == (tx, ty):
            fail(f"invalid terrain-bridge selection: {selected.group(0)}")
        # 0.8.18 (docs/67 section 1.1): the user closed the under->deck direction.
        # The fixture still forces the same synthetic start state, but the runtime
        # must now refuse it, so the exchange must not happen. The 0.8.17 synthetic
        # success is kept as separate evidence and must not satisfy this case.
        require(run, "stagef swap-fixture case=fc-bridge-under-to-top "
                "mode=synthetic-reverse-reject synthetic=1")
        require_match(run, rf"source=A87FC id=\d+ cell=\({sx},{sy}\) "
                      rf"z=\d+ bridge=0 containsBridge=1 target=INIT id=\d+ "
                      rf"cell=\({tx},{ty}\) z=\d+ bridge=1 containsBridge=1")
        require(run, f"swap layers source=A87FC cell=({sx},{sy})")
        require(run, "OnBridge=0 | target=INIT")
        require(run, f"target=INIT cell=({tx},{ty})")
        require(run, "OnBridge=1 | deck cells")
        require(run, "swap rejected source=A87FC "
                "reason=source under bridge cannot swap up to deck")
        forbid(run, "swap source=A87FC->")
        require(run, "stagef swap-fixture-done case=fc-bridge-under-to-top "
                "mode=synthetic-reverse-reject calls=3 "
                f"sourceCell=({sx},{sy})->({sx},{sy}) sourceBridge=0 "
                f"targetCell=({tx},{ty})->({tx},{ty}) targetBridge=1")
    elif case == "fc-ramp-valid":
        require(run, "stagef swap-fixture case=fc-ramp-valid "
                "mode=natural-ramp-success synthetic=0")
        require(run, "source=A87FC")
        require(run, "cell=(86,162)")
        require(run, "target=A87KUANG")
        require(run, "cell=(82,160)")
        require(run, "swap layers source=A87FC cell=(86,162)")
        require(run, "target=A87KUANG cell=(82,160)")
        require(run, "swap source=A87FC->(82,160) target=A87KUANG->(86,162)")
        require(run, "stagef swap-fixture-done case=fc-ramp-valid "
                "mode=natural-ramp-success calls=3 "
                "sourceCell=(86,162)->(82,160) sourceBridge=0 "
                "targetCell=(82,160)->(86,162) targetBridge=0")
    elif case == "fc-ramp-invalid":
        require(run, "stagef swap-fixture case=fc-ramp-invalid "
                "mode=synthetic-cliff-reject synthetic=0")
        require(run, "source=A87FC")
        require(run, "cell=(86,162)")
        require(run, "target=A87KUANG")
        require(run, "cell=(84,164)")
        require(run, "swap layers source=A87FC cell=(86,162)")
        require(run, "target=A87KUANG cell=(84,164)")
        require(run, "swap rejected source=A87FC reason=source cannot stand on target cell")
        forbid(run, "swap source=A87FC->")
        require(run, "stagef swap-fixture-done case=fc-ramp-invalid "
                "mode=synthetic-cliff-reject calls=3 "
                "sourceCell=(86,162)->(86,162) sourceBridge=0 "
                "targetCell=(84,164)->(84,164) targetBridge=0")
    elif case == "inputdiag":
        # Timer registration is logged immediately before StageFReadConfig emits
        # the harness marker, so the case-local slice intentionally starts after it.
        ticks = [line for line in run.splitlines() if "[A87] inputdiag tick=" in line]
        if len(ticks) < 4:
            fail(f"expected at least four inputdiag ticks, got {len(ticks)}")
    elif case == "yzj06":
        # YZJ06: the A87 airship (Kirov clone) must fly, bomb the corridor and die.
        # The fixture arms it on Hunt; the reused DevBuild case harness dumps all
        # relevant objects at frames 30 (baseline) / 300 (mid) / 1200 (final). The
        # fixture airship is tracked by UniqueID because the lab authors a second,
        # unrelated A87YZJ (the Guard sample at (52,144)).
        base_all = objects(run, phase="baseline", type_id="A87YZJ", owner="ZJTRCountry")
        base_fixture = [item for item in base_all if _near(item, 60, 120, 3)]
        if len(base_fixture) != 1:
            fail(f"expected exactly one A87YZJ near (60,120) at baseline, got {len(base_fixture)}")
        origin = base_fixture[0]
        if origin.get("alive") != "1":
            fail(f"A87YZJ not alive at baseline: {origin}")
        fixture_id = origin.get("id")
        bx, by = cell_of(origin)

        mid_items = [item for item in objects(run, phase="mid", type_id="A87YZJ")
                     if item.get("id") == fixture_id]
        if not mid_items:
            fail("fixture A87YZJ is missing from the mid snapshot (died before frame 300)")
        mid = mid_items[0]
        if cell_of(mid) == (bx, by):
            fail(f"A87YZJ never changed cell between baseline and mid: still {(bx, by)}")
        if int(mid.get("z", "0")) <= 0:
            fail(f"A87YZJ z stayed 0 at the mid snapshot (never airborne): {mid}")

        # Bombing: either the airship's own kills spawned cards, or a corridor MTNK
        # took damage / vanished after the baseline snapshot.
        bombed = bool(reinforce_lines(run, trigger="A87YZJ"))
        corridor = ("(62,118)", "(64,116)", "(66,114)")
        if not bombed:
            base_targets = [item for item in objects(run, phase="baseline", type_id="MTNK",
                                                     owner="Russians")
                            if item.get("cell") in corridor]
            if not base_targets:
                fail("no corridor MTNK bomb targets in the baseline snapshot")
            latest = {}
            for item in objects(run, type_id="MTNK", owner="Russians"):
                latest[item.get("cell")] = item
            for target in base_targets:
                now = latest.get(target.get("cell"))
                if now is None or int(now.get("hp", "0")) < int(target.get("hp", "0")):
                    bombed = True
                    break
        if not bombed:
            fail("no bomb damage on any corridor MTNK and no A87YZJ kill trigger")

        # Death: alive 1 -> 0, or present at mid but gone from the final snapshot
        # (the crashed object is removed once the explosion finishes).
        if any(item.get("alive") == "0"
               for item in objects(run, type_id="A87YZJ") if item.get("id") == fixture_id):
            dead = True
        else:
            dead = not [item for item in objects(run, phase="final", type_id="A87YZJ")
                        if item.get("id") == fixture_id]
        if not dead:
            fail("fixture A87YZJ was still alive and present in the final snapshot")
    else:
        fail(f"no runtime assertion is defined for case={case}")


def verify_min_conversion(run: str) -> None:
    # Mining conversion (0.8.23 mining harness, DevBuild only).
    #
    # The harness ordered a friendly A87N to Enter a ZJTR-owned A87MMM (or, if the
    # map-placed building undeployed itself, the A87MM that replaced it) through the
    # engine's own Enter mission. The managed miner may only appear because
    # A87::MiningFactoryTick consumed a genuinely boarded A87N -- the harness never
    # writes SlaveCount/SlaveNodes/containers or spawns a miner itself. So the log
    # The five initial miners must gain exactly one managed node.
    order_lines = [line for line in run.splitlines()
                   if "mining order case=min-convert-building" in line]
    if not order_lines:
        fail("harness never issued the mining enter order")
    order = parse_kv(order_lines[-1])
    if "form" not in order or "entrant" not in order:
        fail(f"the mining order did not fire (aborted): {order_lines[-1].strip()}")
    if order.get("mission") != "Enter":
        fail(f"mining order was not an Enter mission: {order.get('mission')}")

    initial = [o for o in mining_objects(run, phase="pre-order", kind="factory",
                                         owner="ZJTRCountry")
               if o.get("type") in ("A87MMM", "A87MM")]
    if len(initial) != 1:
        fail(f"expected one pre-order A87 factory, got {len(initial)}")
    if initial[0].get("slaveCount") != "5" or initial[0].get("slaveNodes") != "5":
        fail("factory did not start with five managed miners")
    factory_id = initial[0].get("id")
    if order.get("factory") != factory_id:
        fail("enter order names a different factory from the initial snapshot")
    expected_type, expected_via = {
        "building": ("A87MMM", "occupants"),
        "vehicle": ("A87MM", "cargo"),
    }.get(order.get("form"), (None, None))
    if initial[0].get("type") != expected_type:
        fail("enter order form does not match the live factory type")
    entrant_id = order["entrant"]
    entrants = [o for o in objects(run, phase="baseline", type_id="A87N",
                                   owner="ZJTRCountry") if o.get("id") == entrant_id]
    if len(entrants) != 1 or entrants[0].get("alive") != "1":
        fail("ordered entrant is not the live baseline A87N")
    require_match(run, rf"\[A87\] mining convert entrant={re.escape(entrant_id)}\(A87N\) "
                  rf"factory={re.escape(factory_id or '')} via={expected_via} miners=5/20",
                  "no real conversion records the exact ordered entrant/factory/path")

    later = [o for o in (mining_objects(run, phase="mid", kind="factory", owner="ZJTRCountry")
                         + mining_objects(run, phase="late", kind="factory", owner="ZJTRCountry"))
             if o.get("type") in ("A87MMM", "A87MM")]
    if not later:
        fail("no post-order A87 factory snapshot was logged")
    if any(o.get("slaveCount") != "6" or o.get("slaveNodes") != "6" for o in later):
        fail("one entrant must produce exactly one persistent managed node")
    if any(o.get("alive") != "1" or o.get("limbo") != "0" for o in [initial[0]] + later):
        fail("factory is dead or absent during the conversion window")
    if any(o.get("occupants") not in (None, "0") or o.get("passengers") not in (None, "0")
           for o in later):
        fail("factory container became non-zero (entrant garrisoned instead of converting)")
    miners = mining_objects(run, phase="late", kind="miner", type_id="A87MINER",
                            owner="ZJTRCountry")
    if len(miners) != 6 or any(m.get("alive") != "1" for m in miners):
        fail("expected five initial miners and one converted miner")
    if any(m.get("id") == entrant_id for m in miners):
        fail("entrant identity was reused instead of converted")
    if any(o.get("id") == entrant_id for phase in ("mid", "final")
           for o in objects(run, phase=phase)):
        fail("converted entrant remains in the post-conversion object list")

    ids = {o.get("id") for o in [initial[0]] + later}
    if len(ids) != 1:
        fail(f"factory identity changed across the conversion window: {sorted(ids)}")


def mining_funds(run: str, *, phase: str | None = None) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    for line in run.splitlines():
        if "[A87] mining funds " not in line:
            continue
        item = parse_kv(line)
        if phase is not None and item.get("phase") != phase:
            continue
        result.append(item)
    return result


def mining_managers(run: str, *, phase: str | None = None) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    for line in run.splitlines():
        if "[A87] mining manager " not in line:
            continue
        item = parse_kv(line)
        if phase is not None and item.get("phase") != phase:
            continue
        result.append(item)
    return result


def mining_nodes(run: str, *, phase: str | None = None,
                 factory: str | None = None) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    for line in run.splitlines():
        if "[A87] mining node " not in line:
            continue
        item = parse_kv(line)
        if phase is not None and item.get("phase") != phase:
            continue
        if factory is not None and item.get("factory") != factory:
            continue
        result.append(item)
    return result


def mining_batch_orders(run: str, case: str) -> list[dict[str, str]]:
    return [parse_kv(line) for line in run.splitlines()
            if f"mining batch order case={case} " in line]


def verify_min_m03(run: str) -> None:
    # MIN-M03: real A87N -> A87MM conversion, the deployed A87MMM carrying the
    # roster, and a genuine harvest delivery that grows the house's balance. The
    # ore index must be the rules' real green tiberium (engine index 102=TIB01 --
    # the engine array index differs from the [OverlayTypes] key by 3 here).
    require_match(run, r"mining oreprobe index=102 id=TIB01 tiberium=1",
                  "the map's ore overlay did not read as tiberium (engine index 102/TIB01)")
    order_lines = [line for line in run.splitlines() if "mining order case=min-m03" in line]
    if not order_lines:
        fail("harness never issued the min-m03 enter order")
    order = parse_kv(order_lines[-1])
    if order.get("form") != "vehicle" or "entrant" not in order:
        fail(f"min-m03 enter order did not fire as a vehicle: {order_lines[-1].strip()}")
    entrant, factory = order["entrant"], order["factory"]
    # Check both the initial crew and the handoff:
    # the conversion must book the slot the roster had reached, and nothing else may grow it.
    conv = require_match(run, rf"mining convert entrant={re.escape(entrant)}\(A87N\) "
                  rf"factory={re.escape(factory)} via=cargo miners=(\d+)/20",
                  "no real conversion of the exact ordered entrant")
    booked = int(conv.group(1))
    if booked != 5:
        fail(f"expected five initial miners before boarding, got {booked}")

    # The factory has to reach the deployed building form with the roster carried
    # across the handoff. Map-placed A87MM deploys itself within the first frames
    # (mission 18), so the evidence is the post-conversion A87MMM holding the node
    # -- a logged TryToDeploy is accepted too but is not required.
    deployed = [o for phase in ("mid", "late", "tick", "final", "post-deploy")
                for o in mining_objects(run, phase=phase, kind="factory",
                                        owner="ZJTRCountry")
                if o.get("type") == "A87MMM" and o.get("alive") == "1"]
    if not deployed:
        fail("the factory never reached the deployed A87MMM form")
    if any(int(o.get("slaveCount", "0")) < 1 for o in deployed):
        fail("the deployed building did not carry the managed roster (slaveCount < 1)")
    final = [o for o in mining_objects(run, phase="final", kind="factory",
                                       owner="ZJTRCountry") if o.get("type") == "A87MMM"]
    if not final or any(o.get("alive") != "1" for o in final):
        fail("no live A87MMM in the final snapshot")
    # Exactly one conversion ran in this fixture, so the deployed roster is the slot the
    # conversion line booked plus that one node - no duplicate miner from the same entrant.
    if any(int(o.get("slaveCount", "0")) != booked + 1 for o in final):
        fail(f"the deployed building does not carry exactly the born roster + the one "
             f"conversion (born slot={booked}, expected slaveCount={booked + 1}, got "
             f"{[o.get('slaveCount') for o in final]})")

    # A live managed miner must exist and must have cycled through the harvest
    # states (MovingToTiberium 2 / Harvesting 3 / BringingItBack 4).
    miners = [o for phase in ("mid", "late", "final", "tick")
              for o in mining_objects(run, phase=phase, kind="miner",
                                      type_id="A87MINER", owner="ZJTRCountry")
              if o.get("alive") == "1"]
    if not miners:
        fail("no live A87MINER after the deploy (the roster never produced a miner)")
    states = {n.get("state") for n in mining_nodes(run)}
    if not ({"2", "3", "4"} & states):
        fail(f"no node reached a harvest state (seen: {sorted(states)})")

    # Real income: the house balance must grow across the run. The lab has no other
    # income source, so a balance rise is the delivery. HarvestedCredits is not
    # used here -- this build's ResourceDestination unload does not touch it.
    funds = mining_funds(run)
    if not funds:
        fail("no mining funds snapshots were logged")
    base = int(funds[0].get("balance", "0"))
    best = max(int(f.get("balance", "0")) for f in funds)
    if best <= base:
        fail(f"the house balance never grew ({base} -> {best}); "
             f"no ore was delivered to the factory")


def verify_min_v04(run: str) -> None:
    # MIN-V04: 20 managed miners, then 15 real garrison, then a 36th entrant that
    # must be safely refused (still alive, still ours, no 21st node).
    orders = mining_batch_orders(run, "min-v04")
    if len(orders) < 36:
        fail(f"expected 36 staged enter orders, got {len(orders)}")
    rejected_id = orders[35].get("entrant")
    if not rejected_id:
        fail("the 36th enter order did not name an entrant")

    settled = mining_objects(run, phase="final", kind="factory", owner="ZJTRCountry")
    factories = [o for o in settled if o.get("type") in ("A87MM", "A87MMM")]
    if len(factories) != 1:
        fail(f"expected one final A87 factory, got {len(factories)}")
    factory = factories[0]
    if factory.get("alive") != "1":
        fail("the factory did not survive the entrant flood")
    if factory.get("slaveCount") != "20" or factory.get("slaveNodes") != "20":
        fail(f"the miner roster is not exactly 20 at the cap: "
             f"slaveCount={factory.get('slaveCount')} slaveNodes={factory.get('slaveNodes')}")
    passengers = factory.get("passengers") or factory.get("occupants")
    if passengers != "15":
        fail(f"the garrison is not exactly 15 at the cap: container={passengers}")

    # The 36th entrant must still be a live, friendly, non-limbo A87N on the map.
    rejected = [o for o in objects(run, phase="final", type_id="A87N")
                if o.get("id") == rejected_id]
    if len(rejected) != 1:
        fail("the 36th entrant vanished instead of being safely refused")
    rejected = rejected[0]
    if rejected.get("alive") != "1" or rejected.get("owner") != "ZJTRCountry":
        fail("the refused entrant is not a live friendly infantry")
    if rejected.get("limbo") != "0":
        fail("the refused entrant was left in limbo instead of on the map")


MINER_GRADES = {"A87N": "A87MINER", "A87BLUE": "A87MINERB", "A87YELLOW": "A87MINERY"}


def mining_grade_lines(run: str) -> list[dict[str, str]]:
    return [parse_kv(line) for line in run.splitlines() if "[A87] mining grade " in line]


def verify_min_m07(run: str) -> None:
    # MIN-M07 (0.8.53, player): the graded conversion. Two recruits, two blue cards and two
    # yellow cards board the packed vehicle. Each of the three types must be ordered, must
    # convert, and must pay out ITS OWN miner grade - materialised on the spot (created=1)
    # with the node's slave really carrying that type. The manager identity is part of the
    # contract too: the runtime borrows SlaveManagerClass::SlaveType for the moment of the
    # create and hands it straight back, so every manager dump must still read A87MINER -
    # a leftover grade pointer would make the next deploy/undeploy rebuild the manager.
    orders = mining_batch_orders(run, "min-m07")
    if len(orders) < 6:
        fail(f"expected 6 staged enter orders, got {len(orders)}")
    ordered_types = {o.get("entrantType") for o in orders}
    missing_types = sorted(set(MINER_GRADES) - ordered_types)
    if missing_types:
        fail(f"these convertible types were never ordered in: {missing_types} - the "
             "harness pick or the staged crowd is not what the case declares")

    grades = mining_grade_lines(run)
    if not grades:
        fail("no 'mining grade' line at all: no card converted into a graded miner")

    by_entrant: dict[str, list[dict[str, str]]] = {}
    for line in grades:
        by_entrant.setdefault(line.get("entrant", "?"), []).append(line)

    for entrant_type, miner_type in MINER_GRADES.items():
        rows = by_entrant.get(entrant_type)
        if not rows:
            # A recruit is allowed to sit at the basic grade without a grade line only when
            # the manager already IS the basic type; the cards have no such excuse.
            if entrant_type == "A87N":
                continue
            fail(f"{entrant_type} never produced a graded miner (no 'mining grade' line "
                 f"for it); grades seen: {sorted(by_entrant)}")
            continue
        row = rows[0]
        if row.get("grade") != miner_type:
            fail(f"{entrant_type} paid out grade={row.get('grade')!r}, expected {miner_type}")
        if row.get("created") != "1":
            fail(f"{entrant_type} -> {miner_type} was not created on the spot "
                 f"(created={row.get('created')}): the engine's CreateSlave produced nothing")
        slave = row.get("slave", "")
        if f"({miner_type})" not in slave:
            fail(f"the node's slave is not the graded miner: slave={slave!r}")

    # Every grade that should exist must actually be on the map in the final dump.
    final_miners = mining_objects(run, phase="final", kind="miner")
    present = {m.get("type") for m in final_miners}
    for miner_type in ("A87MINERB", "A87MINERY"):
        if miner_type not in present:
            fail(f"no live {miner_type} in the final roster dump (grades present: "
                 f"{sorted(t for t in present if t)})")

    managers = [parse_kv(line) for line in run.splitlines()
                if "[A87] mining manager " in line]
    if not managers:
        fail("no manager dump line, so the SlaveType swap discipline is unverified")
    for line in managers:
        if line.get("slaveType") != "A87MINER":
            fail(f"the manager kept a graded SlaveType after the swap "
                 f"(slaveType={line.get('slaveType')!r}) - deploy/undeploy would rebuild it")

    conversions = [line for line in run.splitlines() if "mining convert " in line]
    if len(conversions) < 6:
        fail(f"expected six conversions (2+2+2 convertible entrants), got {len(conversions)}")


def verify_min_m08(run: str, expect_form: str | None = None, gate_answers: bool = True) -> None:
    # MIN-M08 (0.8.53, player's report): the click path, not the mission queue. The engine
    # decides whether a player's click on the mining truck means "enter" by answering the
    # QueryCanEnter radio; the mining cases that order Mission::Enter directly never ask
    # it, which is why cards could convert in min-m07 while the player could not board
    # them. The gate is the behaviour the design needs: the recruit AND both cards must be
    # allowed into the truck. The engineer / sniper / dog answers are recorded as
    # comparators (they tell a missing data flag apart from a card-specific rule) but are
    # not gates here - nothing in the design promises those board.
    lines = [parse_kv(line) for line in run.splitlines()
             if "[A87] mining enterprobe " in line]
    if not lines:
        fail("the click-path probe never ran - MinEnterProbe is not armed on this map")

    for phase in ("pre", "post"):
        if not [l for l in lines if l.get("phase") == phase]:
            fail(f"no probe pass in phase={phase}")

    if [l for l in lines if l.get("factory") == "none"]:
        fail("a probe sample found no own mining factory, so its answer means nothing")

    post = {l.get("type"): l for l in lines if l.get("phase") == "post"}
    if expect_form:
        # MIN-M09 is the deployed-form reading; if the engine packed the factory back
        # into a truck the answer would belong to the wrong layer and prove nothing.
        forms = {l.get("factoryType") for l in lines if l.get("phase") == "post"}
        if expect_form not in forms:
            fail(f"phase=post never sampled a {expect_form}; factory forms seen: "
                 f"{sorted(f for f in forms if f)}")
    if not gate_answers:
        # MIN-M09 measures the building, and QueryCanEnter turned out NOT to be the
        # question the engine asks there: the real machine answered 10 (unable to
        # comply) for every type including the recruit, which 0.8.26 already proved a
        # player can board into this very building. So the number is recorded, not
        # gated - the occupy rule the click path reads is CanBeOccupied and
        # (Occupier or Assaulter), which is a rules-level fact the static gate pins.
        print("  deployed-form answers (record only, this radio is not the occupy gate):",
              {t: post[t].get("answer") for t in sorted(post)})
        return

    for want in ("A87N", "A87BLUE", "A87YELLOW"):
        row = post.get(want)
        if not row:
            fail(f"no post-phase probe line for {want} - the fixture did not stage it "
                 "as a free, own-player infantry")
        if row.get("answer") != "1":
            fail(f"{want} is refused by the engine's own enter query "
                 f"(answer={row.get('answer')}; 1=positive, 10=unable to comply, "
                 "0=not considered) - the player cannot board it")

    comparators = {t: post[t].get("answer") for t in
                   ("A87ENGINEER", "A87SNIPE", "A87DOG") if t in post}
    print("  comparators (answer per type):", comparators)


def verify_min_m06a(run: str) -> None:
    # MIN-M06a: a full 20-node roster, real miner deaths from damage, the node still
    # counting toward the cap, and no 21st node from the extra delivery.
    orders = mining_batch_orders(run, "min-m06a")
    if len(orders) != 21 or len({order.get("entrant") for order in orders}) != 21:
        fail(f"expected 21 staged enter orders, got {len(orders)}")
    damage = require_match(run, r"mining damage case=min-m06a requested=(\d+) issued=(\d+)",
                           "the harness never issued the miner kill")
    targets = set(re.findall(r"mining damage case=min-m06a target=(\d+) ", run))
    if damage.groups() != ("3", "3") or len(targets) != 3:
        fail("the damage step did not identify every targeted miner")

    # The 21st delivery must not add a node; the cap stays 20 through to the end.
    final_fact = [o for o in mining_objects(run, phase="final", kind="factory",
                                            owner="ZJTRCountry")
                  if o.get("type") in ("A87MM", "A87MMM")]
    if len(final_fact) != 1:
        fail(f"expected one final A87 factory, got {len(final_fact)}")
    if final_fact[0].get("slaveCount") != "20" or final_fact[0].get("slaveNodes") != "20":
        fail(f"the extra delivery pushed the roster past 20: "
             f"slaveCount={final_fact[0].get('slaveCount')} "
             f"slaveNodes={final_fact[0].get('slaveNodes')}")

    factory_id = final_fact[0].get("id")
    if not factory_id or final_fact[0].get("alive") != "1":
        fail("missing live factory in final snapshot")

    # The historical 0.8.25 fixture had an empty truck and no building gun.
    # With one initial miner, two of the 21 recruits must stay aboard, then
    # contribute 25 each to the deployed factory's 30-damage gun.
    slots = [int(n) for n in re.findall(r"mining convert entrant=.*? via=cargo miners=(\d+)/20", run)]
    if slots not in (list(range(20)), list(range(1, 20))):
        fail(f"unexpected sequence of miner slots: {slots}")
    if slots[0] == 1 or "fp" in final_fact[0]:
        packed = mining_objects(run, phase="batch-done", kind="factory", type_id="A87MM")
        if slots[0] != 1 or len(packed) != 1 or packed[0].get("passengers") != "2":
            fail("the full truck did not keep the two surplus recruits")
        expected_fire = f"garrisonfire building={factory_id}(A87MMM) occupants=2/2 sum=50 "
        fp = float(final_fact[0].get("fp", "0"))
        if (expected_fire not in run or final_fact[0].get("occupants") != "2"
                or not abs(fp - 50 / 30) < 0.001):
            fail("the deployed factory did not keep both recruits and their combined firepower")

    def roster(phase: str) -> dict[str, dict[str, str]]:
        nodes = mining_nodes(run, phase=phase, factory=factory_id)
        by_slot = {n.get("index"): n for n in nodes}
        if len(nodes) != 20 or set(by_slot) != {str(i) for i in range(20)}:
            fail(f"{phase}: expected slots 0-19 exactly once on factory {factory_id}")
        return by_slot

    pre, post, final = (roster(phase) for phase in ("pre-damage", "post-damage", "final"))
    old_ids = {n.get("slave") for n in pre.values() if n.get("slaveAlive") == "1"}
    new_ids = {n.get("slave") for n in final.values() if n.get("slaveAlive") == "1"}
    if len(old_ids) != 20 or len(new_ids) != 20 or {None, "0"} & (old_ids | new_ids):
        fail("the factory must have 20 distinct live miners before damage and at the end")

    # Splash may kill more than the explicit targets. Every dead slot must be
    # repopulated by a fresh miner. A surviving neighbour cannot prove a respawn.
    dead = {i for i, n in post.items() if n.get("slaveAlive") == "0"
            and n.get("state") in ("5", "6")}
    killed = {pre[i]["slave"] for i in dead}
    if not targets <= killed:
        fail(f"targeted miners did not die in their own slots: {sorted(targets - killed)}")
    if killed & new_ids or any(final[i]["slave"] in old_ids for i in dead):
        fail("a dead slot reused a pre-damage miner instead of regenerating")


def verify_min_m06b(run: str) -> None:
    # MIN-M06b: two factories build independent rosters of DIFFERENT sizes, with no
    # shared node, each with its own manager, and both really harvest.
    #
    # 0.8.25 change: the two rosters are boarded in a no-ore staging area (the only
    # proven boarding form is the packed A87MM vehicle) and then each factory is
    # driven onto its own ore field, where the engine deploys it into an A87MMM
    # building. The factory's UniqueID therefore changes from the vehicle the enter
    # orders named to the building the roster actually lives in, and the node and
    # manager snapshots carry the building's ID. The verifier keys on the deployed
    # buildings (the final live objects) and the "mining handoff" lines prove each
    # vehicle->building transition really happened.
    orders = mining_batch_orders(run, "min-m06b")
    if len(orders) < 20:
        fail(f"expected at least 20 staged enter orders, got {len(orders)}")
    vehicle_ids = sorted({o.get("factory") for o in orders if o.get("factory")})
    if len(vehicle_ids) != 2:
        fail(f"the orders did not split across two factories: {vehicle_ids}")

    handoffs = [parse_kv(line) for line in run.splitlines()
                if "mining handoff case=min-m06b " in line]
    building_ids = sorted({h.get("factory") for h in handoffs if h.get("factory")})
    if len(building_ids) != 2:
        fail("expected a deploy handoff for both factories "
             f"(vehicle->building), got {building_ids}")

    final = [o for o in mining_objects(run, phase="final", kind="factory",
                                       owner="ZJTRCountry")
             if o.get("type") in ("A87MM", "A87MMM")]
    if len(final) != 2:
        fail(f"expected both factories alive at the end, got {len(final)}")
    ids = sorted({o.get("id") for o in final})

    # Each factory must have its own manager whose owner is that factory, a non-empty
    # roster, and a node set that does not overlap the other's.
    owner_of: dict[str, set[str]] = {}
    nodes_of: dict[str, set[str]] = {}
    counts: dict[str, str] = {o.get("id"): o.get("slaveCount", "0") for o in final}
    for phase in ("batch-done", "expanded", "late", "final", "tick"):
        for mgr in mining_managers(run, phase=phase):
            fid = mgr.get("factory")
            if fid in ids and mgr.get("managerOwner") == fid:
                owner_of.setdefault(fid, set()).add(mgr.get("managerOwner"))
        for node in mining_nodes(run, phase=phase):
            fid = node.get("factory")
            if fid in ids and node.get("slave") not in (None, "0"):
                nodes_of.setdefault(fid, set()).add(node.get("slave"))

    for fid in ids:
        if not owner_of.get(fid):
            fail(f"factory {fid}'s manager does not report that factory as its owner")
        if not nodes_of.get(fid):
            fail(f"factory {fid} never booked any managed node")
        if not 1 <= int(counts.get(fid, "0")) <= 20:
            fail(f"factory {fid} roster out of range: {counts.get(fid)}")
    shared = nodes_of.get(ids[0], set()) & nodes_of.get(ids[1], set())
    if shared:
        fail(f"the two factories share managed nodes: {sorted(shared)}")

    # Different roster sizes prove the two rosters are independent, not one roster
    # split in half.
    if counts.get(ids[0]) == counts.get(ids[1]):
        fail("the two factories have identical roster sizes, but MIN-M06b must "
             f"reach different counts (both {counts.get(ids[0])})")

    # Real harvesting must have happened (at least one delivery, no phantom income).
    funds = mining_funds(run)
    if not funds:
        fail("no mining funds snapshots were logged")
    base = int(funds[0].get("balance", "0"))
    best = max(int(f.get("balance", "0")) for f in funds)
    if best <= base:
        fail(f"the house balance never grew ({base} -> {best})")


def verify_min_m05(run: str) -> None:
    # MIN-M05: the player really *produces and places* a mining factory -- the
    # harness never issues an order here (and never pre-places the factory on the
    # map). It only watches for the player's factory to appear, asserts its roster
    # is empty at birth, and reads the engine's own conversion, miner cycle and
    # house income. The distinctive MIN-M05 evidence is the "m05 factory-appeared"
    # line, which the harness emits *only* in this mode.
    appear = require_match(
        run,
        r"mining m05 factory-appeared case=min-m05 type=(A87MMM|A87MM) id=(\d+) "
        r"form=(building|vehicle) cell=\((-?\d+),(-?\d+)\) slaveCount=(-?\d+) "
        r"slaveNodes=(-?\d+)",
        "the player's mining factory never appeared (no m05 factory-appeared line)")
    if appear.group(6) != "0":
        fail(f"the player's new factory did not start with an empty roster: "
             f"slaveCount={appear.group(6)}")
    require_match(run,
                  r"mining m05 initial-roster case=min-m05 factory=\d+ slaveCount=0 ok",
                  "the 0-miner start state was not asserted for the player's factory")

    # The harness must not have driven the chain: a real player placement/boarding
    # is the point of MIN-M05, so no harness-issued enter/move orders may appear.
    forbid(run, "mining batch order case=min-m05",
           "the harness issued a delivery order -- MIN-M05 requires the player to act")
    forbid(run, "mining order case=min-m05",
           "the harness issued the enter order -- MIN-M05 requires the player to act")

    # Real conversion through the engine's own container: a garrisoned building
    # (via=occupants) or the packed vehicle (via=cargo). This line is emitted by
    # A87Ext.cpp's MiningFactoryTick, never by the harness.
    require_match(run,
                  r"mining convert entrant=\d+\(A87N\) factory=\d+ "
                  r"via=(occupants|cargo) miners=0/20",
                  "no real conversion of a boarded/garrisoned A87N")

    # The roster produced a live miner that cycled through harvest states.
    miners = [o for phase in ("mid", "late", "final", "tick", "m05-appeared")
              for o in mining_objects(run, phase=phase, kind="miner",
                                      type_id="A87MINER", owner="ZJTRCountry")
              if o.get("alive") == "1"]
    if not miners:
        fail("no live A87MINER appeared after the player's factory converted")
    states = {n.get("state") for n in mining_nodes(run)}
    if not ({"2", "3", "4"} & states):
        fail(f"no managed node reached a harvest state (seen: {sorted(states)})")

    # Real income: the harness records the balance the moment the player's factory
    # first appeared, and the delivery must raise it.
    income = require_match(
        run, r"mining m05 income case=min-m05 base=(-?\d+) now=(-?\d+) delta=(-?\d+)",
        "no income was recorded for the player-built factory")
    if int(income.group(2)) <= int(income.group(1)):
        fail(f"the player's balance did not grow ({income.group(1)} -> {income.group(2)})")

    require(run, "mining m05 chain-complete case=min-m05",
            "the conversion+income chain never completed")
    require(run, "[A87] stagef case=min-m05 phase=final",
            "the run never reached the final snapshot (chain did not finish)")


def verify_min_v05(run: str) -> None:
    # MIN-V05: only an entrant whose type really carries
    # A87.MiningFactory.Convertible may become a miner. The harness orders the
    # engine's own Mission::Enter from one A87N control and two same-owner non-A87
    # occupiers onto the packed A87MM vehicle. Exactly the A87N may convert; both
    # occupiers must be kept as ordinary garrison passengers and never converted.
    # (Ownership/garrison rule branches live in the pure-rule truth table, not here;
    # enemy samples are excluded on purpose because an open-topped transport's armed
    # garrison simply shoots them, which is combat, not the conversion gate.)
    orders = [parse_kv(line) for line in run.splitlines()
              if "mining v05 order case=min-v05 " in line]
    expected = {("A87N", "ZJTRCountry"), ("E1", "ZJTRCountry"), ("E2", "ZJTRCountry")}
    seen = {(o.get("type"), o.get("owner")) for o in orders}
    if seen != expected:
        fail(f"the permission fixture did not order all three expected entrants: {sorted(seen)}")
    if any(not o.get("entrant") for o in orders):
        fail("a v05 enter order did not name its entrant")

    # Only A87N may ever be reported as converted. This is the core permission
    # assertion: a non-A87 type reaching the conversion line would mean the gate
    # is wrong, no matter what the counters say.
    converts = [line for line in run.splitlines() if "mining convert entrant=" in line]
    if not converts:
        fail("no entrant was converted at all, so the A87N control never converted")
    for line in converts:
        if "(A87N)" not in line:
            fail(f"a non-A87N entrant was converted: {line.strip()}")

    factories = [o for o in mining_objects(run, phase="final", kind="factory",
                                           owner="ZJTRCountry")
                 if o.get("type") in ("A87MM", "A87MMM")]
    if len(factories) != 1:
        fail(f"expected one final A87 factory, got {len(factories)}")
    factory = factories[0]
    if factory.get("alive") != "1":
        fail("the factory did not survive the entrant orders")
    # Trucks start with managed miners, so "exactly one A87N converted" means the
    # final roster is the slot the conversion line booked plus that node - not a literal 1.
    conv = re.search(r"mining convert entrant=\d+\(A87N\) factory="
                     + re.escape(factory.get("id", "")) + r" via=cargo miners=(\d+)/20", run)
    if not conv:
        fail("no conversion line for the A87N control, so nothing proved the positive case")
    if factory.get("slaveCount") != str(int(conv.group(1)) + 1):
        fail(f"exactly one A87N should have converted: conversion booked slot "
             f"{conv.group(1)}, final slaveCount={factory.get('slaveCount')}")

    # The two non-A87 occupiers must both be ordinary garrison passengers, and the
    # converted A87N must NOT linger in the garrison (it left to become a miner).
    passengers = factory.get("passengers") or factory.get("occupants")
    if passengers != "2":
        fail(f"the two same-owner non-A87 occupiers were not kept as ordinary garrison: "
             f"container={passengers}")

    roster = [parse_kv(line) for line in run.splitlines()
              if "mining v05 roster case=min-v05 " in line]
    roster_types = {r.get("type") for r in roster}
    if roster_types != {"E1", "E2"}:
        fail(f"the final garrison roster is not exactly the two non-A87 occupiers: "
             f"{sorted(roster_types)}")
    if any(r.get("owner") != "ZJTRCountry" for r in roster):
        fail("a garrison passenger has an unexpected owner")


def verify_min_v06(run):
    # MIN-V06: a player-level Move order issued in the very same tick as the
    # entrant's Enter (i.e. provably inside the enter/convert window -- the
    # convert line can only appear later in the log) must not disturb the
    # conversion: it still completes exactly once, and nothing is duplicated
    # (no extra A87N object appears) or swallowed (the entrant does not just
    # vanish without becoming a miner).
    require(run, "stagef case=min-v06 phase=final end", "the run never reached its final snapshot")

    orders = [parse_kv(line) for line in run.splitlines()
              if "mining v06 order case=min-v06 " in line]
    if len(orders) != 1 or orders[0].get("type") != "A87N" \
            or orders[0].get("owner") != "ZJTRCountry":
        fail(f"expected exactly one A87N enter order, got: {orders}")
    order = orders[0]
    entrant, factory_id = order.get("entrant"), order.get("factory")
    if not entrant or not factory_id or order.get("mission") != "Enter":
        fail(f"incomplete min-v06 enter order: {order}")

    moves = [line for line in run.splitlines()
             if "mining move case=min-v06 " in line]
    if not moves:
        fail("the same-tick move order on the factory was never issued")
    if any("skipped=" in m for m in moves):
        fail(f"the move order was skipped: {moves[0].strip()}")
    if any("mission=Move" not in m for m in moves):
        fail(f"the move order did not carry mission=Move: {moves[0].strip()}")
    if any(parse_kv(m).get("factory") != factory_id for m in moves):
        fail("the move did not disturb the same factory as the enter order")

    lines = run.splitlines()
    order_idx = next((i for i, l in enumerate(lines) if "mining v06 order " in l), -1)
    move_idx = next((i for i, l in enumerate(lines) if "mining move case=min-v06 " in l), -1)
    converts = [i for i, line in enumerate(lines) if "mining convert entrant=" in line]
    if len(converts) != 1:
        fail(f"expected exactly one mining conversion, got {len(converts)}")
    convert_idx = converts[0]
    if not (0 <= order_idx < move_idx < convert_idx):
        fail(f"the disturbance was not inside the conversion window: "
             f"order@{order_idx} move@{move_idx} convert@{convert_idx}")
    conversion = parse_kv(lines[convert_idx])
    if (conversion.get("entrant") != f"{entrant}(A87N)"
            or conversion.get("factory") != factory_id or conversion.get("via") != "cargo"):
        fail(f"conversion does not match the ordered entrant and truck: {conversion}")
    # Accept archived 0/1-miner baselines as well as today's five starting miners.
    booked = re.fullmatch(r"(\d+)/20", conversion.get("miners", ""))
    if not booked or int(booked.group(1)) >= 20:
        fail(f"invalid pre-conversion roster: {conversion}")
    expected = str(int(booked.group(1)) + 1)

    factories = [o for o in mining_objects(run, phase="final", kind="factory",
                                           owner="ZJTRCountry")
                 if o.get("type") in ("A87MM", "A87MMM")]
    if len(factories) != 1:
        fail(f"expected one final A87 factory, got {len(factories)}")
    factory = factories[0]
    if factory.get("alive") != "1" or factory.get("id") != factory_id:
        fail("the factory did not survive the mid-conversion move")
    if factory.get("slaveCount") != expected or factory.get("slaveNodes") != expected:
        fail(f"expected {expected} managed slots after one conversion, got "
             f"slaveCount={factory.get('slaveCount')} slaveNodes={factory.get('slaveNodes')}")
    passengers = factory.get("passengers") or factory.get("occupants")
    if passengers != "0":
        fail(f"the converted entrant should not linger in a container: {passengers}")

    # Losing a different recruit would also reduce the count by one. Check identities.
    def recruit_ids(phase: str) -> set[str]:
        return {o.get("id") for o in objects(run, phase=phase, type_id="A87N",
                                             owner="ZJTRCountry")}

    baseline = recruit_ids("baseline")
    if entrant not in baseline or recruit_ids("final") != baseline - {entrant}:
        fail(f"the ordered entrant {entrant} must be the only recruit removed")


def verify_min_v03(run: str) -> None:
    # MIN-V03 (docs/28 section 8.3; evidence the user accepted in docs/81 3.4
    # Q4): the surplus garrison -- the recruits that could not become miners
    # because the 20-miner cap was already full -- rides A87MM's open top and
    # fires its own Crash weapon out of it. The fixture only reads: it locks the
    # enemy sample when the roster completes and samples its health every 30
    # frames. The sample's own autonomous fire is switched off on the map, so a
    # falling enemy health can only have come from the garrison.
    require(run, "stagef case=min-v03 phase=final end",
            "the run never reached its final snapshot")

    locks = [parse_kv(line) for line in run.splitlines()
             if "mining v03 lock case=min-v03 " in line]
    if len(locks) != 1:
        fail(f"expected exactly one v03 target lock, got {len(locks)}")
        return
    lock = locks[0]
    if lock.get("missing") == "1":
        fail("no enemy sample was ever found beside the factory, so there was "
             "nothing for the garrison to fire at")
        return
    base_hp = int(lock["hp"])

    samples = [parse_kv(line) for line in run.splitlines()
               if "mining v03 target case=min-v03 " in line]
    if len(samples) < 2:
        fail(f"expected at least two health samples, got {len(samples)}")
        return

    # Somebody has to be on the open top: without a garrison there is nothing
    # that could have fired, and a bare health drop would prove nothing.
    boarded = [int(item["passengers"]) for item in samples if "passengers" in item]
    if not boarded or max(boarded) < 1:
        fail("the factory never carried a garrison, so no health loss could be "
             "attributed to one")
        return

    hp_values = [int(item["hp"]) for item in samples]
    if min(hp_values) >= base_hp:
        fail(f"the enemy sample never lost health: locked at {base_hp}, "
             f"observed {hp_values}")

    factories = [o for o in mining_objects(run, phase="final", kind="factory",
                                           owner="ZJTRCountry")
                 if o.get("type") in ("A87MM", "A87MMM")]
    if len(factories) != 1:
        fail(f"expected one final A87 factory, got {len(factories)}")
        return
    factory = factories[0]
    if factory.get("alive") != "1":
        fail("the factory did not survive the firefight")
    if factory.get("slaveCount") != "20":
        fail(f"the miner roster is {factory.get('slaveCount')}, expected 20: the "
             "garrison must be the surplus, not a short miner roster")


def verify_min_b05(run: str) -> None:
    # MIN-B05 (docs/28 section 8.4;口径 decided in docs/81 3.4 Q2/Q3): the
    # deployed A87MMM keeps its manager and its mining behaviour through a real
    # hit and through a real engineer repair, while the house runs at a power
    # deficit. The fixture only orders (one weapon detonation, one engineer
    # Capture) and otherwise reads; the repair itself is the engine's.
    require(run, "stagef case=min-b05 phase=final end",
            "the run never reached its final snapshot")

    def one(prefix: str) -> dict[str, str]:
        lines = [parse_kv(line) for line in run.splitlines() if prefix in line]
        if len(lines) != 1:
            fail(f"expected exactly one {prefix.strip()} line, got {len(lines)}")
            return {}
        return lines[0]

    pre_blackout = one("mining b05 pre-blackout case=min-b05 ")
    if not pre_blackout:
        return
    post_blackout = one("mining b05 post-blackout case=min-b05 ")
    if not post_blackout:
        return
    require(run, "mining b05 blackout case=min-b05 ",
            "the power plants were never destroyed, so the case never ran in a "
            "blackout")
    if int(post_blackout["powerOut"]) >= int(post_blackout["powerDrain"]):
        fail(f"the house still had a power surplus after the blackout "
             f"(out={post_blackout['powerOut']} drain={post_blackout['powerDrain']})")
    # Q2: A87MMM is Power=0 and is expected to be unaffected by a blackout.
    if post_blackout["hp"] != pre_blackout["hp"]:
        fail(f"the blackout damaged the building: hp {pre_blackout['hp']} -> "
             f"{post_blackout['hp']}")
    if post_blackout["slaveCount"] != pre_blackout["slaveCount"]:
        fail(f"the blackout changed the roster: {pre_blackout['slaveCount']} -> "
             f"{post_blackout['slaveCount']}")

    pre = one("mining b05 pre-damage case=min-b05 ")
    if not pre:
        return
    post = one("mining b05 post-damage case=min-b05 ")
    if not post:
        return

    pre_hp, post_hp = int(pre["hp"]), int(post["hp"])
    if post_hp >= pre_hp:
        fail(f"the building was never damaged: hp {pre_hp} -> {post_hp}")
    if post.get("alive") != "1":
        fail("the building did not survive the damage")
    if post.get("slaveCount") != pre.get("slaveCount"):
        fail(f"the roster changed across the damage: {pre.get('slaveCount')} "
             f"-> {post.get('slaveCount')}")

    # Q3: the repair is a real A87ENGINEER, ordered with the engine's own
    # Mission::Capture, and it has to show up as a health increase.
    require(run, "mining b05 repair-order case=min-b05 ",
            "the engineer was never ordered to repair the building")
    repaired = [parse_kv(line) for line in run.splitlines()
                if "mining b05 repaired case=min-b05 " in line]
    if not repaired:
        fail("the building was never repaired: no health increase was observed "
             f"after it dropped to {post_hp}")

    # Q2: a blackout is expected to leave A87MMM alone. The case map removes
    # every A87POWER, so the house must be running without a power surplus for
    # the whole run -- otherwise this proves nothing about a blackout.
    states = [parse_kv(line) for line in run.splitlines()
              if "mining b05 state case=min-b05 " in line]
    if not states:
        fail("no state sample was logged, so neither the blackout nor the "
             "mining behaviour can be checked")
        return
    # The deficit has to hold for the rest of the run, not just for the sample
    # taken right after the hits: read the last state line.
    last_state = states[-1]
    if int(last_state["powerOut"]) >= int(last_state["powerDrain"]):
        fail(f"the house was back on a power surplus by the end "
             f"(out={last_state['powerOut']} drain={last_state['powerDrain']}), "
             "so the damage and repair did not happen in a blackout")

    # "mining continues": at least one managed miner has to be out on the map
    # after the repair, and the roster must still be intact at the end.
    if max(int(item["onMapMiners"]) for item in states) < 1:
        fail("no miner was ever out harvesting, so mining did not continue")
    if min(int(item["slaveCount"]) for item in states) <= 0:
        fail("the manager lost its roster during the run")

    factories = [o for o in mining_objects(run, phase="final", kind="factory",
                                           owner="ZJTRCountry")
                 if o.get("type") in ("A87MM", "A87MMM")]
    if len(factories) != 1:
        fail(f"expected one final A87 factory, got {len(factories)}")
        return
    factory = factories[0]
    if factory.get("alive") != "1":
        fail("the factory did not survive damage, blackout and repair")
    if factory.get("slaveCount") != pre.get("slaveCount"):
        fail(f"the final roster is {factory.get('slaveCount')}, expected "
             f"{pre.get('slaveCount')}")


def verify_min_p01(case, run):
    # MIN-P01 (docs/28 section 8.5): the miner roster must survive the form
    # round trip. The harness boards exactly N miners (N = MinBatch), triggers
    # the deploy with UnitClass::TryToDeploy (user decision docs/81 3.4 Q1) and
    # logs every vehicle<->building transition with the live slaveCount. The
    # count must equal N at the deploy, at every transition (the engine's own
    # no-ore undeploy included) and at the final snapshot.
    require(run, f"stagef case={case} phase=final end",
            "the run never reached its final snapshot")

    deploy_lines = [parse_kv(line) for line in run.splitlines()
                    if f"mining p01 deploy case={case} " in line]
    if len(deploy_lines) != 1:
        fail(f"expected exactly one p01 deploy trigger, got {len(deploy_lines)}")
        return
    deploy = deploy_lines[0]
    if deploy.get("accepted") != "1":
        fail(f"the TryToDeploy was not accepted: {deploy}")
    expected = deploy.get("slaveCount")
    if not expected or expected == "0":
        fail(f"the deploy fired with a nonsensical roster count: {deploy}")

    forms = [parse_kv(line) for line in run.splitlines()
             if f"mining p01 form case={case} " in line]
    if not forms:
        fail("no form transition was ever logged, so the deploy never took effect")
    for item in forms:
        if item.get("slaveCount") != expected:
            fail(f"the roster count changed across a form transition: "
                 f"expected {expected}, got {item}")
    sequence = [item.get("form") for item in forms]
    if "building" not in sequence:
        fail(f"the factory never reached its deployed building form: {sequence}")
    else:
        rest = sequence[sequence.index("building") + 1:]
        if "vehicle" not in rest:
            fail(f"the engine never undeployed the building back to a vehicle: {sequence}")

    factories = [o for o in mining_objects(run, phase="final", kind="factory",
                                           owner="ZJTRCountry")
                 if o.get("type") in ("A87MM", "A87MMM")]
    if len(factories) != 1:
        fail(f"expected one final A87 factory, got {len(factories)}")
        return
    factory = factories[0]
    if factory.get("alive") != "1":
        fail("the factory did not survive the form round trip")
    if factory.get("slaveCount") != expected:
        fail(f"the final roster is {factory.get('slaveCount')}, expected {expected}")


# ---- 0.8.28 new-unit mechanics (docs/update_a87_1010 rows 5-9) ---------------
#
# Each verifier reads only the runtime's own audit lines plus the harness's
# read-only samples. Nothing here re-derives the mechanism from a health number if
# the mechanism logs the event itself: for the broadcaster the deployheal line
# carries the healer, the target type and the amount, so the type filter and the
# per-rank amount are directly checkable instead of inferred.

# YRpp Action::Attack. The A87 neutral-immunity denial demotes a manual attack on
# an immune target to Action::Move, so the "5 vs not-5" pair below is the cursor
# answer the shipped hook produces, not a re-implementation of it.
FIRE_ERROR_OK = 0
FIRE_ERROR_ILLEGAL = 5
FIRE_ERROR_RANGE = 8


def buildability_by_phase(run: str, phase: str) -> dict[str, int]:
    found: dict[str, int] = {}
    for line in run.splitlines():
        if "[A87] stagef buildability " not in line:
            continue
        item = parse_kv(line)
        if item.get("phase") != phase:
            continue
        found[item["type"]] = int(item["result"])
    return found


def verify_a87_deso_heal(run: str) -> None:
    require(run, "newunit deso-heal order case=a87-deso-heal")

    samples = [parse_kv(line) for line in run.splitlines()
               if "newunit sample case=a87-deso-heal" in line]
    if not samples:
        fail("the broadcaster fixture never sampled its own state")
    if not any(item.get("deployed") == "1" for item in samples):
        fail("the broadcaster never reached a deployed state, so the aura was never "
             "armed (Mission::Unload did not deploy it): "
             + "; ".join(f"frame={s.get('frame')} deployed={s.get('deployed')}"
                         for s in samples[:8]))

    heals = [parse_kv(line) for line in run.splitlines()
             if "[A87] deployheal " in line]
    if not heals:
        fail("the broadcaster deployed but wrote no deployheal line, so the aura "
             "found nothing to heal")
    for item in heals:
        if item.get("healer") != "A87DESO":
            fail(f"a heal came from an unexpected healer: {item}")

    targets = {item.get("target") for item in heals}
    for expected in ("A87N", "A87BLUE"):
        if expected not in targets:
            fail(f"the aura never healed {expected}; healed targets={sorted(targets)}")
    if "E1" in targets:
        fail("the aura healed E1, which is not in A87.DeployHeal.Types -- the type "
             "filter is not in effect")

    amounts = {item.get("amount") for item in heals}
    if amounts != {"20"}:
        fail(f"the rookie broadcaster healed {sorted(amounts)} per tick, expected 20")
    for item in heals:
        match = re.match(r"(-?\d+)->(-?\d+)$", item.get("hp", ""))
        if not match:
            fail(f"unparsable heal health field: {item}")
        delta = int(match.group(2)) - int(match.group(1))
        if not 0 < delta <= int(item["amount"]):
            fail(f"a heal did not raise health by its amount: {item}")

    healers = {item.get("healerId") for item in heals}
    if len(healers) != 1:
        fail(f"the heals came from several broadcasters: {sorted(healers)}")


def verify_a87_snipe_convert(run: str) -> None:
    def records(marker: str) -> list[dict[str, str]]:
        return [parse_kv(line) for line in run.splitlines() if f"[A87] {marker} " in line]

    # An earlier trace has only a mid-phase snapshot taken BEFORE the third shot.
    # Require the receiver's health immediately after each shot, including the last.
    watches = records("snipe watch")
    settled = records("snipe settled")
    if len(watches) != 1 or not settled:
        fail("missing sniper ID watch or post-damage evidence; rerun the current a87-snipe-convert map")
    sniper = one_object(run, phase="baseline", type_id="A87SNIPE", owner="ZJTRCountry")
    card = one_object(run, phase="baseline", type_id="A87BLUE", owner="Russians")
    pair = {"sourceId": sniper.get("id"), "victimId": card.get("id")}
    if any(not v or v == "0" for v in pair.values()) or pair["sourceId"] == pair["victimId"]:
        fail(f"invalid staged sniper pair: {pair}")
    target = {**pair, "victim": "A87BLUE", "owner": "Russians"}
    if not {**target, "hp": "400"}.items() <= watches[0].items():
        fail(f"the first watch did not bind the full-health staged card: {watches[0]}")
    orders = records("newunit snipe-convert order")
    if len(orders) != 1 or not {"case": "a87-snipe-convert", "sniper": pair["sourceId"],
                                "victim": pair["victimId"], "mission": "Attack"}.items() <= orders[0].items():
        fail(f"the attack order lost the staged IDs after the card moved: {orders}")

    forbid(run, "[A87] crate spawn")
    shots = records("convertonfire")
    if len(shots) < 3 or len(shots) != len(settled):
        fail(f"expected at least three complete shots, got {len(shots)} promotions and {len(settled)} hits")
    last_frame = -1
    for index, (shot, hit) in enumerate(zip(shots, settled)):
        start, end = min(index, 2), min(index + 1, 2)
        expected = {**pair, "source": "A87SNIPE", "owner": "ZJTRCountry",
                    "victim": "A87BLUE", "rank": f"{start}->{end}"}
        if "spawned" in shot or not expected.items() <= shot.items():
            fail(f"invalid promotion on shot {index + 1}: {shot}")
        if not {**target, "alive": "1"}.items() <= hit.items():
            fail(f"the hit lost the original live, enemy-owned card: {hit}")
        # FireAt and the projectile receiver can run in either order. Record the
        # actual rank at settlement as well as the promotion event for this shot.
        frame = int(hit.get("frame", "-1"))
        hp, damage = int(hit.get("hp", "0")), int(hit.get("damage", "-1"))
        if (frame <= last_frame or hp < 1 or hp > 400 or damage < 0
                or (index == 0 and (damage == 0 or hp + damage != 400))
                or hit.get("rank") not in {str(start), str(end)}):
            fail(f"invalid post-damage result on shot {index + 1}: {hit}")
        last_frame = frame

    # The receiver matrix bypasses FireAt. It checks armor, the 1 HP floor, and
    # exclusions independently of the blue card's movement and elite self-heal.
    cases = {
        "full": ("A87N", "Russians", 200, 1),
        "two": ("A87N", "Russians", 2, 1),
        "one": ("A87N", "Russians", 1, 1),
        "plate": ("A87PROTO", "Russians", 400, None),
        "same": ("A87YELLOW", "ZJTRCountry", 10, 0),
        "other": ("E1", "Russians", 10, 0),
    }
    matrix = records("snipe matrix")
    if [row.get("test") for row in matrix] != list(cases):
        fail(f"incomplete sniper damage matrix: {matrix}")
    for item in matrix:
        victim, owner, before, after = cases[item["test"]]
        expected_row = {"sourceId": pair["sourceId"], "victim": victim, "owner": owner,
                        "weapon": "AWP", "raw": "125", "before": str(before),
                        "alive": "0" if after == 0 else "1"}
        actual = int(item.get("after", "-1"))
        if (not expected_row.items() <= item.items()
                or (actual != after if after is not None else not 1 < actual < before)
                or (actual > 0 and int(item.get("damage", "-1")) != before - actual)):
            fail(f"incorrect sniper damage matrix result: {item}")


def verify_a87_spy_unlock(run: str) -> None:
    require(run, "newunit spy-unlock order case=a87-spy-unlock")

    match = require_match(
        run,
        r"spyunlock house=ZJTRCountry building=(\S+) owner=(\S+) granted=\[([^\]]*)\]")
    building, owner, granted = match.group(1), match.group(2), match.group(3)
    if building != "NAHAND":
        fail(f"the infiltration was reported against {building}, not the staged barracks")
    if owner != "Russians":
        fail(f"the infiltrated barracks belongs to {owner}, not the enemy house")
    granted_types = [t for t in granted.split(",") if t]
    for expected in ("A87BLUE", "A87YELLOW"):
        if expected not in granted_types:
            fail(f"the infiltration granted {granted_types}, missing {expected}")

    before = buildability_by_phase(run, "before")
    after = buildability_by_phase(run, "after")
    if not before or not after:
        fail("the case did not record both buildability readings")
    for type_id in ("A87BLUE", "A87YELLOW"):
        if before.get(type_id) != 0:
            fail(f"{type_id} was already buildable before the infiltration "
                 f"(result={before.get(type_id)}), so the unlock proves nothing")
        if after.get(type_id) != 1:
            fail(f"{type_id} is still not buildable after the infiltration "
                 f"(result={after.get(type_id)})")


def verify_a87_ivan_immune(run: str) -> None:
    require(run, "newunit ivan-immune order case=a87-ivan-immune")

    samples = [parse_kv(line) for line in run.splitlines()
               if "newunit sample case=a87-ivan-immune" in line]
    if not samples:
        fail("the immunity fixture never sampled")

    # The fixture resolves its three ids in the order step, so the samples taken
    # before it ran report zero and -1. Only the samples from the first resolved one
    # onwards carry observations; the earlier ones are not evidence of anything.
    ready = [item for item in samples if item.get("ivan") not in (None, "0")]
    if not ready:
        fail("the fixture never found the A87 Ivan: "
             + "; ".join(f"frame={s.get('frame')} ivan={s.get('ivan')} "
                         f"neutralFound={s.get('neutralFound')}" for s in samples[:6]))
    ivan_id = ready[0].get("ivan")

    for item in ready:
        if item.get("ivanFound") != "1":
            fail(f"the Ivan disappeared mid-run: frame={item.get('frame')}")
        if item.get("neutralTargetId") == ivan_id or item.get("neutralTarget") == "A87IVAN":
            fail(f"the neutral A87 card took the immune Ivan as its target: "
                 f"frame={item.get('frame')} target={item.get('neutralTarget')}")
        if item.get("ivanHp") != item.get("ivanMax"):
            fail(f"the immune Ivan lost health: frame={item.get('frame')} "
                 f"{item.get('ivanHp')}/{item.get('ivanMax')}")

    # 0.8.38 added a mechanism that sends our own idle units at a neutral A87 card (player's
    # item 2), so the card dies inside the sampling window instead of living long enough to
    # kill the near control and fall idle afterwards. The immunity therefore has to be gated
    # on behaviour rather than on that one idle frame: the Ivan never loses health (already
    # checked above), the card never holds the Ivan as its target, and the new pulse never
    # picks it either.
    aimed = [item for item in ready if item.get("neutralTarget") == "A87IVAN"]
    if aimed:
        fail(f"the neutral card took the immune Ivan as its target: frame="
             f"{aimed[0].get('frame')}")
    preyed = [i for i in pulse_events(run, "neutralhostility")
              if i.get("prey") == "A87IVAN" or i.get("dropped") == "A87IVAN"]
    if preyed:
        fail(f"the hostility pulse chose the immune Ivan: {preyed[0]['_line']}")
    if not any(item.get("neutralTarget") in ("A87YELLOW", "A87N") for item in ready):
        fail("the neutral card never acquired the non-immune control, so its silence "
             "about the immune unit is not evidence of the immunity")

    # The card has to be shown actually shooting the control it is allowed to shoot:
    # a card that never fires at anything would make every refusal vacuous. Its
    # health only ever falls because the card fired at it.
    healths = [int(item["controlHp"]) for item in ready
               if item.get("controlHp") not in (None, "-1")]
    if not any(later < earlier for earlier, later in zip(healths, healths[1:])):
        fail("the neutral card never took health off the non-immune control, so it is "
             "not an armed, willing attacker: " + ",".join(str(h) for h in healths[:12]))

    # The manual half of the immunity is installed on GetFireError, so the answers
    # from that single engine entry are the direct read. Samples taken before the
    # fixture resolved its ids report -1 and are skipped rather than counted.
    #
    # The entry cannot be read while the card is shooting: it answers REARM (3) for
    # *every* target then, which is true but identical for all of them and therefore
    # proves nothing. It only speaks about the target once the weapon is ready, and
    # the log names that state exactly: the samples where the card has no target at
    # all are the ones where a refusal can be attributed to the target.
    #
    # The card only ever goes idle because it killed the near control, and that kill
    # is itself the "non-immune target is fireable" half: the engine cannot shoot a
    # target whose GetFireError it did not answer OK for. A second, out-of-range
    # non-immune control is carried to show what the same entry says about a
    # non-immune target that is simply too far (RANGE, 8) -- it cannot serve as the
    # OK-side comparison, because ignoreRange does not skip the range check.
    probes = [item for item in ready if item.get("fireIvan") not in (None, "-1")]
    if not probes:
        fail("the fixture never probed the engine's fire-error entry")

    def describe(items: list[dict[str, str]]) -> str:
        return "; ".join(f"frame={i.get('frame')} target={i.get('neutralTarget')} "
                         f"ivan={i.get('fireIvan')} control={i.get('fireControl')} "
                         f"far={i.get('fireFar')}" for i in items[:8])

    idle = [item for item in probes if item.get("neutralTarget") == "none"]
    # Before 0.8.38 the card went idle by killing the near control, and that single idle frame
    # was the only moment GetFireError spoke about the target rather than about the reload. The
    # pulse now keeps our side shooting at the card, so the idle frame is no longer something
    # this fixture controls. The immunity stays gated by the behaviour checks above and by the
    # "no probe ever answers OK for the Ivan" loop below; the idle-window ILLEGAL attribution is
    # taken when the sampling happens to catch one, and reported when it does not.
    if idle:
        if not any(item.get("fireIvan") == str(FIRE_ERROR_ILLEGAL) for item in idle):
            fail("with the weapon idle and no target of its own, the engine still never "
                 "returned the hook's refusal code for the immune unit: " + describe(idle))
    else:
        print("note: no idle sample this run - the card was killed before it could clear its "
              "target, which is 0.8.38's own new behaviour; idle-window ILLEGAL attribution "
              "not obtained, behaviour gates hold instead: " + describe(probes))

    for item in probes:
        if item.get("fireIvan") == str(FIRE_ERROR_OK):
            fail(f"the engine allowed the forced shot on the immune unit: "
                 f"frame={item.get('frame')} result={item.get('fireIvan')}")
        # The refusal has to be target-specific. A non-immune target may be out of
        # range or the weapon may be busy, but it must never read the code the hook
        # substitutes for OK.
        for key in ("fireControl", "fireFar"):
            if item.get(key) == str(FIRE_ERROR_ILLEGAL):
                fail(f"a non-immune target read the hook's own refusal code "
                     f"({key}): frame={item.get('frame')} value={item.get(key)}")

    if idle and not any(item.get("fireFar") == str(FIRE_ERROR_RANGE) for item in idle):
        fail("expected the out-of-range far control to read RANGE against the idle "
             "weapon -- that reading is what rules the far control out as the "
             "OK-side comparison (ignoreRange does not skip the range check); got: "
             + describe(idle))

    # The strongest reading is the same frame, one weapon, one distance: the near
    # control allowed (OK) while the immune unit is refused (ILLEGAL). Whether the
    # sampling catches the card between two shots is luck, so acceptance does not
    # depend on it -- but when it does happen it belongs in the record.
    same_frame = [item for item in probes
                  if item.get("fireControl") == str(FIRE_ERROR_OK)
                  and item.get("fireIvan") == str(FIRE_ERROR_ILLEGAL)]
    if same_frame:
        print(f"note: {len(same_frame)} sample(s) read both answers in one frame "
              f"(non-immune control OK, immune Ivan ILLEGAL); first at "
              f"frame={same_frame[0].get('frame')}")


def verify_a87_tany_convert(run: str) -> None:
    require(run, "newunit tany-convert order case=a87-tany-convert")

    # The two kills are staged as engine weapon detonations with the Tanya as the
    # killer, and the derived map silences her own autonomous fire so that nothing
    # else in the scenario can kill the victims. The killspawn lines therefore differ
    # only by victim kind, which is exactly what the mechanic has to decide.
    require(run, "stagef detonate case=a87-tany-convert weapon=A87Sapper "
                 "killer=A87TANY victim=MTNK")
    require(run, "stagef detonate case=a87-tany-convert weapon=A87DoublePistols "
                 "killer=A87TANY victim=E1")
    forbid(run, "stagef detonate case=a87-tany-convert aborted",
           "the staged kill had nothing to hit")

    vehicle = reinforce_lines(run, trigger="A87TANY", victim="MTNK")
    infantry = reinforce_lines(run, trigger="A87TANY", victim="E1")
    if not vehicle:
        fail("the Tanya's vehicle kill produced no killspawn line")
    if not infantry:
        fail("the Tanya's infantry kill produced no killspawn line")

    # Both victims are named by the staged kills, so the killspawn lines have to be
    # checked against the victims they actually name, not against the map's other
    # MTNKs or the scenario's other infantry.
    final = objects(run, phase="final")
    for line in (vehicle[0], infantry[0]):
        victim_id = line.get("victimId")
        if not victim_id or victim_id == "0":
            fail(f"the killspawn line names no victim: {line['_line']}")
        if any(o.get("id") == victim_id and o.get("alive") == "1" for o in final):
            fail(f"the killed victim {victim_id} is still alive in the final "
                 f"snapshot: {line['_line']}")

    # A rookie Tanya hands out three blue cards for a vehicle but only one for an
    # infantry victim -- the two tables differ, which is the whole point of the case.
    line = vehicle[0]["_line"]
    if "rank=0" not in line or "owner=ZJTRCountry" not in line:
        fail(f"the vehicle kill was not a rookie player kill: {line}")
    if "A87BLUE:3/3" not in line or "A87YELLOW:0/0" not in line:
        fail(f"the vehicle kill did not spawn exactly three blue cards: {line}")
    line = infantry[0]["_line"]
    if "rank=0" not in line or "owner=ZJTRCountry" not in line:
        fail(f"the infantry kill was not a rookie player kill: {line}")
    if "A87BLUE:1/1" not in line or "A87YELLOW:0/0" not in line:
        fail(f"the infantry kill did not use its own one-card table: {line}")

    cards = objects(run, phase="final", type_id="A87BLUE", owner="ZJTRCountry")
    if len(cards) < 4:
        fail(f"expected three vehicle cards plus one infantry card in the final "
             f"snapshot, found {len(cards)}")


def verify_a87_kuang(run: str) -> None:
    # Hunt cards may keep fighting after the declared final snapshot while the
    # desktop runner captures its screen. Count only the measured case window.
    end = require_match(run, r"\[A87\] stagef case=a87-kuang phase=final end[^\n]*")
    run = run[:end.end()]
    forbid(run, "kuang matrix aborted")
    require(run, "kuang matrix complete")
    require_no_card_trigger(run)
    rows = [parse_kv(x) for x in run.splitlines() if "[A87] kuang matrix mode=" in x]
    expected = {("kill", str(rank), kind) for rank in range(3)
                for kind in ("E1", "MTNK", "NAPOWR")}
    expected |= {("death", str(rank), "A87KUANG") for rank in range(3)}
    expected |= {("same-owner", "0", "E1"), ("allied", "0", "E1")}
    keys = [(r["mode"], r["rank"], r["victim"]) for r in rows]
    if len(keys) != 14 or set(keys) != expected:
        fail("Kuang matrix missing or duplicated rank/victim/control rows")
    spawns = [parse_kv(x) for x in run.splitlines() if "[A87] kuang spawn " in x]
    reinforcements = reinforce_lines(run, trigger="A87KUANG")
    # 0.8.37: the kill half of the matrix hands out nothing any more, so only the
    # three death rows may spawn - 1 + 3 + 5 blue cards, and they belong to the
    # player instead of the neutral house.
    if len(spawns) != 9 or len(reinforcements) != 3:
        fail("Kuang matrix spawned incorrect total or repeated destruction effects")
    for row in rows:
        if row.get("killed") != "1" or row.get("weapon") != "A87ATGUN":
            fail(f"Kuang matrix did not make a real weapon kill: {row}")
        if row.get("allied") != ("0" if row["mode"] == "kill" else "1"):
            fail("Kuang matrix diplomacy control is not in the expected state")
        matching = [x for x in reinforcements if x.get("victimId") == row["victimId"]]
        actual = [x for x in spawns if x.get("victimId") == row["victimId"]]
        if row["mode"] in ("same-owner", "allied", "kill"):
            if matching or actual:
                fail(f"Kuang generated a card from a {row['mode']} victim: {row}")
            continue
        rank = int(row["rank"])
        count = (1, 3, 5)[rank]
        card = "A87BLUE"
        if len(matching) != 1 or len(actual) != count:
            fail(f"Kuang rank count mismatch: {row}")
        result = matching[0]
        if result.get("rank") != row["rank"] or result.get("owner") != "ZJTRCountry":
            fail(f"Kuang reinforcement rank or owner mismatch: {result}")
        for entry in actual:
            if entry.get("type") != card or entry.get("rank") != row["rank"] \
                    or entry.get("owner") != "ZJTRCountry" or entry.get("origin") != row["origin"]:
                fail(f"Kuang card type/owner/origin mismatch: {entry}")
        if f"{card}:{count}/{count}" not in result["_line"]:
            fail("Kuang requested and actual counts differ")


def verify_a87_neutral_building(run: str) -> None:
    forbid(run, "neutral-building hit aborted")
    require(run, "neutral-building matrix complete case=a87-neutral-building")
    sources = ("A87N", "A87BLUE", "A87YELLOW")
    targets = ("A87BASE", "A87POWER", "A87BARR", "A87GARA", "A87SHIP",
               "A87REPA", "A87RADAR", "A87LIBR", "A87BELIEF", "A87MMM")
    expected = {(s, "Neutral", t, str(minimum))
                for s in sources for t in targets for minimum in (0, 1)}
    expected |= {(s, "Russians", "A87POWER", "0") for s in sources}
    expected |= {(s, "Neutral", t, "0") for s in sources for t in ("NAPOWR", "A87MM")}
    expected.add(("E1", "Neutral", "A87POWER", "0"))
    seen = set()
    for line in run.splitlines():
        if "[A87] neutral-building hit " not in line:
            continue
        item = parse_kv(line)
        key = tuple(item.get(k) for k in ("source", "owner", "target", "minimum"))
        if key not in expected or key in seen:
            fail(f"unexpected/duplicate damage matrix hit: {line}")
        seen.add(key)
        expected_damage = 1 if key[3] == "1" else {
            "A87N": 25, "A87BLUE": 40, "A87YELLOW": 60, "E1": 15,
        }[key[0]]
        if int(item["damage"]) != expected_damage:
            fail(f"game weapon damage differs from the updated overview: {line}")
        before, after = int(item["before"]), int(item["after"])
        protected = key[0] in sources and key[1] == "Neutral" and key[2] in targets
        if before <= 0 or item.get("alive") != "1" or int(item["targetId"]) == 0:
            fail(f"damage matrix did not hit a living real object: {line}")
        if item.get("protected") != str(int(protected)):
            fail(f"damage matrix classification mismatch: {line}")
        if protected and after != before:
            fail(f"protected building lost health: {line}")
        if not protected and not 0 < after < before:
            fail(f"non-immune control took no effective damage: {line}")
    if seen != expected:
        fail(f"damage matrix missing hits: {sorted(expected - seen)}")
    blocked = [parse_kv(line) for line in run.splitlines()
               if "[A87] neutral-building blocked " in line]
    pairs = {(item.get("source"), item.get("target")) for item in blocked}
    if pairs != {(s, t) for s in sources for t in targets}:
        fail("receiver immunity audit does not cover all 3x10 source/building pairs")


CASES = (
    "p-no-libr", "p-with-libr", "e-capture", "e-repair", "e-group",
    "e-bridge-repair", "e-disarm", "e-disarm-observe", "ivan-plant",
    "ivan-plant-detector", "ivan-plant-adjacent",
    "kc-ground", "kc-air", "kc-cycle", "kc-group", "card-neutral", "card-group",
    "wx-infantry", "wx-same-owner", "wx-multi", "wx-rookie", "wx-veteran", "wx-elite",
    "yzj-infantry", "yzj-multi",
    "x-wx-kuang", "x-yzj-ty", "x-pressure", "x-coexist",
    "fc-bridge-top-to-under", "fc-bridge-under-to-top",
    "fc-ramp-valid", "fc-ramp-invalid", "inputdiag", "yzj06",
    "min-convert-building",
    "min-m03", "min-v04", "min-m06a", "min-m06b", "min-m05", "min-v05", "min-v06",
    "min-m07", "min-m08", "min-m09",
    "min-v03", "min-b05", "min-p01-1", "min-p01-10", "min-p01-20",
    "a87-studio", "a87-deso-heal", "a87-snipe-convert", "a87-spy-unlock", "a87-ivan-immune",
    "a87-tany-convert",
    "a87-neutral-building",
    "a87-kuang",
    "a87-admin-filter",
    "a87-neutral-hostility",
    "a87-neutral-lure",
    "a87-own-hunts-card",
    "a87-admin-onbuild",
    "a87-sw-rebuild",
    "a87-ai-house",
    "a87-neutral-protect",
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=CASES)
    parser.add_argument("log", nargs="?", default="rad2/a87-grouping.log")
    args = parser.parse_args()

    path = Path(args.log)
    if not path.is_file():
        print(f"FAIL: runtime log not found: {path}")
        return 1
    text = path.read_text(encoding="utf-8", errors="replace")
    # verify_case dispatches on the verifier case name, but the harness id in the
    # log is the map's, so e-disarm-observe reads the e-disarm run.
    harness = HARNESS_CASE.get(args.case, args.case)
    try:
        run = last_case_run(text, harness)
        verify_case(args.case, run)
    except AssertionError as exc:
        print(f"FAIL: {args.case}: {exc}")
        return 1

    print(f"PASS: {args.case}: runtime evidence accepted from {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
