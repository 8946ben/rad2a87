#pragma once

// A87 unit mechanics that did not exist when the faction shipped
// (docs/update_a87_1010): the broadcaster's deploy-heal aura, the sniper's
// convert-on-fire, the spy's production unlock, the ivan's immunity to neutral
// A87 attackers, and the house-level query the buildability gate asks.
// Everything here talks to the live engine; the reusable decisions live in
// A87Reinforcements.cpp / A87Mining.cpp next door.

// CoordStruct is a using-alias for Vector3D<int>, not a class, so it cannot be
// forward declared the way the classes below are. The red-dot bomb entry point
// takes one by const reference, so the real definition has to be pulled in.
#include <GeneralStructures.h>

class TechnoClass;
class HouseClass;
class BuildingClass;
class BulletClass;
class TechnoTypeClass;
class AbstractClass;

namespace A87
{
	// Deploy-heal aura (row 5). Driven once per early update per source; the
	// interval in rules owns the cadence.
	void DeployHealTick(TechnoClass* pTechno);

	// Convert-on-fire (row 6). Called from the FireAt tail, after that shot's
	// visual and damage path has already run.
	void TryConvertOnFire(TechnoClass* pSource, AbstractClass* pTarget);

	// Shared eligibility test for the sniper's convert-on-fire. True when pSource
	// carries A87.ConvertOnFire.Enabled, and pVictim is a live, foreign-owned A87
	// infantry on that type's victim roster. The promotion (TryConvertOnFire) and the
	// damage clamp (A87::LimitPromotionDamage, which keeps the promoted victim alive to be
	// promoted at all) read this one test, so the two can never disagree about which
	// targets are spared the killing blow.
	bool IsConvertOnFireVictim(TechnoClass* pSource, TechnoClass* pVictim);

	// Spy unlock (row 7). Called with the building that was just infiltrated and
	// the house that did it.
	void OnBuildingInfiltrated(BuildingClass* pBuilding, HouseClass* pInfiltratorHouse);

	// True once pType's house has been granted pType by an infiltration.
	bool IsHouseUnlocked(HouseClass const* pHouse, TechnoTypeClass const* pType);

	// True for types that stay unbuildable until their house unlocks them. Both this
	// and IsHouseUnlocked take const pointers because the buildability gate hands
	// them the type straight out of the CanBuild hook, which only has a const view.
	bool IsSpyUnlockRequired(TechnoTypeClass const* pType);

	// Neutral immunity (row 8). True when pAttacker must never take pTarget as a
	// target at all, in either the acquisition or the manual-order path.
	bool IsNeutralImmuneTarget(TechnoClass* pAttacker, TechnoClass* pTarget);

	// A8 admin (docs/sync-update section 4). True when pFirer carries
	// A87.MindControlA87Only and pTarget is not an A87 type, so the link must not be
	// made. Checked both at acquisition and where the link is actually created.
	bool IsMindControlTargetDenied(TechnoClass* pFirer, TechnoClass* pTarget);

	// Neutral A87 units against A87 buildings (docs/sync-update section 2.2). True when
	// pAttacker is a Neutral-owned A87 unit eyeing an A87 building, which it can never
	// hurt - so it must not be allowed to lock on. Buildings that carry
	// A87.NeutralLure.Enabled (the red-dot signal device) are exempt by design.
	bool IsNeutralA87ForbiddenBuildingTarget(TechnoClass* pAttacker, TechnoClass* pTarget);

	// Neutral A87 recruits/cards cannot deal positive damage to A87 building
	// types. Called before shields and the engine's minimum-one-damage clamp.
	bool SuppressNeutralA87BuildingDamage(TechnoClass* pTarget, TechnoClass* pAttacker, int* pDamage);

	// ---------------------------------------------------------------------------
	// docs/sync-update section 7.4.
	// ---------------------------------------------------------------------------

	// Clamp for the per-instance firepower multiplier the resonance coil writes.
	// The pulse divides by the unit's own base damage, so a very weak gun would
	// otherwise be handed an absurd multiplier.
	constexpr double MinResonanceMultiplier = 0.01;
	constexpr double MaxResonanceMultiplier = 100.0;

	// Red-dot signal device. Once per interval this orders every neutral A87 unit
	// on the map to attack the device, so the whole scattered population of neutral
	// cards walks to it. There is deliberately no range gate: the design says the
	// whole map. The 0.8.29 neutral-versus-A87-building protection is left exactly
	// as it is, so the device cannot be destroyed by the swarm it gathers.
	void NeutralLureTick(TechnoClass* pTechno);

	// Mutual hostility between this faction and the neutral A87 population
	// (docs/sync-update section 1 / 7.5 item 21). The engine decides "do not go
	// hunting the Neutral house" from that house's MultiplayPassive flag, and the one
	// acquisition hook this repository owns can only veto a candidate, never release
	// one - so neither direction can be opened from there. This pulse issues the same
	// commands a player click issues instead: an own unit that has no target is sent
	// at the nearest neutral A87 unit within reach, and a neutral A87 unit that is
	// locked on an A87 building it can never hurt has that lock cleared. Red-dot
	// signal devices keep their claim on the neutral units through the exemption
	// IsNeutralA87ForbiddenBuildingTarget already implements.
	void NeutralHostilityTick(TechnoClass* pTechno);

	// A8 admin's on-placement sweep (docs/sync-update section 7.5 items 23 and 25).
	// OnAdminPlaced is called from the existing BuildingClass::Place hook the moment the
	// building makes its grand opening - which covers both a player finishing the
	// construction and a scenario placing the tower on load. The sweep itself is deferred
	// by A87.AdminOnBuild.Delay frames and run from AdminConvertTick, because Place fires
	// while the scenario is still creating its own [Infantry] records: sweeping in that
	// frame would see an empty map and convert nothing, silently.
	//
	// The subvert is a plain ownership change. It used to be CaptureManagerExt::CaptureUnit,
	// the call the mind-control bullet makes, which bounded the sweep by the tower's link
	// count and unwound when the tower was lost. 0.8.40 took the tower's weapon away and the
	// cap with it: the cards become ours outright, health and rank intact, and nothing
	// reverts when the tower is sold or destroyed.
	void OnAdminPlaced(BuildingClass* pBuilding);
	void AdminConvertTick(TechnoClass* pTechno);

	// A87 resonance coil. Once per interval it measures the effective attack power
	// of every own mobile unit inside its reach, averages them, and sets every one
	// of them to that average, flattening the group. Implemented on top of the
	// engine's per-instance TechnoClass::FirepowerMultiplier, which vanilla already
	// applies to outgoing damage, so no weapon section is ever edited.
	void ResonanceTick(TechnoClass* pTechno);

	// Red-dot bomb. Called from the BulletClass detonation hook for every bullet;
	// returns false for anything that is not the A87 carrier warhead, so the hook
	// stays inert for the real Soviet nuke. On a match it plays the visual-only
	// burst at the chosen cell and sends every neutral A87 unit there to hunt.
	bool OnRedDotBombDetonated(BulletClass* pBullet, const CoordStruct& detonationCoords);
}
