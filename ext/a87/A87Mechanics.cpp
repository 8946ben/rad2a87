#include <Ext/A87/A87Ext.h>
#include <Ext/A87/A87Mechanics.h>

#include <AbstractClass.h>
#include <BulletClass.h>
#include <BuildingClass.h>
#include <BuildingTypeClass.h>
#include <CellClass.h>
#include <Conversions.h>
#include <FootClass.h>
#include <HouseClass.h>
#include <InfantryClass.h>
#include <InfantryTypeClass.h>
#include <MapClass.h>
#include <OverlayTypeClass.h>
#include <ScenarioClass.h>
#include <RulesClass.h>
#include <Unsorted.h>
#include <TechnoClass.h>
#include <TechnoTypeClass.h>
#include <WarheadTypeClass.h>

#include <Helpers/Macro.h>

#include <Ext/House/Body.h>
#include <Ext/Techno/Body.h>
#include <Ext/TechnoType/Body.h>
#include <Ext/WarheadType/Body.h>

#include <algorithm>
#include <cstdint>
#include <string>
#include <vector>

namespace A87
{
	namespace
	{
		// The A87 prefix is the same rule SuppressNeutralA87BuildingDamage already
		// uses to decide what counts as an A87 object.
		bool HasA87Prefix(const char* pId)
		{
			return pId && _strnicmp(pId, "A87", 3) == 0;
		}

		bool IsNeutralOwner(HouseClass const* pHouse)
		{
			return pHouse && pHouse == HouseClass::FindNeutral();
		}

		// "Unit" for these two mechanics means something that walks or drives, never
		// a building and never cargo.
		bool IsMobileFoot(TechnoClass* pTechno)
		{
			if (!pTechno)
				return false;

			switch (pTechno->WhatAmI())
			{
			case AbstractType::Infantry:
			case AbstractType::Unit:
			case AbstractType::Aircraft:
				return true;
			default:
				return false;
			}
		}

		bool IsLiveOnMap(TechnoClass* pTechno)
		{
			return pTechno && pTechno->IsAlive && pTechno->Health > 0 && !pTechno->InLimbo;
		}

		// True while the cell still carries a crate overlay. A crate this building
		// spawned stays "live" exactly while its own cell keeps that overlay, which is
		// how a picked-up crate frees one slot in the spawner's own bookkeeping.
		bool CellHasCrate(const CellStruct& cell)
		{
			auto const pCell = MapClass::Instance.TryGetCellAt(cell);
			if (!pCell || pCell->OverlayTypeIndex < 0)
				return false;

			auto const pOverlay = OverlayTypeClass::Array.GetItem(pCell->OverlayTypeIndex);
			return pOverlay && pOverlay->Crate;
		}

		// Attack power for the resonance coil: the damage its own gun carries before
		// any multiplier. Read off the instance rather than the type, because
		// TechnoClass::GetWeapon already accounts for veteran weapon swaps, and only
		// the instance knows which slot it would really fire. The secondary slot is
		// the fallback because a few cards put their punch there; a unit with neither
		// returns 0 and sits the pulse out.
		int PrimaryDamage(TechnoClass* pTechno)
		{
			for (int index = 0; index < 2; ++index)
			{
				auto const pWeapon = pTechno->GetWeapon(index);
				if (pWeapon && pWeapon->WeaponType && pWeapon->WeaponType->Damage > 0)
					return pWeapon->WeaponType->Damage;
			}

			return 0;
		}

		// Reach of the building's own gun, used only when the rules do not pin an
		// A87.Resonance.Range of their own.
		int PrimaryRange(TechnoClass* pTechno)
		{
			auto const pWeapon = pTechno->GetWeapon(0);
			return (pWeapon && pWeapon->WeaponType) ? pWeapon->WeaponType->Range : 0;
		}

	// Nearest live techno the hunter may shoot at, measured in map cells and capped by
	// "reach" - the hunter's own weapon range or eyes, whichever carries further. The
	// caller supplies the acceptance test so both directions of the hostility pulse walk
	// the array the same way. Returns nullptr when nothing legal is within reach.
	TechnoClass* NearestPrey(TechnoClass* pHunter, int reach,
		bool (*pAccept)(TechnoClass*, TechnoClass*))
	{
		if (!pHunter || reach <= 0)
			return nullptr;

		const auto sourceCell = CellClass::Coord2Cell(pHunter->GetCoords());
		const int64_t rangeSquared = static_cast<int64_t>(reach) * reach;

		TechnoClass* nearest = nullptr;
		int64_t nearestSquared = 0;

		for (auto const pCandidate : TechnoClass::Array)
		{
			if (!pCandidate || pCandidate == pHunter)
				continue;

			if (!IsLiveOnMap(pCandidate) || pCandidate->Transporter)
				continue;

			if (!pAccept(pHunter, pCandidate))
				continue;

			const auto cell = CellClass::Coord2Cell(pCandidate->GetCoords());
			const int64_t dx = static_cast<int64_t>(cell.X) - sourceCell.X;
			const int64_t dy = static_cast<int64_t>(cell.Y) - sourceCell.Y;
			const int64_t squared = dx * dx + dy * dy;

			if (squared > rangeSquared)
				continue;

			if (!nearest || squared < nearestSquared)
			{
				nearest = pCandidate;
				nearestSquared = squared;
			}
		}

		return nearest;
	}

	// Ours -> neutral A87: the faction war only, never the rest of the Neutral house -
	// no vanilla conscripts, no civilians, no neutral buildings.
	bool AcceptNeutralA87Unit(TechnoClass*, TechnoClass* pCandidate)
	{
		if (!IsMobileFoot(pCandidate) || !IsNeutralOwner(pCandidate->Owner))
			return false;

		auto const pCandidateType = pCandidate->GetTechnoType();
		return pCandidateType && HasA87Prefix(pCandidateType->ID);
	}

	// Neutral A87 -> anything it can actually damage. The exclusions are the two the
	// existing layers already apply, and they have to be re-applied here or the pulse would
	// undo them: 0.8.29 zeroes a neutral card's damage against A87 buildings, and 0.8.28's
	// A87.NeutralImmune keeps the Ivan out of a neutral card's reach entirely. Retargeting
	// at a target those rules forbid would be worse than the stuck lock being replaced.
	bool AcceptHarmableEnemy(TechnoClass* pHunter, TechnoClass* pCandidate)
	{
		if (IsNeutralOwner(pCandidate->Owner))
			return false;

		if (IsNeutralImmuneTarget(pHunter, pCandidate))
			return false;

		return !IsNeutralA87ForbiddenBuildingTarget(pHunter, pCandidate);
	}

#ifndef IS_RELEASE_VER
	// One line per pulse that changed anything. weaponLeptons and sight are logged raw
	// because "reach" is derived from them and a units mistake there is otherwise
	// invisible: a reach that swallows the whole map looks exactly like a working pulse.
	void LogNeutralHostility(const char* pCase, TechnoTypeClass* pHunterType, TechnoClass* pHunter,
		TechnoClass* pDropped, TechnoClass* pPrey, int reach, int weaponLeptons)
	{
		const auto from = CellClass::Coord2Cell(pHunter->GetCoords());
		auto const pDroppedType = pDropped ? pDropped->GetTechnoType() : nullptr;
		auto const pPreyType = pPrey ? pPrey->GetTechnoType() : nullptr;
		const auto to = CellClass::Coord2Cell(pPrey ? pPrey->GetCoords() : pHunter->GetCoords());

		AuditLog("[A87] neutralhostility case=%s hunter=%s hunterId=%u hunterKind=%d "
			"hunterCell=(%d,%d) reach=%d weaponLeptons=%d sight=%d dropped=%s prey=%s "
			"preyId=%u preyCell=(%d,%d)\n",
			pCase,
			pHunterType && pHunterType->ID ? pHunterType->ID : "n/a",
			pHunter->UniqueID, static_cast<int>(pHunter->WhatAmI()),
			from.X, from.Y, reach, weaponLeptons, pHunterType ? pHunterType->Sight : 0,
			pDroppedType && pDroppedType->ID ? pDroppedType->ID : "-",
			pPreyType && pPreyType->ID ? pPreyType->ID : "-",
			pPrey ? pPrey->UniqueID : 0u, to.X, to.Y);
	}
#endif

		int DeployHealAmountFor(TechnoClass* pSource, const TechnoTypeExt::ExtData* pTypeExt)
		{
			if (pSource->Veterancy.IsElite())
				return pTypeExt->A87_DeployHealAmountElite.Get();

			if (pSource->Veterancy.IsVeteran())
				return pTypeExt->A87_DeployHealAmountVeteran.Get();

			return pTypeExt->A87_DeployHealAmountRookie.Get();
		}

		bool IsHealableType(const ValueableVector<TechnoTypeClass*>& types, TechnoTypeClass* pType)
		{
			// An empty list means "any type", which is the shipped fallback for a
			// healer without a configured roster.
			if (types.empty())
				return true;

			return std::any_of(types.begin(), types.end(), [pType](TechnoTypeClass* pCandidate)
			{
				return pCandidate == pType;
			});
		}
	}

	void DeployHealTick(TechnoClass* pTechno)
	{
		if (!pTechno || !pTechno->Owner)
			return;

		auto const pType = pTechno->GetTechnoType();
		if (!pType)
			return;

		auto const pTypeExt = TechnoTypeExt::ExtMap.Find(pType);
		if (!pTypeExt || !pTypeExt->A87_DeployHealEnabled.Get())
			return;

		if (!pTechno->IsAlive || pTechno->Health <= 0 || pTechno->InLimbo)
			return;

		// A healer riding inside something is not holding an aura.
		if (pTechno->Transporter)
			return;

		if (pTypeExt->A87_DeployHealRequireDeployed.Get())
		{
			auto const pInfantry = abstract_cast<InfantryClass*>(pTechno);
			if (!pInfantry || !pInfantry->IsDeployed())
				return;
		}

		const int interval = std::max(1, pTypeExt->A87_DeployHealInterval.Get());
		auto const pExt = TechnoExt::ExtMap.Find(pTechno);
		if (!pExt)
			return;
		int& timer = pExt->A87_State.HealTicks;
		++timer;

		if (timer < interval)
			return;

		timer = 0;

		const int amount = DeployHealAmountFor(pTechno, pTypeExt);
		if (amount <= 0)
			return;

		const int range = std::max(1, pTypeExt->A87_DeployHealRange.Get());
		const int64_t rangeSquared = static_cast<int64_t>(range) * range;
		const auto sourceCell = CellClass::Coord2Cell(pTechno->GetCoords());
		const bool affectAllies = pTypeExt->A87_DeployHealAffectAllies.Get();

		for (auto const pTarget : TechnoClass::Array)
		{
			if (!pTarget || pTarget == pTechno || !pTarget->Owner)
				continue;

			if (!pTarget->IsAlive || pTarget->Health <= 0 || pTarget->InLimbo || pTarget->Transporter)
				continue;

			const bool sameHouse = pTarget->Owner == pTechno->Owner;
			if (!sameHouse && !(affectAllies && pTechno->Owner->IsAlliedWith(pTarget->Owner)))
				continue;

			auto const pTargetType = pTarget->GetTechnoType();
			if (!pTargetType || pTarget->Health >= pTargetType->Strength)
				continue;

			if (!IsHealableType(pTypeExt->A87_DeployHealTypes, pTargetType))
				continue;

			const auto targetCell = CellClass::Coord2Cell(pTarget->GetCoords());
			const int64_t dx = static_cast<int64_t>(targetCell.X) - sourceCell.X;
			const int64_t dy = static_cast<int64_t>(targetCell.Y) - sourceCell.Y;
			if (dx * dx + dy * dy > rangeSquared)
				continue;

			const int before = pTarget->Health;
			const int healed = std::min(pTargetType->Strength, before + amount);
			pTarget->Health = healed;
			pTarget->Mark(MarkType::Change);

#ifndef IS_RELEASE_VER
			AuditLog("[A87] deployheal healer=%s healerId=%u cell=(%d,%d) target=%s targetId=%u "
				"hp=%d->%d amount=%d\n",
				pType->ID, pTechno->UniqueID, sourceCell.X, sourceCell.Y,
				pTargetType->ID, pTarget->UniqueID, before, healed, amount);
#endif
		}
	}

	bool IsConvertOnFireVictim(TechnoClass* pSource, TechnoClass* pVictim)
	{
		if (!pSource || !pVictim || !pSource->Owner || !pVictim->Owner)
			return false;

		auto const pSourceType = pSource->GetTechnoType();
		if (!pSourceType)
			return false;

		auto const pSourceTypeExt = TechnoTypeExt::ExtMap.Find(pSourceType);
		if (!pSourceTypeExt || !pSourceTypeExt->A87_ConvertOnFireEnabled.Get())
			return false;

		if (pVictim == pSource || !pVictim->IsAlive || pVictim->Health <= 0 || pVictim->InLimbo)
			return false;

		if (pSourceTypeExt->A87_ConvertOnFireRequireInfantryVictim.Get()
			&& pVictim->WhatAmI() != AbstractType::Infantry)
		{
			return false;
		}

		if (pSourceTypeExt->A87_ConvertOnFireRequireDifferentOwner.Get()
			&& pVictim->Owner == pSource->Owner)
		{
			return false;
		}

		auto const pVictimType = pVictim->GetTechnoType();
		if (!pVictimType)
			return false;

		auto const& victimTypes = pSourceTypeExt->A87_ConvertOnFireVictimTypes;
		if (!victimTypes.empty())
		{
			const bool allowed = std::any_of(victimTypes.begin(), victimTypes.end(),
				[pVictimType](TechnoTypeClass* pCandidate) { return pCandidate == pVictimType; });

			if (!allowed)
				return false;
		}

		return true;
	}

	void TryConvertOnFire(TechnoClass* pSource, AbstractClass* pTarget)
	{
		if (!pSource || !pTarget)
			return;

		auto const pVictim = abstract_cast<TechnoClass*>(pTarget);
		if (!IsConvertOnFireVictim(pSource, pVictim))
			return;

		// 0.8.52 (player): the victim is no longer replaced or removed. The hit promotes
		// it one veterancy step instead - rookie -> veteran -> elite, capped at elite.
		// A87::LimitPromotionDamage protects the victim when the projectile is
		// resolved, which can happen after this fire event. A87.ConvertOnFire.Types
		// stays dormant: promotion never creates a replacement.
		const int rank = pVictim->Veterancy.IsElite() ? 2
			: (pVictim->Veterancy.IsVeteran() ? 1 : 0);

		if (rank < 2)
		{
			pVictim->Veterancy = VeterancyStruct(static_cast<double>(rank + 1));
			pVictim->Mark(MarkType::Change);
		}

#ifndef IS_RELEASE_VER
		const auto cell = CellClass::Coord2Cell(pVictim->GetCoords());
		AuditLog("[A87] convertonfire source=%s sourceId=%u victim=%s victimId=%u "
			"rank=%d->%d cell=(%d,%d) owner=%s\n",
			pSource->GetTechnoType()->ID, pSource->UniqueID,
			pVictim->GetTechnoType()->ID, pVictim->UniqueID,
			rank, rank < 2 ? rank + 1 : rank, cell.X, cell.Y,
			pSource->Owner->Type ? pSource->Owner->Type->ID : "none");
#endif
	}

	void OnBuildingInfiltrated(BuildingClass* pBuilding, HouseClass* pInfiltratorHouse)
	{
		if (!pBuilding || !pInfiltratorHouse || !pBuilding->Owner)
			return;

		// Only an infantry factory unlocks infantry production; a spy walking into
		// a power plant grants nothing.
		auto const pBuildingType = pBuilding->Type;
		if (!pBuildingType || pBuildingType->Factory != AbstractType::InfantryType)
			return;

		if (pBuilding->Owner == pInfiltratorHouse)
			return;

		auto const pHouseExt = HouseExt::ExtMap.Find(pInfiltratorHouse);
		if (!pHouseExt)
			return;
		auto& granted = pHouseExt->A87_SpyUnlocks;

		for (auto const pInfantryType : InfantryTypeClass::Array)
		{
			if (!pInfantryType)
				continue;

			auto const pTypeExt = TechnoTypeExt::ExtMap.Find(pInfantryType);
			if (!pTypeExt || !pTypeExt->A87_SpyUnlockSource.Get())
				continue;

			for (auto const pUnlock : pTypeExt->A87_SpyUnlockTypes)
			{
				if (!pUnlock)
					continue;

				if (std::find(granted.begin(), granted.end(), pUnlock) == granted.end())
					granted.push_back(pUnlock);
			}
		}

#ifndef IS_RELEASE_VER
		std::string grantedIds;
		for (auto const pType : granted)
		{
			if (!grantedIds.empty())
				grantedIds += ',';

			grantedIds += pType ? pType->ID : "?";
		}

		AuditLog("[A87] spyunlock house=%s building=%s owner=%s granted=[%s]\n",
			pInfiltratorHouse->Type ? pInfiltratorHouse->Type->ID : "none",
			pBuildingType->ID,
			pBuilding->Owner->Type ? pBuilding->Owner->Type->ID : "none",
			grantedIds.c_str());
#endif
	}

	bool IsHouseUnlocked(HouseClass const* pHouse, TechnoTypeClass const* pType)
	{
		if (!pHouse || !pType)
			return false;

		auto const pHouseExt = HouseExt::ExtMap.Find(pHouse);
		if (!pHouseExt)
			return false;

		auto const& granted = pHouseExt->A87_SpyUnlocks;
		return std::find(granted.begin(), granted.end(), pType) != granted.end();
	}

	bool IsSpyUnlockRequired(TechnoTypeClass const* pType)
	{
		if (!pType)
			return false;

		auto const pTypeExt = TechnoTypeExt::ExtMap.Find(pType);
		return pTypeExt && pTypeExt->A87_SpyUnlockRequired.Get();
	}

	bool IsNeutralImmuneTarget(TechnoClass* pAttacker, TechnoClass* pTarget)
	{
		if (!pAttacker || !pTarget || !pAttacker->Owner)
			return false;

		auto const pTargetType = pTarget->GetTechnoType();
		if (!pTargetType)
			return false;

		auto const pTargetTypeExt = TechnoTypeExt::ExtMap.Find(pTargetType);
		if (!pTargetTypeExt || !pTargetTypeExt->A87_NeutralImmune.Get())
			return false;

		// Only neutral attackers are barred; an enemy house still shoots freely.
		if (pAttacker->Owner != HouseClass::FindNeutral())
			return false;

		auto const& attackerTypes = pTargetTypeExt->A87_NeutralImmuneAttackerTypes;
		if (attackerTypes.empty())
			return true;

		auto const pAttackerType = pAttacker->GetTechnoType();
		if (!pAttackerType)
			return false;

		return std::any_of(attackerTypes.begin(), attackerTypes.end(),
			[pAttackerType](TechnoTypeClass* pCandidate) { return pCandidate == pAttackerType; });
	}

	// docs/sync-update section 4: the A8 admin only subverts A87 objects. Same prefix
	// test the neutral lure and the red-dot rally use, so "is this ours" has exactly
	// one meaning in this codebase.
	bool IsMindControlTargetDenied(TechnoClass* pFirer, TechnoClass* pTarget)
	{
		if (!pFirer || !pTarget)
			return false;

		auto const pFirerType = pFirer->GetTechnoType();
		if (!pFirerType)
			return false;

		auto const pFirerTypeExt = TechnoTypeExt::ExtMap.Find(pFirerType);
		if (!pFirerTypeExt || !pFirerTypeExt->A87_MindControlA87Only.Get())
			return false;

		auto const pTargetType = pTarget->GetTechnoType();
		return !pTargetType || _strnicmp(pTargetType->ID, "A87", 3) != 0;
	}

	// docs/sync-update section 1/2.2 (2026-10-13): a neutral A87 unit must not pick an
	// A87 building as a target in the first place. Zeroing its damage (0.8.29) left the
	// unit parked in front of a building it can never hurt, ignoring the real enemies
	// standing next to it. The red-dot signal device is the one exempt type - dragging
	// these units onto itself is its whole purpose - and it is recognised through the
	// key it already carries, so no new key is introduced.
	bool IsNeutralA87ForbiddenBuildingTarget(TechnoClass* pAttacker, TechnoClass* pTarget)
	{
		if (!pAttacker || !pTarget || pAttacker->Owner != HouseClass::FindNeutral())
			return false;

		auto const pAttackerType = pAttacker->GetTechnoType();
		if (!pAttackerType || !pAttackerType->ID
			|| _strnicmp(pAttackerType->ID, "A87", 3) != 0)
		{
			return false;
		}

		if (!abstract_cast<BuildingClass*>(pTarget))
			return false;

		auto const pTargetType = pTarget->GetTechnoType();
		if (!pTargetType || !pTargetType->ID || _strnicmp(pTargetType->ID, "A87", 3) != 0)
			return false;

		auto const pTargetTypeExt = TechnoTypeExt::ExtMap.Find(pTargetType);
		return !(pTargetTypeExt && pTargetTypeExt->A87_NeutralLureEnabled.Get());
	}

	bool SuppressNeutralA87BuildingDamage(TechnoClass* pTarget, TechnoClass* pAttacker, int* pDamage)	{
		if (!pDamage || *pDamage <= 0 || !pTarget || !pAttacker
			|| pAttacker->Owner != HouseClass::FindNeutral())
		{
			return false;
		}

		auto const pBuilding = abstract_cast<BuildingClass*>(pTarget);
		if (!pBuilding || !pBuilding->Type || _strnicmp(pBuilding->Type->ID, "A87", 3) != 0)
			return false;

		auto const pAttackerType = pAttacker->GetTechnoType();
		if (!pAttackerType || (_strcmpi(pAttackerType->ID, "A87N") != 0
			&& _strcmpi(pAttackerType->ID, "A87BLUE") != 0
			&& _strcmpi(pAttackerType->ID, "A87YELLOW") != 0))
		{
			return false;
		}

#ifndef IS_RELEASE_VER
		const auto sourceCell = CellClass::Coord2Cell(pAttacker->GetCoords());
		const auto targetCell = CellClass::Coord2Cell(pTarget->GetCoords());
		AuditLog("[A87] neutral-building blocked source=%s sourceId=%u sourceCell=(%d,%d) "
			"target=%s targetId=%u targetCell=(%d,%d) damage=%d->0\n",
			pAttackerType->ID, pAttacker->UniqueID, sourceCell.X, sourceCell.Y,
			pBuilding->Type->ID, pTarget->UniqueID, targetCell.X, targetCell.Y, *pDamage);
#endif
		*pDamage = 0;
		return true;
	}

	// ---------------------------------------------------------------------------
	// docs/sync-update section 7.4.
	// ---------------------------------------------------------------------------

	void NeutralLureTick(TechnoClass* pTechno)
	{
		if (!pTechno || !pTechno->Owner)
			return;

		auto const pType = pTechno->GetTechnoType();
		if (!pType)
			return;

		auto const pTypeExt = TechnoTypeExt::ExtMap.Find(pType);
		if (!pTypeExt || !pTypeExt->A87_NeutralLureEnabled.Get())
			return;

		if (!IsLiveOnMap(pTechno))
			return;

		// One shot (docs/sync-update 7.5 item 35, player 0.8.48): the device works
		// exactly once per placed instance. The first pulse fires after one interval
		// and the instance is marked; every later tick returns before the countdown
		// even restarts, so neutral units that wander by afterwards are not
		// re-attracted. Units already locked on keep attacking until the device or
		// they die, and selling and rebuilding the device buys a fresh charge (new
		// UniqueID, new charge).
		auto const pExt = TechnoExt::ExtMap.Find(pTechno);
		if (!pExt || pExt->A87_State.LureFired)
			return;

		const int interval = std::max(1, pTypeExt->A87_NeutralLureInterval.Get());
		int& timer = pExt->A87_State.LureTicks;
		++timer;

		if (timer < interval)
			return;

		timer = 0;
		pExt->A87_State.LureFired = true;

		const auto sourceCell = CellClass::Coord2Cell(pTechno->GetCoords());
		int issued = 0;

		for (auto const pTarget : TechnoClass::Array)
		{
			if (!pTarget || pTarget == pTechno)
				continue;

			if (!IsLiveOnMap(pTarget) || pTarget->Transporter)
				continue;

			if (!IsNeutralOwner(pTarget->Owner) || !IsMobileFoot(pTarget))
				continue;

			auto const pTargetType = pTarget->GetTechnoType();
			if (!pTargetType || !HasA87Prefix(pTargetType->ID))
				continue;

			// Already locked on: leave that run alone. Re-issuing the order every
			// interval would otherwise keep resetting the firing cycle of units that
			// had already arrived and were shooting.
			if (pTarget->Target == pTechno)
				continue;

			pTarget->SetTarget(pTechno);
			pTarget->QueueMission(Mission::Attack, true);
			++issued;

#ifndef IS_RELEASE_VER
			const auto cell = CellClass::Coord2Cell(pTarget->GetCoords());
			AuditLog("[A87] neutrallure source=%s sourceId=%u cell=(%d,%d) "
				"lured=%s id=%u cell=(%d,%d)\n",
				pType->ID, pTechno->UniqueID, sourceCell.X, sourceCell.Y,
				pTargetType->ID, pTarget->UniqueID, cell.X, cell.Y);
#endif
		}

#ifndef IS_RELEASE_VER
		AuditLog("[A87] neutrallure pulse source=%s sourceId=%u cell=(%d,%d) issued=%d\n",
			pType->ID, pTechno->UniqueID, sourceCell.X, sourceCell.Y, issued);
#endif
	}


	// docs/sync-update 7.5 item 36 (player 2026-10-18, 0.8.51). The rule player asked for -
	// a session ends once a side has no buildings left, and a mobile base counts as a
	// building because it can still deploy - is exactly the engine's own "Short Game"
	// option. rulesmd ships ShortGame=yes under [MultiplayerDialogSettings], but that
	// only seeds the options dialog; the value the engine consults during a match is
	// the live checkbox Unsorted::ShortGame, and the shipped session had it off, which
	// is the real reason sessions outlived the fight.
	//
	// 0.8.48 answered that with a 90-frame scan that called HouseClass::Lose on any
	// hostile house reading zero buildings. A scan cannot tell a beaten side from a
	// house that simply has no base at that instant - an unused session slot, or a base
	// caught between buildings - and the 0.8.50 playtest ended matches with both sides
	// still standing: the audit trail shows it losing country houses (Germans,
	// Confederation, ...) that never fight in the session at all.
	//
	// The engine's own elimination is event-driven: a house is eliminated at the moment
	// its last building is destroyed, so it cannot misfire from polling, and it already
	// exempts a side that can still redeploy a mobile base (player's second rule). Nothing
	// here re-judges that. The pulse only pins the checkbox on so the engine's own pass
	// runs; every defeat - and the score, EVA and "you are defeated" pipeline behind it -
	// stays the engine's.
	void EnsureShortGameTick()
	{
		if (Unsorted::ShortGame)
			return;

		Unsorted::ShortGame = 1;

#ifndef IS_RELEASE_VER
		AuditLog("[A87] shortgame forced on (session checkbox was off)\n");
#endif
	}


	// docs/sync-update section 1 / 7.5 item 21 (player's 2026-10-13 playtest, items 1, 2
	// and 4). Whether a house goes hunting on its own is decided by that house's
	// MultiplayPassive flag, and the Neutral house carries it - so our units never pick
	// a neutral card, and a neutral card that does pick something picks one of our
	// buildings, which it can never damage. The acquisition hook this repository owns
	// (TechnoClass_EvaluateObject_MapZone) is veto-only: returning AllowedObject there
	// releases nothing, and it was measured to run zero times across three fixtures. So
	// this pulse does not try to rewrite the engine's hostility rules; once per interval
	// it issues the same pair of commands a player's click issues. The price is a
	// reaction delay of exactly one interval.
	void NeutralHostilityTick(TechnoClass* pTechno)
	{
		if (!pTechno || !pTechno->Owner)
			return;

		auto const pType = pTechno->GetTechnoType();
		if (!pType)
			return;

		auto const pTypeExt = TechnoTypeExt::ExtMap.Find(pType);
		if (!pTypeExt || !pTypeExt->A87_NeutralHostilityEnabled.Get())
			return;

		auto const pExt = TechnoExt::ExtMap.Find(pTechno);
		if (!pExt)
			return;
		int& timer = pExt->A87_State.HostilityTicks;
		if (!IsLiveOnMap(pTechno))
		{
			timer = 0;
			return;
		}

		const int interval = std::max(1, pTypeExt->A87_NeutralHostilityInterval.Get());
		++timer;

		if (timer < interval)
			return;

		timer = 0;

		// Reach defaults to whichever of the unit's own gun and eyes carries further.
		// WeaponTypeClass::Range is stored in leptons while TechnoTypeClass::Sight is a
		// cell count, which is how Phobos itself treats both everywhere else.
		const int weaponLeptons = PrimaryRange(pTechno);
		int reach = pTypeExt->A87_NeutralHostilityRange.Get();

		if (reach <= 0)
		{
			reach = std::max(weaponLeptons / Unsorted::LeptonsPerCell, pType->Sight);
		}

		if (IsNeutralOwner(pTechno->Owner))
		{
			// Item 1, the neutral side: a card parked in front of an A87 building it can
			// never hurt. Clearing Target is what the engine itself does when a target
			// dies; LastTarget goes too, because that is the field which would otherwise
			// pull the card straight back onto the same building. Then it is pointed at
			// the nearest thing it can actually damage - the user's complaint was that it
			// ignores the real enemies standing next to it. A gunless card simply has
			// nothing to send, and the signal device stays exempt through the predicate
			// the veto already uses, so item 4's lure is not cleared away.
			auto const pLocked = abstract_cast<TechnoClass*>(pTechno->Target);

			if (!IsNeutralA87ForbiddenBuildingTarget(pTechno, pLocked))
				return;

			pTechno->SetTarget(nullptr);
			pTechno->LastTarget = nullptr;

			auto const pPrey = weaponLeptons > 0 ? NearestPrey(pTechno, reach, AcceptHarmableEnemy) : nullptr;

			if (pPrey)
			{
				pTechno->SetTarget(pPrey);
				pTechno->QueueMission(Mission::Attack, true);
			}

#ifndef IS_RELEASE_VER
			LogNeutralHostility(
				pPrey ? "drop-and-retarget" : "drop",
				pType, pTechno, pLocked, pPrey, reach, weaponLeptons);
#endif
			return;
		}

		// No primary weapon means there is nothing to order it to fire, which is what keeps
		// the ore refinery, the power plant and the wall out of the sweep.
		if (weaponLeptons <= 0)
			return;

		// Item 4, and the defect 0.8.37 left open. A unit that already carries a target is
		// normally left alone - this pulse fills idle gaps, it does not take over a fight, a
		// capture or a harvest that is already running. The exception is a target this firer
		// can never legally affect: the A8 admin chaining at a vanilla rifleman it cannot
		// subvert burns ammo, shows the player a psychic beam that does nothing, and because
		// a building holds a target indefinitely it is also why the tower never reached the
		// neutral A87 card standing next to it. Dropping the impossible lock is what lets the
		// sweep below pick a target the weapon can actually use. The test is the same
		// A87.MindControlA87Only predicate the link site already applies, so only the admin
		// tower is ever affected.
		auto const pHeld = abstract_cast<TechnoClass*>(pTechno->Target);
		const bool impossible = pHeld && IsMindControlTargetDenied(pTechno, pHeld);

		if (!impossible && pTechno->Target)
			return;

		// 0.8.40 (docs/sync-update 7.5 item 24, player): the order that used to follow here is
		// commented out rather than deleted - all that is left of this branch is clearing an
		// impossible lock. Two measurements made it redundant: a sniper converted a blue card
		// ten cells away in a run that logged no pulse line at all, and in the 0.8.39
		// exemption fixture the admin's own weapon linked a neutral unit six cells away
		// before the pulse's first interval came round. The engine does this by itself, so
		// the pulse was only filling a gap that turns out not to be there.
		//
		//	auto const pPrey = NearestPrey(pTechno, reach, AcceptNeutralA87Unit);
		//	pTechno->SetTarget(pPrey);
		//	pTechno->QueueMission(Mission::Attack, true);
		//
		// The neutral side above is a different direction - it stops cards attacking our
		// buildings - and stays.
		if (impossible)
		{
			pTechno->SetTarget(nullptr);
			pTechno->LastTarget = nullptr;

#ifndef IS_RELEASE_VER
			LogNeutralHostility("drop-illegal", pType, pTechno, pHeld, nullptr, reach, weaponLeptons);
#endif
		}
	}

	bool InAdminConvertList(const ValueableVector<TechnoTypeClass*>& types, TechnoTypeClass* pType)
	{
		return pType && std::any_of(types.begin(), types.end(),
			[pType](TechnoTypeClass* pCandidate) { return pCandidate == pType; });
	}

	// Keep the nearest-first sweep, including for transports and factories.
	struct AdminConvertCandidate
	{
		TechnoClass* Object;
		int64_t Squared;
	};

	void RunAdminConvert(TechnoClass* pTower, TechnoTypeExt::ExtData* pTowerTypeExt,
		TechnoTypeClass* pTowerType)
	{
		// Reach. The rules pin it; when they do not, the fallback is what this building can
		// see. It used to fall back to the tower's own gun, which no longer exists since
		// 0.8.40 removed the mind-control weapon (docs/sync-update 7.5 item 25).
		int range = pTowerTypeExt->A87_AdminOnBuildRange.Get();
		if (range <= 0)
			range = pTower->GetTechnoType()->Sight;

		auto const& types = pTowerTypeExt->A87_AdminOnBuildTypes;
		if (range <= 0 || types.empty())
		{
#ifndef IS_RELEASE_VER
			AuditLog("[A87] adminconvert aborted tower=%s towerId=%u range=%d typesEmpty=%d\n",
				pTowerType->ID, pTower->UniqueID, range, types.empty() ? 1 : 0);
#endif
			return;
		}

		const auto sourceCell = CellClass::Coord2Cell(pTower->GetCoords());
		const int64_t rangeSquared = static_cast<int64_t>(range) * range;

		std::vector<AdminConvertCandidate> candidates;
		for (auto const pCandidate : TechnoClass::Array)
		{
			if (!pCandidate || pCandidate == pTower)
				continue;

			if (!IsLiveOnMap(pCandidate) || pCandidate->Transporter)
				continue;

			// Only the neutral population, and only the listed types. Enemy-owned
			// A87 units are not this sweep's business.
			if (!IsNeutralOwner(pCandidate->Owner))
				continue;

			auto const pCandidateType = pCandidate->GetTechnoType();
			if (!InAdminConvertList(types, pCandidateType))
				continue;

			// Same predicate the link site uses, so a type that is only supposed to
			// subvert A87 objects can never be bypassed by this path either.
			if (IsMindControlTargetDenied(pTower, pCandidate))
				continue;

			const auto cell = CellClass::Coord2Cell(pCandidate->GetCoords());
			const int64_t dx = static_cast<int64_t>(cell.X) - sourceCell.X;
			const int64_t dy = static_cast<int64_t>(cell.Y) - sourceCell.Y;
			const int64_t squared = dx * dx + dy * dy;

			if (squared > rangeSquared)
				continue;

			candidates.push_back(AdminConvertCandidate { pCandidate, squared });
		}

		std::sort(candidates.begin(), candidates.end(),
			[](const AdminConvertCandidate& left, const AdminConvertCandidate& right)
			{
				return left.Squared < right.Squared;
			});

		int converted = 0;

		for (auto const& candidate : candidates)
		{
			auto const pCard = candidate.Object;
			// An earlier ownership change may already have transferred dependent units.
			if (!IsLiveOnMap(pCard) || pCard->Transporter || !IsNeutralOwner(pCard->Owner))
				continue;

			// A plain ownership change, not a mind-control link (docs/sync-update 7.5 item
			// 25). The card keeps its body, its health and its rank, it is ours for good,
			// and there is no link count to run out of - the ceiling the weapon's Damage
			// used to impose is gone with the weapon.
			//
			// Clearing the target pair is the one thing the link path did not need: a link
			// is re-aimed by the engine, but a card that has simply changed sides would keep
			// firing at whatever it picked while it was still neutral - which, for the case
			// this exists for, is our own buildings.
			pCard->SetTarget(nullptr);
			pCard->LastTarget = nullptr;

			const bool ok = pCard->SetOwningHouse(pTower->Owner, true);

			if (ok)
				++converted;

#ifndef IS_RELEASE_VER
			auto const pTargetType = pCard->GetTechnoType();
			const auto cell = CellClass::Coord2Cell(pCard->GetCoords());
			AuditLog("[A87] adminconvert card=%s cardId=%u cardCell=(%d,%d) distance=%lld "
				"result=%s converted=%d of=%d\n",
				pTargetType && pTargetType->ID ? pTargetType->ID : "n/a",
				pCard->UniqueID, cell.X, cell.Y,
				static_cast<long long>(candidate.Squared),
				ok ? "converted" : "refused", converted,
				static_cast<int>(candidates.size()));
#endif
		}

#ifndef IS_RELEASE_VER
		AuditLog("[A87] adminconvert sweep tower=%s towerId=%u range=%d candidates=%d "
			"converted=%d\n",
			pTowerType->ID, pTower->UniqueID, range,
			static_cast<int>(candidates.size()), converted);
#endif
	}

	void OnAdminPlaced(BuildingClass* pBuilding)
	{
		if (!pBuilding || !pBuilding->Owner)
			return;

		auto const pType = pBuilding->GetTechnoType();
		if (!pType)
			return;

		auto const pTypeExt = TechnoTypeExt::ExtMap.Find(pType);
		if (!pTypeExt || !pTypeExt->A87_AdminOnBuildEnabled.Get())
			return;

		auto const pExt = TechnoExt::ExtMap.Find(pBuilding);
		if (!pExt || pExt->A87_State.AdminDone || pExt->A87_State.AdminDue >= 0)
			return;

		const int delay = std::max(1, pTypeExt->A87_AdminOnBuildDelay.Get());
		const int due = Unsorted::CurrentFrame + delay;
		pExt->A87_State.AdminDue = due;

#ifndef IS_RELEASE_VER
		AuditLog("[A87] adminconvert scheduled tower=%s towerId=%u dueFrame=%d delay=%d\n",
			pType->ID, pBuilding->UniqueID, due, delay);
#endif
	}

	void AdminConvertTick(TechnoClass* pTechno)
	{
		if (!pTechno || !pTechno->Owner)
			return;

		auto const pType = pTechno->GetTechnoType();
		if (!pType)
			return;

		auto const pTypeExt = TechnoTypeExt::ExtMap.Find(pType);
		if (!pTypeExt || !pTypeExt->A87_AdminOnBuildEnabled.Get())
			return;

		auto const pExt = TechnoExt::ExtMap.Find(pTechno);
		if (!pExt || !IsLiveOnMap(pTechno))
			return;
		auto& state = pExt->A87_State;
		if (state.AdminDone || state.AdminDue < 0 || Unsorted::CurrentFrame < state.AdminDue)
			return;

		state.AdminDue = -1;
		state.AdminDone = true;

		RunAdminConvert(pTechno, pTypeExt, pType);
	}

	void ResonanceTick(TechnoClass* pTechno)
	{
		if (!pTechno || !pTechno->Owner)
			return;

		auto const pType = pTechno->GetTechnoType();
		if (!pType)
			return;

		auto const pTypeExt = TechnoTypeExt::ExtMap.Find(pType);
		if (!pTypeExt || !pTypeExt->A87_ResonanceEnabled.Get())
			return;

		if (!IsLiveOnMap(pTechno))
			return;

		const int interval = std::max(1, pTypeExt->A87_ResonanceInterval.Get());
		auto const pExt = TechnoExt::ExtMap.Find(pTechno);
		if (!pExt)
			return;
		int& timer = pExt->A87_State.ResonanceTicks;
		++timer;

		if (timer < interval)
			return;

		timer = 0;

		// "In range" means the building's own reach unless the rules say otherwise.
		int range = pTypeExt->A87_ResonanceRange.Get();
		if (range <= 0)
			range = PrimaryRange(pTechno) / Unsorted::LeptonsPerCell;

		if (range <= 0)
			return;

		const auto sourceCell = CellClass::Coord2Cell(pTechno->GetCoords());
		const int64_t rangeSquared = static_cast<int64_t>(range) * range;

		// Measured first, written second: the average has to describe the group as it
		// stood when the pulse fired, not a group that is already half rewritten.
		struct Member
		{
			TechnoClass* Object;
			double Base;
			double Factor;
		};

		std::vector<Member> members;
		double total = 0.0;

		for (auto const pCandidate : TechnoClass::Array)
		{
			if (!pCandidate || pCandidate == pTechno)
				continue;

			if (!IsLiveOnMap(pCandidate) || pCandidate->Transporter)
				continue;

			// Own units only, exactly as the design says. Allied houses are not ours.
			if (!pCandidate->Owner || pCandidate->Owner != pTechno->Owner)
				continue;

			if (!IsMobileFoot(pCandidate))
				continue;

			// No gun means no attack power to share, so the unit sits the pulse out
			// instead of being handed a meaningless multiplier.
			const int damage = PrimaryDamage(pCandidate);
			if (damage <= 0)
				continue;

			const auto cell = CellClass::Coord2Cell(pCandidate->GetCoords());
			const int64_t dx = static_cast<int64_t>(cell.X) - sourceCell.X;
			const int64_t dy = static_cast<int64_t>(cell.Y) - sourceCell.Y;
			if (dx * dx + dy * dy > rangeSquared)
				continue;

			const double factor = TechnoExt::GetCurrentFirepowerMultiplier(pCandidate);
			members.push_back(Member { pCandidate, static_cast<double>(damage), factor });
			total += static_cast<double>(damage) * factor;
		}

		// One unit has nothing to average against, and zero would divide by zero.
		if (members.size() < 2)
			return;

		const double average = total / static_cast<double>(members.size());
		int changed = 0;

		for (auto const& member : members)
		{
			double& multiplier = member.Object->FirepowerMultiplier;

			// GetCurrentFirepowerMultiplier already folded the current multiplier in.
			// Dividing it back out leaves the veteran bonus and any attach-effect
			// multiplier, which must survive the pulse rather than be overwritten.
			const double residue = (multiplier > 0.0) ? member.Factor / multiplier : 1.0;
			const double divisor = member.Base * residue;

			if (divisor <= 0.0)
				continue;

			const double before = multiplier;
			multiplier = std::clamp(average / divisor, MinResonanceMultiplier, MaxResonanceMultiplier);
			member.Object->Mark(MarkType::Change);
			++changed;

#ifndef IS_RELEASE_VER
			AuditLog("[A87] resonance apply source=%s sourceId=%u unit=%s id=%u "
				"base=%.0f mult=%.4f->%.4f effective=%.2f->%.2f\n",
				pType->ID, pTechno->UniqueID, member.Object->GetTechnoType()->ID,
				member.Object->UniqueID, member.Base, before, multiplier,
				member.Base * member.Factor, member.Base * multiplier * residue);
#endif
		}

#ifndef IS_RELEASE_VER
		AuditLog("[A87] resonance pulse source=%s sourceId=%u cell=(%d,%d) range=%d "
			"members=%d changed=%d average=%.2f\n",
			pType->ID, pTechno->UniqueID, sourceCell.X, sourceCell.Y, range,
			static_cast<int>(members.size()), changed, average);
#endif
	}

	// OverlayData travels with the crate, including after the studio dies or a
	// save is reloaded. Never use a cell coordinate alone to classify a pickup.
	constexpr unsigned char StudioCrate = 0xA8;
	constexpr Powerup StudioReward(int roll)
	{
		return roll < 7 ? Powerup::Unit : (roll < 9 ? Powerup::Money : Powerup::Veteran);
	}
	static_assert(StudioReward(0) == Powerup::Unit && StudioReward(6) == Powerup::Unit
		&& StudioReward(7) == Powerup::Money && StudioReward(8) == Powerup::Money
		&& StudioReward(9) == Powerup::Veteran);

	bool RollStudioCrate(CellClass* cell)
	{
		if (cell->OverlayData != StudioCrate)
			return false;

		auto& rng = ScenarioClass::Instance->Random;
		const auto center = cell->MapCoords;
		const auto reward = StudioReward(rng.RandomRanged(0, 9));
		if (reward != Powerup::Unit)
		{
			// Let GoodieCheck apply the original Money/Veteran rules and effects.
			cell->OverlayData = static_cast<unsigned char>(reward);
#ifndef IS_RELEASE_VER
			AuditLog("[A87] studio reward cell=(%d,%d) %s\n", center.X, center.Y,
				reward == Powerup::Veteran ? "veteran" : "money");
#endif
			return false;
		}

		// Unit is a branch marker only. Never give the collector a stock vehicle.
		cell->OverlayData = static_cast<unsigned char>(Powerup::Money);
		auto const owner = HouseClass::FindNeutral();

		// Shuffle without replacement. The first type with a legal nearby
		// destination is uniform among eligible types, not among free tiles.
		std::vector<TechnoTypeClass*> pool;
		for (auto type : TechnoTypeClass::Array)
		{
			if (type && HasA87Prefix(type->ID) && (type->WhatAmI() == AbstractType::InfantryType
				|| type->WhatAmI() == AbstractType::UnitType))
				pool.push_back(type);
		}
		while (owner && !owner->Defeated && !pool.empty())
		{
			const int pick = rng.RandomRanged(0, static_cast<int>(pool.size()) - 1);
			auto const type = pool[pick];
			pool[pick] = pool.back();
			pool.pop_back();
			for (int r = 1; r <= 4; ++r)
			for (int dy = -r; dy <= r; ++dy)
			for (int dx = -r; dx <= r; ++dx)
			{
				if (abs(dx) != r && abs(dy) != r)
					continue;
				CellStruct dest { static_cast<short>(center.X + dx), static_cast<short>(center.Y + dy) };
				auto const target = MapClass::Instance.TryGetCellAt(dest);
				if (!target || !MapClass::Instance.IsWithinUsableArea(target, true)
					|| target->GetContent() || CellHasCrate(dest) || target->ContainsBridge()
					|| !target->IsClearToMove(type->SpeedType, false, false, -1, type->MovementZone, -1, false))
					continue;
				auto const spawned = TechnoTypeExt::CreateUnit(type, target->GetCoords(), DirType::North,
					nullptr, owner, nullptr, owner, nullptr, -1, true, true, false, Mission::Guard, nullptr);
				if (!spawned)
					break;
#ifndef IS_RELEASE_VER
				AuditLog("[A87] studio reward cell=(%d,%d) neutral=%s at=(%d,%d)\n",
					center.X, center.Y, type->ID, dest.X, dest.Y);
#endif
				return true;
			}
		}
#ifndef IS_RELEASE_VER
		AuditLog("[A87] studio reward cell=(%d,%d) money fallback\n", center.X, center.Y);
#endif
		return false;
	}

	void CrateSpawnerTick(TechnoClass* pTechno)
	{
		if (!pTechno || !pTechno->Owner)
			return;

		auto const pType = pTechno->GetTechnoType();
		if (!pType)
			return;

		auto const pTypeExt = TechnoTypeExt::ExtMap.Find(pType);
		if (!pTypeExt || !pTypeExt->A87_CrateSpawnerEnabled.Get())
			return;

		auto const pExt = TechnoExt::ExtMap.Find(pTechno);
		if (!pExt || !IsLiveOnMap(pTechno))
			return;

		const bool studio = !_stricmp(pType->ID, "A87CARTOON");
		const int interval = std::max(1, pTypeExt->A87_CrateSpawnerInterval.Get());
		int& timer = pExt->A87_State.CrateTicks;
		++timer;

		if (timer < interval)
			return;

		timer = 0;

		const int range = std::max(1, pTypeExt->A87_CrateSpawnerRange.Get());
		int kind = pTypeExt->A87_CrateSpawnerKind.Get();
		if (kind < 0 || kind > 18)
		{
			// The engine's Powerup enum spans 0..18 (Money..Pod); anything outside
			// would hand the crate code an undefined flavour.
			kind = DefaultCrateSpawnerKind;
		}

		const auto sourceCell = CellClass::Coord2Cell(pTechno->GetCoords());

		// docs/sync-update 7.5 item 32 (player, 0.8.52): only MaxLive of this building's
		// own crates may sit uncollected at once. Prune every recorded cell whose crate
		// overlay is gone (somebody picked that crate up), then stop spawning while the
		// pool is full. Without the cap a long-lived cartoonist fills the map up to the
		// engine's CrateMaximum and then burns every pulse on a doomed placement.
		const int maxLive = std::max(1, pTypeExt->A87_CrateSpawnerMaxLive.Get());
		auto& live = pExt->A87_State.LiveCrates;
		live.erase(std::remove_if(live.begin(), live.end(),
			[studio](const CellStruct& cell) { return !CellHasCrate(cell)
				|| (studio && MapClass::Instance.TryGetCellAt(cell)->OverlayData != StudioCrate); }), live.end());

		if (static_cast<int>(live.size()) >= maxLive)
		{
#ifndef IS_RELEASE_VER
			AuditLog("[A87] crate capped building=%s id=%u live=%d max=%d center=(%d,%d)\n",
				pType->ID, pTechno->UniqueID, static_cast<int>(live.size()), maxLive,
				sourceCell.X, sourceCell.Y);
#endif
			return;
		}

		// Random candidates inside a square of the configured radius; the engine's
		// own crate placement does the rest and reports whether it landed. A
		// candidate that is off the map or holds a building is skipped, and if every
		// candidate fails the pulse is skipped entirely - the next cadence tries
		// again rather than stacking a crate somewhere illegal.
		for (int attempt = 0; attempt < 16; ++attempt)
		{
			const int dx = ScenarioClass::Instance->Random.RandomRanged(-range, range);
			const int dy = ScenarioClass::Instance->Random.RandomRanged(-range, range);
			const CellStruct candidate {
				static_cast<short>(sourceCell.X + dx),
				static_cast<short>(sourceCell.Y + dy)
			};

			auto const pCell = MapClass::Instance.TryGetCellAt(candidate);
			if (!pCell || pCell->GetBuilding())
				continue;

			// PlacePowerupCrate may relocate. Tag only the newly occupied
			// engine slot, not a pre-existing crate at the requested cell.
			auto& slots = MapClass::Instance.Crates;
			CellStruct before[256];
			for (int i = 0; i < 256; ++i)
				before[i] = slots[i].Location;
			if (MapClass::Instance.PlacePowerupCrate(candidate, static_cast<Powerup>(kind)))
			{
				auto actual = candidate;
				for (int i = 0; i < 256; ++i)
					if (before[i] != slots[i].Location)
					{
						actual = slots[i].Location;
						break;
					}
				if (!CellHasCrate(actual))
					return;
				if (studio)
					MapClass::Instance.TryGetCellAt(actual)->OverlayData = StudioCrate;
				live.push_back(actual);

#ifndef IS_RELEASE_VER
				AuditLog("[A87] crate spawn building=%s id=%u cell=(%d,%d) kind=%d "
					"attempt=%d\n",
					pType->ID, pTechno->UniqueID, actual.X, actual.Y, kind,
					attempt + 1);
#endif
				return;
			}
		}

#ifndef IS_RELEASE_VER
		AuditLog("[A87] crate spawn failed building=%s id=%u center=(%d,%d) range=%d "
			"kind=%d\n",
			pType->ID, pTechno->UniqueID, sourceCell.X, sourceCell.Y, range, kind);
#endif
	}

	bool OnRedDotBombDetonated(BulletClass* pBullet, const CoordStruct& detonationCoords)
	{
		if (!pBullet || !pBullet->WH)
			return false;

		// The carrier warhead is the whole discriminator. It exists on nothing else in
		// the mod, whereas the descending nuke's [NukePayload] weapon is shared with
		// the real Soviet nuke and must keep working untouched.
		if (_strcmpi(pBullet->WH->ID, "A87RedDotMaker") != 0)
			return false;

		// The carrier detonates at altitude, so the burst and the summon both belong
		// at the cell the player picked, not where the bullet ran out of climb.
		const CoordStruct target = pBullet->Target ? pBullet->Target->GetCoords() : detonationCoords;
		const auto targetCell = CellClass::Coord2Cell(target);

		auto const pSourceTechno = pBullet->Owner;
		auto const pSourceHouse = pSourceTechno ? pSourceTechno->Owner : nullptr;

		// Visual only. A87RedDotBlast lists the mushroom cloud the shipped [NUKE]
		// warhead uses, but its Verses and spread are zero, so a zero-damage
		// detonation still looks like a nuke and cannot hurt anything.
		if (auto const pBlast = WarheadTypeClass::Find("A87RedDotBlast"))
		{
			WarheadTypeExt::DetonateAt(pBlast, target, pSourceTechno, 0, pSourceHouse);
		}

		// The summon: every neutral A87 unit on the map is pointed at the cell and
		// told to hunt once it gets there, which is the behaviour the user asked for.
		auto const pTargetCell = MapClass::Instance.TryGetCellAt(target);
		int summoned = 0;

		if (pTargetCell)
		{
			for (auto const pTechno : TechnoClass::Array)
			{
				if (!pTechno || !IsLiveOnMap(pTechno) || pTechno->Transporter)
					continue;

				if (!IsNeutralOwner(pTechno->Owner) || !IsMobileFoot(pTechno))
					continue;

				auto const pTechnoType = pTechno->GetTechnoType();
				if (!pTechnoType || !HasA87Prefix(pTechnoType->ID))
					continue;

				pTechno->SetDestination(pTargetCell, true);
				pTechno->QueueMission(Mission::Hunt, true);
				++summoned;

#ifndef IS_RELEASE_VER
				const auto cell = CellClass::Coord2Cell(pTechno->GetCoords());
				AuditLog("[A87] reddotbomb summon=%s id=%u from=(%d,%d) to=(%d,%d)\n",
					pTechnoType->ID, pTechno->UniqueID, cell.X, cell.Y,
					targetCell.X, targetCell.Y);
#endif
			}
		}

#ifndef IS_RELEASE_VER
		AuditLog("[A87] reddotbomb detonate cell=(%d,%d) sourceId=%u summoned=%d\n",
			targetCell.X, targetCell.Y,
			pSourceTechno ? pSourceTechno->UniqueID : 0u, summoned);
#endif

		return true;
	}
}

// BulletClass::Detonate(const CoordStruct&) is where every bullet hands its warhead
// and its coordinates over, so it is the single funnel that can tell the red-dot
// carrier apart without touching the real nuke. The coordinate argument sits at
// [ESP+0x4] because the hook runs before the prologue.
//
// The hook size has to cover whole instructions. The entry is
//   55        push ebp
//   8B EC     mov ebp, esp
//   83 E4 F8  and esp, 0xFFFFFFF8
// so six bytes is the first boundary that does not slice "and esp, -8" in half --
// a five-byte hook would consume "83 E4" and leave the "F8" behind as a stray CLC.
// Phobos hooks the same function at 0x4690C1 (size 0x8) and 0x4690D4 (size 0x6) for
// the same reason. BulletClass::Detonate has seven direct callers in gamemd.exe and is
// the common funnel for every projectile, so a mis-sized hook corrupts all of them.
DEFINE_HOOK(0x4690B0, BulletClass_Detonate_A87RedDotBomb, 0x6)
{
	GET(BulletClass*, pThis, ECX);
	GET_STACK(CoordStruct*, pCoords, 0x4);

	if (pThis && pCoords)
		A87::OnRedDotBombDetonated(pThis, *pCoords);

	return 0;
}

// Only after the engine's pickup eligibility checks. Money and Veteran use vanilla
// processing. Successful unit rolls share the original crate removal code.
DEFINE_HOOK(0x481AC8, CellClass_GoodieCheck_A87Studio, 0x6)
{
	GET(CellClass*, cell, ESI);
	if (!A87::RollStudioCrate(cell))
		return 0;
	R->EBX(A87::StudioCrate);
	return 0x481D86;
}

// EBX survives removal and random crate replenishment. Stop before the
// first indexed reward lookup; no cash, second unit or stock powerup FX.
DEFINE_HOOK(0x481DC3, CellClass_GoodieCheck_A87StudioDone, 0x7)
{
	return R->EBX() == A87::StudioCrate ? 0x483389 : 0;
}

