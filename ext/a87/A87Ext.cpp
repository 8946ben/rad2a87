#include <Ext/A87/A87Ext.h>
#include <Ext/A87/A87Grouping.h>
#include <Ext/A87/A87Mechanics.h>
#include <Ext/A87/A87Mining.h>
#include <Ext/A87/A87Reinforcements.h>

#include <BuildingClass.h>
#include <FootClass.h>
#include <HouseClass.h>
#include <InfantryClass.h>
#include <Memory.h>
#include <SlaveManagerClass.h>
#include <TechnoClass.h>
#include <UnitTypeClass.h>
#include <UnitClass.h>

#include <Helpers/Macro.h>

#include <Ext/BuildingType/Body.h>
#include <Ext/Scenario/Body.h>
#include <Ext/Techno/Body.h>
#include <Ext/TechnoType/Body.h>

#include <Utilities/Debug.h>
#include <Utilities/Stream.h>

#include <algorithm>
#include <cmath>
#include <cstdarg>
#include <cstdio>
#include <string>

extern "C" __declspec(dllexport) const char* A87_ExtensionTag()
{
	return "A87-EXT-0.8.57";
}

namespace A87
{
	namespace
	{
		// The Fanchuan swaps on every third shot, independent of its target.
		constexpr int SwapAttacksPerSwap = 3;
	}

	// Advances the firing unit's shot counter. Returns true only on the shot that should
	// attempt the swap, so every other caller sees the old behaviour.
	bool AdvanceSwapCadence(TechnoClass* pSource)
	{
		if (!pSource)
			return false;

		auto const pExt = TechnoExt::ExtMap.Find(pSource);
		if (!pExt)
			return false;
		int& count = pExt->A87_State.SwapShots;
		++count;

#ifndef IS_RELEASE_VER
		{
			// The cell identifies which authored copy is firing, which the id alone cannot.
			const auto cell = CellClass::Coord2Cell(pSource->GetCoords());
			AuditLog("[A87] swap cadence sourceId=%u shot=%d/%d cell=(%d,%d)\n",
				pSource->UniqueID, count, SwapAttacksPerSwap, cell.X, cell.Y);
		}
#endif

		if (count < SwapAttacksPerSwap)
			return false;

		count = 0;
		return true;
	}

	bool GroupMemberRecord::Load(PhobosStreamReader& stream, bool registerForChange)
	{
		return stream
			.Process(this->ObjectId, registerForChange)
			.Process(this->MemberValue, registerForChange)
			.Process(this->ObjectKind, registerForChange)
			.Process(this->TypeArrayIndex, registerForChange)
			.Success();
	}

	bool GroupMemberRecord::Save(PhobosStreamWriter& stream) const
	{
		return stream
			.Process(this->ObjectId)
			.Process(this->MemberValue)
			.Process(this->ObjectKind)
			.Process(this->TypeArrayIndex)
			.Success();
	}

	bool GroupRecord::Load(PhobosStreamReader& stream, bool registerForChange)
	{
		return stream
			.Process(this->GroupId, registerForChange)
			.Process(this->FormationId, registerForChange)
			.Process(this->OriginStatueId, registerForChange)
			.Process(this->HouseIndex, registerForChange)
			.Process(this->TotalValue, registerForChange)
			.Process(this->Members, registerForChange)
			.Success();
	}

	bool GroupRecord::Save(PhobosStreamWriter& stream) const
	{
		return stream
			.Process(this->GroupId)
			.Process(this->FormationId)
			.Process(this->OriginStatueId)
			.Process(this->HouseIndex)
			.Process(this->TotalValue)
			.Process(this->Members)
			.Success();
	}

	namespace
	{
		Reinforcements::RankTier RankOf(TechnoClass* pTechno)
		{
			if (pTechno && pTechno->Veterancy.IsElite())
				return Reinforcements::RankTier::Elite;

			if (pTechno && pTechno->Veterancy.IsVeteran())
				return Reinforcements::RankTier::Veteran;

			return Reinforcements::RankTier::Rookie;
		}

		Reinforcements::RankedCounts MakeRankedCounts(
			const ValueableVector<int>& rookie,
			const ValueableVector<int>& veteran,
			const ValueableVector<int>& elite)
		{
			return {
				{ rookie.begin(), rookie.end() },
				{ veteran.begin(), veteran.end() },
				{ elite.begin(), elite.end() }
			};
		}

		// Spreads a batch of spawned units across neighbouring cells instead of dropping
		// the whole group onto the victim's own cell (docs/30 section 4.4, high-risk 7).
		// TechnoTypeExt::CreateUnit still re-checks passability, so an illegal candidate
		// is relocated rather than rejected.
		CoordStruct SpawnOffsetFor(int index)
		{
			static constexpr int Directions[][2] = {
				{ 0, 0 }, { 1, 0 }, { -1, 0 }, { 0, 1 }, { 0, -1 },
				{ 1, 1 }, { 1, -1 }, { -1, 1 }, { -1, -1 },
				{ 2, 0 }, { -2, 0 }, { 0, 2 }, { 0, -2 },
				{ 2, 1 }, { 2, -1 }, { -2, 1 }, { -2, -1 },
				{ 1, 2 }, { -1, 2 }, { 1, -2 }, { -1, -2 },
			};
			constexpr int DirectionCount = static_cast<int>(sizeof(Directions) / sizeof(Directions[0]));
			const int ring = index / DirectionCount + 1;
			const auto& direction = Directions[index % DirectionCount];

			return CoordStruct {
				direction[0] * Unsorted::LeptonsPerCell * ring,
				direction[1] * Unsorted::LeptonsPerCell * ring,
				0
			};
		}

		TechnoClass* CreateKillCardAtVictim(TechnoTypeClass* pType, CoordStruct location,
			HouseClass* pOwner, Mission mission)
		{
			// This one-card effect must not relocate off the dying victim's cell.
			// Use the same ScenarioInit placement mode as CreateUnit, but return null
			// after a failed Unlimbo instead of retaining a deleted object pointer.
			auto const pCell = MapClass::Instance.TryGetCellAt(location);
			if (!pCell || pType->WhatAmI() != AbstractType::InfantryType)
				return nullptr;
			auto const pCard = static_cast<FootClass*>(pType->CreateObject(pOwner));
			if (!pCard)
				return nullptr;
			pCard->OnBridge = pCell->ContainsBridge();
			location.Z = MapClass::Instance.GetCellFloorHeight(location)
				+ (pCard->OnBridge ? CellClass::BridgeHeight : 0);
			++Unsorted::ScenarioInit;
			const bool placed = pCard->Unlimbo(location, DirType::North);
			--Unsorted::ScenarioInit;
			if (!placed)
			{
				pCard->UnInit();
				return nullptr;
			}
			pCard->QueueMission(mission, false);
			return pCard;
		}

		void SpawnReinforcements(
			const ValueableVector<TechnoTypeClass*>& types,
			const Reinforcements::RankedCounts& rankedCounts,
			Reinforcements::RankTier rank,
			CoordStruct location,
			HouseClass* pOwner,
			TechnoClass* pInvoker,
			[[maybe_unused]] TechnoTypeClass* pVictimType,
			[[maybe_unused]] int victimId,
			bool aggressive, bool atVictimPosition = false, int cloneRank = -1)
		{
			if (!pOwner || types.empty())
				return;

			const auto counts = Reinforcements::CountsForRank(rankedCounts, rank, types.size());
			const auto mission = aggressive ? Mission::Hunt : Mission::Guard;
			std::vector<int> spawned(types.size(), 0);
			int spawnIndex = 0;

			for (std::size_t typeIndex = 0; typeIndex < types.size(); ++typeIndex)
			{
				auto const pType = types[typeIndex];
				if (!pType)
					continue;

				for (int i = 0; i < counts[typeIndex]; ++i)
				{
					const auto offset = SpawnOffsetFor(spawnIndex++);
					const CoordStruct spawnLocation {
						location.X + offset.X,
						location.Y + offset.Y,
						location.Z
					};

					auto const pSpawned = atVictimPosition
						? CreateKillCardAtVictim(pType, spawnLocation, pOwner, mission)
						: TechnoTypeExt::CreateUnit(
						pType,
						spawnLocation,
						DirType::North,
						nullptr,
						pOwner,
						pInvoker,
						pInvoker ? pInvoker->Owner : pOwner,
						nullptr,
						-1,
						true,
						true,
						false,
						mission,
						nullptr);

					if (pSpawned)
					{
						// The trigger rank selects quantities. Only a production centre
						// also specifies the new infantry's own veterancy.
						if (cloneRank >= 0)
						{
							pSpawned->Veterancy = VeterancyStruct(static_cast<double>(cloneRank));
							pSpawned->Mark(MarkType::Change);
#ifndef IS_RELEASE_VER
							const auto cell = CellClass::Coord2Cell(pSpawned->GetCoords());
							AuditLog("[A87] cloneplaced centerId=%d type=%s id=%u rank=%d owner=%s cell=(%d,%d)\n",
								victimId, pType->ID, pSpawned->UniqueID, static_cast<int>(RankOf(pSpawned)),
								pSpawned->Owner && pSpawned->Owner->Type ? pSpawned->Owner->Type->ID : "none",
								cell.X, cell.Y);
#endif
						}
						++spawned[typeIndex];

#ifndef IS_RELEASE_VER
						if (pInvoker && pInvoker->GetTechnoType()
							&& _strcmpi(pInvoker->GetTechnoType()->ID, "A87KUANG") == 0)
						{
							const auto origin = CellClass::Coord2Cell(location);
							const auto cell = CellClass::Coord2Cell(pSpawned->GetCoords());
							AuditLog("[A87] kuang spawn triggerId=%u victimId=%d rank=%d type=%s id=%u "
								"owner=%s origin=(%d,%d) cell=(%d,%d) exact=%d\n",
								pInvoker->UniqueID, victimId, static_cast<int>(rank), pType->ID,
								pSpawned->UniqueID, pOwner && pOwner->Type ? pOwner->Type->ID : "none",
								origin.X, origin.Y,
								cell.X, cell.Y, atVictimPosition ? 1 : 0);
						}
#endif

						if (aggressive)
							pSpawned->ForceMission(Mission::Hunt);
					}
				}
			}

#ifndef IS_RELEASE_VER
			// docs/30 section 4.4: the log must show the trigger, victim, rank, owner,
			// each requested count and each actually-created count, so duplicates or
			// failed creations cannot hide behind a correct-looking unit count.
			std::string detail;
			for (std::size_t typeIndex = 0; typeIndex < types.size(); ++typeIndex)
			{
				auto const pType = types[typeIndex];
				char entry[96];
				_snprintf_s(entry, _TRUNCATE, "%s:%d/%d",
					pType ? pType->ID : "null", spawned[typeIndex], counts[typeIndex]);

				if (!detail.empty())
					detail += " ";

				detail += entry;
			}

			AuditLog("[A87] reinforce trigger=%s triggerId=%d victim=%s victimId=%d rank=%d owner=%s %s\n",
				pInvoker && pInvoker->GetTechnoType() ? pInvoker->GetTechnoType()->ID : "none",
				pInvoker ? pInvoker->UniqueID : -1,
				pVictimType ? pVictimType->ID : "none",
				victimId,
				static_cast<int>(rank),
				pOwner->Type ? pOwner->Type->ID : "none",
				detail.c_str());
#endif
		}

		// Resolves a live factory/entrant pair into the pure rule input. Returns false when the
		// pair cannot be an A87 mining-factory overflow at all -- either object is gone, or the
		// factory type does not carry A87.MiningFactory.Enabled -- so every caller can bail out
		// and leave the vanilla enter/garrison path byte-for-byte intact.
		bool ResolveMiningEntryQuery(TechnoClass* pFactory, TechnoClass* pEntrant, Mining::MiningEntryQuery& query)
		{
			if (!pFactory || !pEntrant)
				return false;

			auto const pFactoryType = pFactory->GetTechnoType();
			if (!pFactoryType)
				return false;

			auto const pFactoryTypeExt = TechnoTypeExt::ExtMap.Find(pFactoryType);
			if (!pFactoryTypeExt || !pFactoryTypeExt->A87_MiningFactoryEnabled.Get())
				return false;

			auto const pEntrantType = pEntrant->GetTechnoType();
			auto const pSlaveManager = pFactory->SlaveManager;

			// Effective fortress occupants: a building garrisons through Occupants, a vehicle
			// transport through its cargo. Both are capped at FortressCapacity in rulesmd.ini.
			// These slots are only reached once the miner roster is full, because the pure
			// rule converts first and only then falls back to a normal garrison entry.
			const int fortressCount = pFactory->WhatAmI() == AbstractType::Building
				? pFactory->GetOccupantCount()
				: pFactory->Passengers.NumPassengers;

			query = Mining::MiningEntryQuery {
				/* FactoryEnabled     */ true,
				/* FactoryAlive       */ pFactory->IsAlive && pFactory->Health > 0 && !pFactory->InLimbo,
				/* SameOwner          */ pFactory->Owner && pEntrant->Owner == pFactory->Owner,
				/* EntrantMayGarrison */ pEntrant->WhatAmI() == AbstractType::Infantry,
				/* EntrantConvertible */ pEntrantType && TechnoTypeExt::ExtMap.Find(pEntrantType)->A87_MiningFactoryConvertible.Get(),
				/* HasSlaveManager    */ pSlaveManager != nullptr,
				/* FortressCount      */ fortressCount,
				/* FortressCapacity   */ pFactoryTypeExt->A87_MiningFactoryFortressCapacity.Get(),
				/* MinerCount         */ pSlaveManager ? pSlaveManager->SlaveCount : 0,
				/* MaxMiners          */ pFactoryTypeExt->A87_MiningFactoryMaxMiners.Get(),
			};

			return true;
		}

		std::vector<Grouping::Member> CollectCandidates(BuildingClass* pStatue,
			const BuildingTypeExt::ExtData* pTypeExt, int rangeOverride = -1)
		{
			// rangeOverride lets the group-free health share reuse this roster (same
			// eligibility, same squared-distance test) with its own radius; the
			// dormant placement clustering keeps reading the grouping key.
			const int range = std::max(0, rangeOverride >= 0
				? rangeOverride : pTypeExt->A87_GroupingRange.Get());
			const int64_t rangeSquared = static_cast<int64_t>(range) * range;
			const auto statueCoords = pStatue->GetMapCoords();
			std::vector<Grouping::Member> candidates;

			for (auto const pTechno : TechnoClass::Array)
			{
				if (!pTechno || pTechno == pStatue || !pTechno->IsAlive || pTechno->Health <= 0)
					continue;

				if (pTechno->InLimbo || pTechno->Transporter || pTechno->Owner != pStatue->Owner)
					continue;

				const auto whatAmI = pTechno->WhatAmI();
				if (whatAmI != AbstractType::Infantry && whatAmI != AbstractType::Unit)
					continue;

				auto const pTechnoType = pTechno->GetTechnoType();
				if (!pTechnoType || pTechnoType->JumpJet)
					continue;

				const auto pMemberExt = TechnoTypeExt::ExtMap.Find(pTechnoType);
				if (!pMemberExt)
					continue;

				const int value = pMemberExt->A87_MemberValue;
				if (value < MemberValueMin || value > MemberValueMax)
					continue;

				const auto coords = pTechno->GetMapCoords();
				const int64_t dx = static_cast<int64_t>(coords.X) - statueCoords.X;
				const int64_t dy = static_cast<int64_t>(coords.Y) - statueCoords.Y;
				if (dx * dx + dy * dy > rangeSquared)
					continue;

				candidates.push_back({ pTechno->UniqueID, coords.X, coords.Y, value, pTechno });
			}

			return candidates;
		}

		int64_t HealthPool(const std::vector<Grouping::Member>& members, bool maximum)
		{
			int64_t total = 0;
			for (auto const& member : members)
			{
				auto const pObject = member.Object;

				if (!pObject)
					continue;

				if (maximum)
				{
					auto const pType = pObject->GetTechnoType();

					if (!pType)
						continue;

					total += pType->Strength;
				}
				else
				{
					total += pObject->Health;
				}
			}

			return total;
		}

		// Members arrive as raw pointers collected earlier in the frame. On the periodic
		// path an engine system (a mining factory claiming an occupant, a deployment, a
		// transport, a death) can take ownership of one of them between the scan and
		// this write, so every pointer is re-validated before it is read or written.
		// Touching an unregistered object here is what turns a sharing pulse into a
		// crash, and the pulse is the one path that runs unattended for the rest of
		// the match.
		auto const stillUsable = [](Grouping::Member const& member)
		{
			auto const pObject = member.Object;

			if (!pObject || pObject->InLimbo || pObject->IsAlive == false)
				return false;

			if (pObject->Health <= 0)
				return false;

			return pObject->GetTechnoType() != nullptr;
		};

		void ApplyEqualRatioOnce(std::vector<Grouping::Member>& members)
		{
			std::vector<Grouping::HealthSample> samples;
			samples.reserve(members.size());
			for (auto const& member : members)
			{
				if (!stillUsable(member))
					return;

				samples.push_back({ member.ObjectId, member.Object->GetTechnoType()->Strength, member.Object->Health });
			}

			const auto health = Grouping::EqualizeHealth(samples);
			if (health.size() != members.size())
				return;

			for (size_t i = 0; i < members.size(); ++i)
			{
				// Re-check: EqualizeHealth does no engine work, but a caller may hand us
				// a member list that a hook re-entered in the meantime.
				if (!stillUsable(members[i]))
					continue;

				members[i].Object->Health = health[i];
			}
		}

		void RemoveRegisteredMember(uint32_t objectId)
		{
			auto const pScenarioExt = ScenarioExt::Global();
			if (!pScenarioExt)
				return;

			for (auto group = pScenarioExt->A87_Groups.begin(); group != pScenarioExt->A87_Groups.end(); )
			{
				auto& members = group->Members;
				members.erase(std::remove_if(members.begin(), members.end(), [objectId](const GroupMemberRecord& member)
				{
					return member.ObjectId == objectId;
				}), members.end());

				group->TotalValue = 0;
				for (auto const& member : members)
					group->TotalValue += member.MemberValue;

				if (members.empty())
					group = pScenarioExt->A87_Groups.erase(group);
				else
					++group;
			}
		}

		struct SafeZoneSample
		{
			bool Active = false;
			bool Inside = false;
		};

		// Resolves the statue a member was grouped by and reports whether its safe zone
		// still shelters that member. The statue is looked up from its UniqueID on every
		// call: members outlive statues, so a cached pointer would dangle after the
		// statue dies or after a save is reloaded.
		SafeZoneSample SampleSafeZone(uint32_t statueId, HouseClass* pOwner, TechnoClass* pTechno)
		{
			SafeZoneSample result;

			if (statueId == NoGroupId || !pOwner || !pTechno)
				return result;

			const auto coords = pTechno->GetMapCoords();

			for (auto const pTechnoInArray : TechnoClass::Array)
			{
				// The id must still belong to a live, deployed building of the same
				// house that groups nearby units. Anything else means the id has been
				// recycled and grants no protection.
				if (!pTechnoInArray || pTechnoInArray->UniqueID != statueId)
					continue;

				auto const pStatue = abstract_cast<BuildingClass*>(pTechnoInArray);
				if (!pStatue)
					continue;

				if (!pStatue->IsAlive || pStatue->Health <= 0 || pStatue->InLimbo)
					continue;

				if (pStatue->Owner != pOwner)
					continue;

				auto const pTypeExt = BuildingTypeExt::ExtMap.Find(pStatue->Type);
				if (!pTypeExt->A87_GroupingEnabled.Get())
					continue;

				result.Active = pTypeExt->A87_GroupingSafeZone.Get();
				if (!result.Active)
					return result;

				const int range = std::max(0, pTypeExt->A87_GroupingRange.Get());
				const int64_t rangeSquared = static_cast<int64_t>(range) * range;
				const auto statueCoords = pStatue->GetMapCoords();
				const int64_t dx = static_cast<int64_t>(coords.X) - statueCoords.X;
				const int64_t dy = static_cast<int64_t>(coords.Y) - statueCoords.Y;
				result.Inside = dx * dx + dy * dy <= rangeSquared;
				return result;
			}

			return result;
		}
	}

	// Appends one formatted line to a87-grouping.log, the A87 audit trail. Namespace scope
	// rather than the file-local helpers above so code in other translation units (the map
	// override loader) writes to the same sink.
#ifndef IS_RELEASE_VER
	void AuditLog(const char* format, ...)
	{
		FILE* file = nullptr;
		if (fopen_s(&file, "a87-grouping.log", "at") != 0 || !file)
			return;

		va_list args;
		va_start(args, format);
		vfprintf(file, format, args);
		va_end(args);
		fclose(file);
	}
#endif

	void DetachMember(TechnoClass* pTechno)
	{
		if (!pTechno)
			return;

	auto const pExt = TechnoExt::ExtMap.Find(pTechno);
	if (!pExt || pExt->A87_GroupId == NoGroupId)
		return;

	// Only the DevBuild audit line below reads this, so it must not exist in Release
	// where the log call is compiled out (docs/44 stage A item 7: zero warnings there).
#ifndef IS_RELEASE_VER
	const uint32_t oldGroupId = pExt->A87_GroupId;
#endif
	RemoveRegisteredMember(pTechno->UniqueID);
	pExt->A87_GroupId = NoGroupId;
	pExt->A87_FormationId = NoGroupId;
	pExt->A87_OriginStatueId = NoGroupId;
#ifndef IS_RELEASE_VER
	AuditLog("[A87] Detached member %u from group %u\n", pTechno->UniqueID, oldGroupId);
#endif
}

	namespace
	{
		// True for infantry the design lets a mining factory consume as a new managed miner.
		bool IsConvertibleEntrant(TechnoClass* pEntrant)
		{
			if (!pEntrant || pEntrant->WhatAmI() != AbstractType::Infantry)
				return false;

			auto const pEntrantType = pEntrant->GetTechnoType();
			if (!pEntrantType)
				return false;

			auto const pEntrantTypeExt = TechnoTypeExt::ExtMap.Find(pEntrantType);
			return pEntrantTypeExt && pEntrantTypeExt->A87_MiningFactoryConvertible.Get();
		}

		bool IsMiningFactoryType(TechnoTypeClass* pType)
		{
			if (!pType)
				return false;

			auto const pTypeExt = TechnoTypeExt::ExtMap.Find(pType);
			return pTypeExt && pTypeExt->A87_MiningFactoryEnabled.Get();
		}

		// InfantryClass routine the engine runs when an infantry walks into a building it
		// occupies. It limboes the entrant and files it into BuildingClass::Occupants, so the
		// garrison the player sees is exactly the one the engine maintains itself.
		void EnterBuildingRoutine(InfantryClass* pInfantry, BuildingClass* pBuilding)
		{
			reinterpret_cast<void(__thiscall*)(InfantryClass*, BuildingClass*)>(0x522910)(pInfantry, pBuilding);
		}

		// 0.8.53 (player): the miner type an entrant is worth. Read off the entrant's own
		// A87.MiningFactory.MinerType, so a recruit keeps the factory's basic Enslaves type
		// (nobody wrote a key for it) while a blue or yellow card names a graded miner with a
		// bigger basket. Null means "no grade asked for", and the caller keeps the basic one.
		// TechnoTypeExt::ExtData::LoadFromINIFile already dropped non-infantry values, but the
		// SlaveManager pointer has to be an InfantryTypeClass*, so check again here - a type
		// that stopped existing between two saves must not be handed to the engine.
		InfantryTypeClass* MinerTypeForEntrant(TechnoClass* pEntrant)
		{
			if (!pEntrant)
				return nullptr;

			auto const pEntrantType = pEntrant->GetTechnoType();
			auto const pEntrantTypeExt = pEntrantType ? TechnoTypeExt::ExtMap.Find(pEntrantType) : nullptr;
			if (!pEntrantTypeExt)
				return nullptr;

			auto const pMinerType = pEntrantTypeExt->A87_MiningFactoryMinerType.Get();
			if (!pMinerType || pMinerType->WhatAmI() != AbstractType::InfantryType)
				return nullptr;

			return abstract_cast<InfantryTypeClass*>(pMinerType);
		}

		// Damage of the first loaded weapon, the same reading the resonance coil uses for
		// "attack power": index 0 then 1, skipping the ones that carry no damage.
		int PrimaryWeaponDamage(TechnoClass* pTechno)
		{
			for (int index = 0; index < 2; ++index)
			{
				auto const pWeapon = pTechno->GetWeapon(index);
				if (pWeapon && pWeapon->WeaponType && pWeapon->WeaponType->Damage > 0)
					return pWeapon->WeaponType->Damage;
			}

			return 0;
		}

		// 0.8.53 (player): the deployed mining factory's garrison gun. The factory fires its own
		// A87GarrisonGun / A87GarrisonAA (ground and air, the [FLAKT] shape), and the shot is
		// worth the sum of what everyone inside could shoot on their own. The engine already
		// multiplies a source's damage by its per-instance TechnoClass::FirepowerMultiplier
		// (Ext/Bullet/Hooks.DetonateLogics.cpp), which is what 0.8.33's resonance coil leans on,
		// so writing sum / gun-damage into that field is the whole mechanism - no new hook, no
		// re-resolved weapon, no damage table to keep in sync. An empty factory sums to zero and
		// clamps to the floor multiplier, which is the "no garrison, no damage" the design asks
		// for: it still pulls the trigger, the shot just lands for nothing.
		void GarrisonGunTick(TechnoClass* pTechno)
		{
			if (!pTechno || pTechno->WhatAmI() != AbstractType::Building)
				return;

			// Only the mobile base's deployed form, and only a factory that actually carries a
			// gun: the truck has none on purpose (its crew shoots from the open top instead).
			const int gunDamage = PrimaryWeaponDamage(pTechno);
			if (gunDamage <= 0)
				return;

			auto const pBuilding = static_cast<BuildingClass*>(pTechno);
			double total = 0.0;
			int counted = 0;

			for (int i = 0; i < pBuilding->Occupants.Count; ++i)
			{
				auto const pOccupant = pBuilding->Occupants[i];
				if (!pOccupant || !pOccupant->IsAlive)
					continue;

				const int damage = PrimaryWeaponDamage(pOccupant);
				if (damage <= 0)
					continue;

				total += static_cast<double>(damage) * TechnoExt::GetCurrentFirepowerMultiplier(pOccupant);
				++counted;
			}

			const double target = std::clamp(
				total / static_cast<double>(gunDamage),
				A87::MinGarrisonFirepower, A87::MaxGarrisonFirepower);

			double& multiplier = pTechno->FirepowerMultiplier;

			// Writing every tick would dirty the object constantly; the value only moves when
			// someone boards, leaves, dies or is promoted.
			if (std::abs(multiplier - target) < 0.000001)
				return;

			// The audit line reads the previous value, so it has to be taken before the write -
			// and kept inside the guard, because Release compiles the log away and would then
			// warn about an unused local.
#ifndef IS_RELEASE_VER
			AuditLog("[A87] garrisonfire building=%u(%s) occupants=%d/%d sum=%.0f mult=%.4f->%.4f\n",
				pTechno->UniqueID, pBuilding->Type ? pBuilding->Type->ID : "none",
				counted, pBuilding->Occupants.Count, total, multiplier, target);
#endif

			multiplier = target;
			pTechno->Mark(MarkType::Change);
		}
	}

	void CarryGarrisonIntoVehicle(BuildingClass* pBuilding, UnitClass* pUnit)
	{
		if (!pBuilding || !pUnit)
			return;

		if (!IsMiningFactoryType(pBuilding->Type) || !IsMiningFactoryType(pUnit->Type))
			return;

		const int capacity = pUnit->Type->Passengers;

		while (pBuilding->Occupants.Count > 0 && pUnit->Passengers.NumPassengers < capacity)
		{
			auto const pInfantry = pBuilding->Occupants[0];
			pBuilding->Occupants.RemoveItem(0);

			if (!pInfantry)
				continue;

			pUnit->EnterAsPassenger(pInfantry);
			pInfantry->Transporter = pUnit;
		}

		pBuilding->FiringOccupantIndex = 0;
		pBuilding->Mark(MarkType::Change);

#ifndef IS_RELEASE_VER
		AuditLog("[A87] undeploy carried %d occupant(s) from %s into unit %u\n",
			pUnit->Passengers.NumPassengers, pBuilding->Type->ID, pUnit->UniqueID);
#endif
	}

	void CarryGarrisonIntoBuilding(UnitClass* pUnit, BuildingClass* pBuilding)
	{
		if (!pUnit || !pBuilding)
			return;

		if (!IsMiningFactoryType(pUnit->Type) || !IsMiningFactoryType(pBuilding->Type))
			return;

		const int capacity = pBuilding->Type->MaxNumberOccupants;

		while (pUnit->Passengers.NumPassengers > 0 && pBuilding->Occupants.Count < capacity)
		{
			auto const pPassenger = pUnit->RemoveFirstPassenger();
			auto const pInfantry = abstract_cast<InfantryClass*>(pPassenger);

			if (!pInfantry)
				continue;

			// The transport is about to be destroyed by the deploy, so drop the pointer that
			// would otherwise dangle on the garrisoned infantry.
			pInfantry->Transporter = nullptr;
			EnterBuildingRoutine(pInfantry, pBuilding);
		}

		pBuilding->Mark(MarkType::Change);

#ifndef IS_RELEASE_VER
		AuditLog("[A87] deploy carried %d passenger(s) into %s\n",
			pBuilding->Occupants.Count, pBuilding->Type->ID);
#endif
	}

	static void TryConvertMiningEntrant(TechnoClass* pTechno, int maxMiners, int regenRate)
	{
		auto const pSlaveManager = pTechno->SlaveManager;

		if (!pSlaveManager)
			return;   // no roster to attach a miner to

		if (pSlaveManager->SlaveCount >= maxMiners)
			return;   // roster full: every later entrant stays an ordinary fortress occupant

		// The two forms really do use different containers, which docs/29 flagged as the open
		// risk and the live log then confirmed: a garrisoned *building* keeps its entrants in
		// BuildingClass::Occupants (+0x688) while a *vehicle* keeps them in
		// TechnoClass::Passengers (+0x114). Searching only one of them misses half the cases.
		auto const pAsBuilding = pTechno->WhatAmI() == AbstractType::Building
			? static_cast<BuildingClass*>(pTechno)
			: nullptr;

		FootClass* pEntrant = nullptr;
		bool fromOccupants = false;

		if (pAsBuilding)
		{
			for (int i = 0; i < pAsBuilding->Occupants.Count; ++i)
			{
				auto const pInfantry = pAsBuilding->Occupants[i];
				if (IsConvertibleEntrant(pInfantry))
				{
					pEntrant = pInfantry;
					fromOccupants = true;
					break;
				}
			}
		}
		else
		{
			// The passenger chain is linked through ObjectClass::NextObject ("next
			// object in the same cell or transport"), NOT NextTeamMember (team list).
			// Walking the wrong field only ever sees the head passenger, so a
			// convertible entrant that boarded behind an ordinary garrison member
			// would never be found and never convert.
			for (FootClass* p = pTechno->Passengers.GetFirstPassenger(); p;
				p = abstract_cast<FootClass*>(p->NextObject))
			{
				if (IsConvertibleEntrant(p))
				{
					pEntrant = p;
					break;
				}
			}
		}

		if (!pEntrant)
			return;

		// The verified pure rule still owns the decision (docs/28 section 5.2), so the truth
		// table in scripts/verify_a87_mining.py stays load-bearing instead of turning into a
		// test of dead code. The entrant is already inside, so the rule's "conversion precedes
		// garrison" branch is the one that fires whenever the miner roster has room.
		Mining::MiningEntryQuery query {};
		if (!ResolveMiningEntryQuery(pTechno, pEntrant, query))
			return;

		if (Mining::DecideMiningEntry(query) != Mining::MiningEntryDecision::ConvertToMiner)
			return;

		// TryAddMinerNode only checks a local count. The actual node must be in the
		// manager's vector before we report a conversion or consume its passenger.
		Mining::MinerRoster roster { pSlaveManager->SlaveCount, query.MaxMiners };
		if (!Mining::TryAddMinerNode(roster))
			return;

		auto const pSlaveNode = GameCreate<SlaveManagerClass::SlaveControl>();
		if (!pSlaveNode)
			return;

		pSlaveNode->Slave = nullptr;
		pSlaveNode->State = SlaveControlStatus::Dead;
		pSlaveNode->RespawnTimer.Start(regenRate);
		if (!pSlaveManager->SlaveNodes.AddItem(pSlaveNode))
		{
			GameDelete(pSlaveNode);
			return;
		}

		pSlaveManager->SlaveCount = roster.MinerCount;
#ifndef IS_RELEASE_VER
		AuditLog("[A87] mining convert entrant=%u(%s) factory=%u via=%s miners=%d/%d\n",
			pEntrant->UniqueID, pEntrant->GetTechnoType()->ID, pTechno->UniqueID,
			fromOccupants ? "occupants" : "cargo", query.MinerCount, maxMiners);
#endif

		// Unlink through the engine's own container first, so the occupant/cargo count and the
		// firing-occupant index stay consistent before the object itself is discarded.
		if (fromOccupants)
		{
			for (int i = 0; i < pAsBuilding->Occupants.Count; ++i)
			{
				if (pAsBuilding->Occupants[i] == pEntrant)
				{
					pAsBuilding->Occupants.RemoveItem(i);
					break;
				}
			}

			if (pAsBuilding->FiringOccupantIndex >= pAsBuilding->Occupants.Count)
				pAsBuilding->FiringOccupantIndex = 0;
		}
		else
		{
			static_cast<FootClass*>(pTechno)->RemovePassenger(pEntrant);
		}

		if (auto const pGradeType = MinerTypeForEntrant(pEntrant))
		{
			// 0.8.53 (player): a graded card is paid out now, not at the next respawn. One
			// SlaveManager holds exactly one infantry type, so the engine's own respawn pass
			// would build every later miner as the factory's basic Enslaves type - the grade
			// therefore has to be handed over at the moment of conversion, through the engine's
			// own CreateSlave so the miner is placed, owned and filed the way the engine places
			// its own. The pointer swap is undone in the same statement that made it: the
			// deploy/undeploy path in Ext/Techno/Body.Update.cpp rebuilds the whole manager the
			// instant SlaveType stops matching the type's Enslaves.
			if (pGradeType != pSlaveManager->SlaveType)
			{
				auto const pPreviousType = pSlaveManager->SlaveType;
				pSlaveManager->SlaveType = pGradeType;
				pSlaveManager->CreateSlave(pSlaveNode);
				pSlaveManager->SlaveType = pPreviousType;

				if (pSlaveNode->Slave)
				{
					// The graded miner exists, so the respawn timer started above must not fire a
					// second miner into this slot. Park the node the way YRpp's own
					// SlaveManagerClass::SuspendWork parks a timer, and in the state a live slave
					// sits in (the 1-4 set the mining roster dump reads on the real machine).
					if (pSlaveNode->State == SlaveControlStatus::Dead)
						pSlaveNode->State = SlaveControlStatus::ScanningForTiberium;

					pSlaveNode->RespawnTimer.StartTime = -1;
					if (!pSlaveNode->RespawnTimer.TimeLeft)
						pSlaveNode->RespawnTimer.TimeLeft = 1;
				}

#ifndef IS_RELEASE_VER
				AuditLog("[A87] mining grade entrant=%s factory=%u grade=%s created=%d "
					"nodeState=%d slave=%u(%s)\n",
					pEntrant->GetTechnoType() ? pEntrant->GetTechnoType()->ID : "none",
					pTechno->UniqueID, pGradeType->ID, pSlaveNode->Slave ? 1 : 0,
					static_cast<int>(pSlaveNode->State),
					pSlaveNode->Slave ? pSlaveNode->Slave->UniqueID : 0u,
					pSlaveNode->Slave && pSlaveNode->Slave->Type ? pSlaveNode->Slave->Type->ID : "none");
#endif
			}
		}

		// Mirrors the engine's own "not killed, just erased" slave removal. A garrisoned or
		// boarded infantry is already off the map, so only limbo it when it is not.
		DetachMember(pEntrant);
		if (!pEntrant->InLimbo)
			pEntrant->Limbo();
		pEntrant->RegisterDestruction(pTechno);
		pEntrant->UnInit();
	}

	void MiningFactoryTick(TechnoClass* pTechno)
	{
		auto const pType = pTechno ? pTechno->GetTechnoType() : nullptr;
		auto const pTypeExt = pType ? TechnoTypeExt::ExtMap.Find(pType) : nullptr;
		if (!pTypeExt || !pTypeExt->A87_MiningFactoryEnabled.Get())
			return;

		TryConvertMiningEntrant(pTechno, pTypeExt->A87_MiningFactoryMaxMiners.Get(), pType->SlaveRegenRate);
		// Read the garrison left after conversion. A full roster, a missing manager or
		// a failed registration leaves everyone aboard and still needs a gun update.
		GarrisonGunTick(pTechno);
	}

	void ValidateMember(TechnoClass* pTechno)
	{
		if (!pTechno)
			return;

		auto const pExt = TechnoExt::ExtMap.Find(pTechno);
		if (!pExt || pExt->A87_GroupId == NoGroupId)
			return;

		auto const pScenarioExt = ScenarioExt::Global();
		if (!pScenarioExt)
		{
			DetachMember(pTechno);
			return;
		}

		auto const record = std::find_if(pScenarioExt->A87_Groups.begin(), pScenarioExt->A87_Groups.end(), [pExt](const GroupRecord& group)
		{
			return group.GroupId == pExt->A87_GroupId;
		});

		if (record == pScenarioExt->A87_Groups.end())
		{
			DetachMember(pTechno);
			return;
		}

		auto const memberRecord = std::find_if(record->Members.begin(), record->Members.end(), [pTechno](const GroupMemberRecord& member)
		{
			return member.ObjectId == pTechno->UniqueID;
		});
		if (memberRecord == record->Members.end())
		{
			DetachMember(pTechno);
			return;
		}

		const bool wrongOwner = !pTechno->Owner || record->HouseIndex != pTechno->Owner->ArrayIndex;
		auto const pType = pTechno->GetTechnoType();
		const bool wrongType = !pType
			|| memberRecord->ObjectKind != static_cast<int>(pTechno->WhatAmI())
			|| memberRecord->TypeArrayIndex != pType->GetArrayIndex();
		const bool invalidState = !pTechno->IsAlive || pTechno->Health <= 0
			|| pTechno->InLimbo || pTechno->Transporter;
		if (wrongOwner || wrongType || invalidState)
			DetachMember(pTechno);
	}

	void DetachStatue(uint32_t statueId)
	{
		if (statueId == NoGroupId)
			return;

		for (auto const pTechno : TechnoClass::Array)
		{
			if (!pTechno)
				continue;

			auto const pExt = TechnoExt::ExtMap.Find(pTechno);

			// Only the statue link is dropped. The member keeps its group so an
			// existing formation is not silently dismantled by the statue dying.
			if (pExt && pExt->A87_OriginStatueId == statueId)
				pExt->A87_OriginStatueId = NoGroupId;
		}
	}

	bool IsGroupCombatUnit(TechnoClass* pTechno)
	{
		if (!pTechno)
			return false;

		auto const pType = pTechno->GetTechnoType();
		if (!pType)
			return false;

		return TechnoTypeExt::ExtMap.Find(pType)->A87_GroupCombat.Get();
	}

	bool IsValidCrossGroupTarget(TechnoClass* pAttacker, TechnoClass* pTarget)
	{
		if (!pAttacker || !pTarget || !pAttacker->Owner)
			return false;

		auto const pAttackerExt = TechnoExt::ExtMap.Find(pAttacker);
		auto const pTargetExt = TechnoExt::ExtMap.Find(pTarget);
		if (!pAttackerExt || !pTargetExt)
			return false;

		// Each side is measured against the statue it was grouped by, so a member is
		// protected by its own statue and never by a stranger's.
		const auto attackerZone = SampleSafeZone(pAttackerExt->A87_OriginStatueId, pAttacker->Owner, pAttacker);
		const auto targetZone = SampleSafeZone(pTargetExt->A87_OriginStatueId, pTarget->Owner, pTarget);

		const Grouping::CrossGroupQuery query {
			pAttackerExt->A87_GroupId,
			pTargetExt->A87_GroupId,
			pAttacker->Owner->IsAlliedWith(pTarget),
			attackerZone.Inside,
			targetZone.Inside,
			attackerZone.Active || targetZone.Active
		};

		return Grouping::IsCrossGroupAttackAllowed(query);
	}

	// Destroyed mining factories must not hand their surviving slave miners to the
	// killer. The engine frees the slaves inside TechnoClass::ReceiveDamage
	// (SlaveManagerClass::Killed, call site 0x702065) *before* RegisterDestruction
	// reaches OnTechnoDestroyed, so by the time this runs a surviving field slave has
	// already been re-owned by the killer, while a slave that was riding inside the
	// packed A87MM has already been erased by Killed()'s own limbo branch. Either way
	// the survivor is still named by its SlaveManager node, which is where this sweep
	// finds them: each one is paid out as exactly one fresh recruit of the master's
	// owner at the slave's own position (the master's position when the slave is in
	// limbo), and every slave the sweep takes over has its node cleared, so no
	// A87MINER remains and no later Killed() pass can re-touch one. Ordinary
	// Passengers/Occupants are not slaves and are never touched: only SlaveNodes are
	// walked.
	void FreeSlavesAsRecruits(TechnoClass* pMaster)
	{
		if (!pMaster || !pMaster->Owner)
			return;

		auto const pSlaveManager = pMaster->SlaveManager;
		if (!pSlaveManager)
			return;

		auto const pMasterType = pMaster->GetTechnoType();
		auto const pMasterTypeExt = pMasterType ? TechnoTypeExt::ExtMap.Find(pMasterType) : nullptr;
		if (!pMasterTypeExt || !pMasterTypeExt->A87_MiningFactoryEnabled.Get())
			return;

		auto const pRecruitType = TechnoTypeClass::Find("A87N");
		if (!pRecruitType)
			return;

		const CoordStruct masterLocation = pMaster->GetCenterCoords();
		int converted = 0;

		// Nodes are walked by index, never by SlaveCount: Killed() leaves dead and
		// respawning nodes in place, and LostSlave() below only nulls a node's Slave
		// pointer without removing the node itself.
		for (int i = 0; i < pSlaveManager->SlaveNodes.Count; ++i)
		{
			auto const pNode = pSlaveManager->SlaveNodes[i];
			auto const pSlave = pNode ? pNode->Slave : nullptr;
			if (!pSlave)
				continue;

			// A node that still names a slave can be in any of three states when this
			// runs. (a) The engine has not freed anything yet: the slave is alive and
			// still ours. (b) Killed() already re-owned a field slave to the killer: it
			// is alive but no longer ours. (c) Killed() already walked its limbo branch
			// for a slave riding inside the packed A87MM and called
			// RegisterDestruction + UnInit on it: IsAlive is false, yet UnInit never
			// touches Health. So the survivor test has to read both fields - a slave
			// that died in combat (Health <= 0) must not be paid out, while one the
			// engine erased inside the transport must be.
			if (!pSlave->IsAlive && pSlave->Health <= 0)
				continue;

			auto const pSlaveType = pSlave->Type;

			// 0.8.53: compare the mining flag, not the manager's single SlaveType pointer.
			// A blue or yellow card's miner is a graded type the manager never names (its
			// SlaveType stays the factory's basic Enslaves type, see the conversion above),
			// and the payout contract is one recruit per surviving miner whatever its grade.
			if (!pSlaveType || !pSlaveType->Slaved)
				continue;

			const bool limboed = pSlave->InLimbo;
			const CoordStruct location = limboed ? masterLocation : pSlave->GetCenterCoords();
			const auto cell = CellClass::Coord2Cell(location);

			auto const pRecruit = CreateKillCardAtVictim(pRecruitType, location,
				pMaster->Owner, Mission::Guard);

			// Pay the recruit out before giving up the slave: a slave that cannot be
			// placed is better left to the engine than erased without its replacement,
			// because the one-recruit-per-survivor count is the contract here.
			if (!pRecruit)
				continue;

			++converted;

#ifndef IS_RELEASE_VER
			AuditLog("[A87] mining destroy slave=%u(%s) master=%u(%s) limbo=%d cell=(%d,%d) "
				"recruit=%u owner=%s engineErased=%d\n",
				pSlave->UniqueID, pSlaveType->ID, pMaster->UniqueID, pMasterType->ID,
				limboed ? 1 : 0, cell.X, cell.Y,
				pRecruit->UniqueID,
				pMaster->Owner->Type ? pMaster->Owner->Type->ID : "none",
				pSlave->IsAlive ? 0 : 1);
#endif

			// The node must be cleared for every slave this sweep takes over, including
			// one the engine already erased: a second Killed() pass (or the engine's own
			// later pass, when the free runs after this hook) walks the node list, and a
			// node still naming an erased object would send it straight back into
			// RegisterDestruction/UnInit. LostSlave nulls the pointer and parks the node
			// as Dead, so both paths become no-ops.
			if (!pSlave->IsAlive)
			{
				pSlaveManager->LostSlave(pSlave);
				continue;
			}

			// Unlink through the engine's own container first (a slave riding inside the
			// packed vehicle is a limboed passenger, and the dying master's own death
			// path walks that chain), then hand the node back to the manager's own
			// bookkeeping, then erase the object exactly like a converted entrant.
			if (pMaster->WhatAmI() == AbstractType::Building)
			{
				auto const pAsBuilding = static_cast<BuildingClass*>(pMaster);
				for (int j = 0; j < pAsBuilding->Occupants.Count; ++j)
				{
					if (pAsBuilding->Occupants[j] == pSlave)
					{
						pAsBuilding->Occupants.RemoveItem(j);
						break;
					}
				}

				if (pAsBuilding->FiringOccupantIndex >= pAsBuilding->Occupants.Count)
					pAsBuilding->FiringOccupantIndex = 0;
			}
			else if (auto const pAsFoot = abstract_cast<FootClass*>(pMaster))
			{
				for (FootClass* p = pAsFoot->Passengers.GetFirstPassenger(); p;
					p = abstract_cast<FootClass*>(p->NextObject))
				{
					if (p == pSlave)
					{
						pAsFoot->RemovePassenger(pSlave);
						break;
					}
				}
			}

			pSlaveManager->LostSlave(pSlave);

			// A limboed slave already had its destruction registered by the engine's own
			// Killed() limbo branch (killer credit, SlaveManagerClass::Killed 0x6B0B6D);
			// a field slave would be erased without any engine-visible death, so mirror
			// MiningFactoryTick and register it here.
			DetachMember(pSlave);
			if (!pSlave->InLimbo)
				pSlave->Limbo();
			if (!limboed)
				pSlave->RegisterDestruction(pMaster);
			pSlave->UnInit();
		}

#ifndef IS_RELEASE_VER
		if (converted)
			AuditLog("[A87] mining destroy sweep master=%u(%s) converted=%d\n",
				pMaster->UniqueID, pMasterType->ID, converted);
#endif
	}

	void OnTechnoDestroyed(TechnoClass* pVictim, TechnoClass* pKiller)
	{
		if (!pVictim)
			return;

		auto const pVictimExt = TechnoExt::ExtMap.Find(pVictim);
		if (!pVictimExt || pVictimExt->A87_DestructionEffectsHandled)
			return;

		// The destruction path may be visited more than once before the object is
		// finally uninitialized. Claim it first so spawned units and chained deaths
		// can never duplicate this victim's effects.
		pVictimExt->A87_DestructionEffectsHandled = true;

		// A destroyed production centre pays out its buffered clones here, while the
		// building's coordinates are still valid. A sold centre never reaches this
		// hook, so the removal path in TechnoClass::UnInit covers that half; the two
		// together are what make "destroyed or sold" a single behaviour.
		ReleaseDeferredClones(pVictim);

		// A destroyed mining factory pays its surviving slave miners out as fresh
		// recruits of the master's owner instead of leaving them to the killer. Must
		// run while the SlaveManager nodes still reference the survivors (the engine's
		// own Killed() has already re-owned the field slaves by this point).
		FreeSlavesAsRecruits(pVictim);

		auto const location = pVictim->GetCenterCoords();
		auto const pVictimType = pVictim->GetTechnoType();
		auto const pVictimTypeExt = pVictimType ? TechnoTypeExt::ExtMap.Find(pVictimType) : nullptr;

		if (pVictimTypeExt && !pVictimTypeExt->A87_SpawnOnDeathTypes.empty())
		{
			auto const pOwner = pVictimTypeExt->A87_SpawnOnDeathNeutral.Get()
				? HouseClass::FindNeutral()
				: pVictim->Owner;

			SpawnReinforcements(
				pVictimTypeExt->A87_SpawnOnDeathTypes,
				MakeRankedCounts(
					pVictimTypeExt->A87_SpawnOnDeathCountsRookie,
					pVictimTypeExt->A87_SpawnOnDeathCountsVeteran,
					pVictimTypeExt->A87_SpawnOnDeathCountsElite),
				RankOf(pVictim),
				location,
				pOwner,
				pVictim,
				pVictimType,
				pVictim->UniqueID,
				pVictimTypeExt->A87_SpawnOnDeathAggressive.Get());
		}

		if (!pKiller)
			return;

		auto const pKillerType = pKiller->GetTechnoType();
		auto const pKillerTypeExt = pKillerType ? TechnoTypeExt::ExtMap.Find(pKillerType) : nullptr;
		if (!pKillerTypeExt || pKillerTypeExt->A87_SpawnOnKillTypes.empty())
			return;

		const bool kuang = _strcmpi(pKillerType->ID, "A87KUANG") == 0;
		if (kuang && (!pKiller->Owner || !pVictim->Owner
			|| pKiller->Owner->IsAlliedWith(pVictim)))
		{
#ifndef IS_RELEASE_VER
			AuditLog("[A87] kuang kill skipped reason=allied-or-invalid killerId=%u victimId=%u\n",
				pKiller->UniqueID, pVictim->UniqueID);
#endif
			return;
		}

		Reinforcements::VictimKind kind = Reinforcements::VictimKind::Other;
		if (pVictim->WhatAmI() == AbstractType::Unit)
			kind = Reinforcements::VictimKind::Unit;
		else if (pVictim->WhatAmI() == AbstractType::Building)
			kind = Reinforcements::VictimKind::Building;
		else if (pVictim->WhatAmI() == AbstractType::Infantry)
			kind = Reinforcements::VictimKind::Infantry;

		const Reinforcements::KillSpawnQuery query {
			/* Enabled               */ true,
			/* KillerValid           */ pKiller->Owner != nullptr,
			/* VictimValid           */ pVictim->Owner != nullptr,
			/* Kind                  */ kind,
			/* AffectUnits           */ pKillerTypeExt->A87_SpawnOnKillVictimUnits.Get(),
			/* AffectBuildings       */ pKillerTypeExt->A87_SpawnOnKillVictimBuildings.Get(),
			/* AffectInfantry        */ pKillerTypeExt->A87_SpawnOnKillVictimInfantry.Get(),
			/* RequireDifferentOwner */ pKillerTypeExt->A87_SpawnOnKillRequireDifferentOwner.Get(),
			/* SameOwner             */ pKiller->Owner == pVictim->Owner
		};

		if (!Reinforcements::ShouldSpawnOnKill(query))
		{
#ifndef IS_RELEASE_VER
			AuditLog("[A87] killspawn skipped killer=%s killerId=%u victim=%s victimId=%u "
				"kind=%d sameOwner=%d affectUnits=%d affectBuildings=%d affectInfantry=%d requireDifferentOwner=%d\n",
				pKillerType && pKillerType->ID ? pKillerType->ID : "none",
				pKiller->UniqueID,
				pVictimType && pVictimType->ID ? pVictimType->ID : "none",
				pVictim->UniqueID,
				static_cast<int>(kind),
				query.SameOwner ? 1 : 0,
				query.AffectUnits ? 1 : 0,
				query.AffectBuildings ? 1 : 0,
				query.AffectInfantry ? 1 : 0,
				query.RequireDifferentOwner ? 1 : 0);
#endif
			return;
		}

		auto const pOwner = pKillerTypeExt->A87_SpawnOnKillNeutral.Get()
			? HouseClass::FindNeutral()
			: pKiller->Owner;

		// 0.8.28 (docs/update_a87_1010 row 9): an infantry victim uses its own count
		// table when the killer opts in, so the A87 tanya can hand out one card for
		// foot victims and three for vehicles and buildings at the same rank.
		const bool infantryTable = pKillerTypeExt->A87_SpawnOnKillVictimInfantry.Get()
			&& kind == Reinforcements::VictimKind::Infantry;

		SpawnReinforcements(
			pKillerTypeExt->A87_SpawnOnKillTypes,
			MakeRankedCounts(
				infantryTable ? pKillerTypeExt->A87_SpawnOnKillInfantryCountsRookie : pKillerTypeExt->A87_SpawnOnKillCountsRookie,
				infantryTable ? pKillerTypeExt->A87_SpawnOnKillInfantryCountsVeteran : pKillerTypeExt->A87_SpawnOnKillCountsVeteran,
				infantryTable ? pKillerTypeExt->A87_SpawnOnKillInfantryCountsElite : pKillerTypeExt->A87_SpawnOnKillCountsElite),
			RankOf(pKiller),
			location,
			pOwner,
			pKiller,
			pVictimType,
			pVictim->UniqueID,
			pKillerTypeExt->A87_SpawnOnKillAggressive.Get(), kuang);
	}

	void LimitPromotionDamage(TechnoClass* pVictim, TechnoClass* pAttacker, int& damage)
	{
		// ObjectClass::ReceiveDamage has already applied the damage floor and the
		// warhead's armor multiplier here. A lethal hit on a 1 HP infantryman can
		// now become zero without being rounded back up to one.
		if (pVictim && damage > 0 && damage >= pVictim->Health && IsConvertOnFireVictim(pAttacker, pVictim))
			damage = pVictim->Health - 1;
	}

	void OnTechnoDamaged(TechnoClass* pVictim, TechnoClass* pAttacker)
	{
		if (!pVictim || !pVictim->Owner)
			return;

		auto const pVictimType = pVictim->GetTechnoType();
		auto const pVictimTypeExt = pVictimType ? TechnoTypeExt::ExtMap.Find(pVictimType) : nullptr;
		if (!pVictimTypeExt || !pVictimTypeExt->A87_HitSpawnEnabled.Get())
			return;

		// A hit delivered after the object was already claimed by the death path
		// must not add to a counter nobody will ever read.
		if (!pVictim->IsAlive || pVictim->Health <= 0 || pVictim->InLimbo)
			return;

		if (pVictimTypeExt->A87_HitSpawnRequireDifferentOwner.Get())
		{
			// Anything that cannot be attributed to a foreign owner -- a missing
			// attacker, a radiation or scripted hit, or one of our own units -- is
			// not an attack for counting purposes.
			if (!pAttacker || !pAttacker->Owner || pAttacker->Owner == pVictim->Owner)
				return;
		}

		auto const pVictimExt = TechnoExt::ExtMap.Find(pVictim);
		if (!pVictimExt)
			return;

		const int threshold = std::max(1, pVictimTypeExt->A87_HitSpawnThreshold.Get());
		int& counter = pVictimExt->A87_HitSpawnCounter;
		++counter;

		if (counter < threshold)
			return;

		counter = 0;

		const auto rank = RankOf(pVictim);
		auto const* pTypes = &pVictimTypeExt->A87_HitSpawnTypesRookie;
		if (rank == Reinforcements::RankTier::Elite)
			pTypes = &pVictimTypeExt->A87_HitSpawnTypesElite;
		else if (rank == Reinforcements::RankTier::Veteran)
			pTypes = &pVictimTypeExt->A87_HitSpawnTypesVeteran;

		if (pTypes->empty())
			return;

		// One card per listed type: the shipped configuration lists a single blue or
		// yellow card, and a longer list is how a future tier would ask for several.
		const std::vector<int> counts(pTypes->size(), 1);
		const Reinforcements::RankedCounts rankedCounts { counts, counts, counts };

		const bool neutral = pVictimTypeExt->A87_HitSpawnNeutral.Get();
		auto const pOwner = neutral ? HouseClass::FindNeutral() : pVictim->Owner;
		const bool aggressive = pVictimTypeExt->A87_HitSpawnAggressive.Get();

		SpawnReinforcements(
			*pTypes,
			rankedCounts,
			rank,
			pVictim->GetCenterCoords(),
			pOwner,
			pVictim,
			pVictimType,
			pVictim->UniqueID,
			aggressive);

#ifndef IS_RELEASE_VER
		AuditLog("[A87] hitspawn victim=%s victimId=%u rank=%d threshold=%d owner=%s "
			"neutral=%d aggressive=%d\n",
			pVictimType->ID, pVictim->UniqueID, static_cast<int>(rank), threshold,
			pOwner && pOwner->Type ? pOwner->Type->ID : "none",
			neutral ? 1 : 0, aggressive ? 1 : 0);
#endif
	}

	namespace
	{
		// The production centre that owns the buffer. The type keeps BuildLimit=1, so a
		// house normally has exactly one and the buffer never has two writers; a
		// captured second copy is simply ignored.
		BuildingClass* FindDeferredCloningCenter(HouseClass* pOwner)
		{
			if (!pOwner)
				return nullptr;

			for (int i = 0; i < BuildingClass::Array.Count; ++i)
			{
				auto const pBuilding = BuildingClass::Array.GetItem(i);

				if (!pBuilding || pBuilding->InLimbo || !pBuilding->IsAlive)
					continue;

				if (pBuilding->Owner != pOwner)
					continue;

				auto const pType = pBuilding->Type;
				auto const pTypeExt = pType ? TechnoTypeExt::ExtMap.Find(pType) : nullptr;

				if (!pTypeExt || !pTypeExt->A87_DeferredCloningEnabled.Get())
					continue;

				return pBuilding;
			}

			return nullptr;
		}
	}

	void OnUnitProduced(TechnoClass* pProduced)
	{
		if (!pProduced || !pProduced->Owner)
			return;

		// Only infantry carry a clone: the vanilla vat ignores every other category,
		// and buildings placed from the sidebar never come down the factory path.
		if (pProduced->WhatAmI() != AbstractType::Infantry)
			return;

		auto const pType = pProduced->GetTechnoType();

		if (!pType)
			return;

		auto const pCenter = FindDeferredCloningCenter(pProduced->Owner);

		if (!pCenter)
			return;

		auto const pCenterExt = TechnoExt::ExtMap.Find(pCenter);

		if (!pCenterExt)
			return;

		pCenterExt->A87_DeferredClones.push_back(pType);

#ifndef IS_RELEASE_VER
		auto const pCenterType = pCenter->GetTechnoType();
		AuditLog("[A87] clonebuffered center=%s centerId=%u type=%s size=%d\n",
			pCenterType && pCenterType->ID ? pCenterType->ID : "none",
			pCenter->UniqueID,
			pType->ID ? pType->ID : "none",
			static_cast<int>(pCenterExt->A87_DeferredClones.size()));
#endif
	}

	void ReleaseDeferredClones(TechnoClass* pBuilding)
	{
		if (!pBuilding)
			return;

		auto const pExt = TechnoExt::ExtMap.Find(pBuilding);

		if (!pExt || pExt->A87_DeferredClones.empty())
			return;

		auto const pType = pBuilding->GetTechnoType();
		auto const pTypeExt = pType ? TechnoTypeExt::ExtMap.Find(pType) : nullptr;

		if (!pTypeExt)
			return;

		// Move the buffer out first. Creating the units runs the normal unlimbo path,
		// and an already-empty buffer is what makes the second caller a no-op when both
		// the destruction hook and the removal hook fire for the same building.
		const std::vector<TechnoTypeClass*> buffered(
			pExt->A87_DeferredClones.begin(), pExt->A87_DeferredClones.end());
		pExt->A87_DeferredClones.clear();

		ValueableVector<TechnoTypeClass*> types;
		std::vector<int> counts;

		for (auto const pBuffered : buffered)
		{
			if (!pBuffered)
				continue;

			const auto it = std::find(types.begin(), types.end(), pBuffered);

			if (it == types.end())
			{
				types.push_back(pBuffered);
				counts.push_back(1);
			}
			else
			{
				++counts[static_cast<std::size_t>(std::distance(types.begin(), it))];
			}
		}

		if (types.empty())
			return;

		// A87.DeferredCloning.Rank is an engine level: 0 rookie, 1 veteran, 2 elite.
		// The shipped production centre asks for 1, which is what the design docs call
		// "1 级 / 老兵".
		const int rankValue = std::clamp(pTypeExt->A87_DeferredCloningRank.Get(), 0, 2);
		const auto rank = static_cast<Reinforcements::RankTier>(rankValue);
		const Reinforcements::RankedCounts ranked { counts, counts, counts };
		auto const pOwner = pTypeExt->A87_DeferredCloningNeutral.Get()
			? HouseClass::FindNeutral()
			: pBuilding->Owner;
		const auto location = pBuilding->GetCenterCoords();

		SpawnReinforcements(types, ranked, rank, location, pOwner, pBuilding,
			pType, pBuilding->UniqueID, false, false, rankValue);

#ifndef IS_RELEASE_VER
		AuditLog("[A87] clonedumped center=%s centerId=%u rank=%d types=%d total=%d owner=%s\n",
			pType->ID ? pType->ID : "none",
			pBuilding->UniqueID,
			rankValue,
			static_cast<int>(types.size()),
			static_cast<int>(buffered.size()),
			pOwner && pOwner->Type ? pOwner->Type->ID : "none");
#endif
	}

	void TrySwapPositions(TechnoClass* pSource, AbstractClass* pTarget)
	{		auto const pSourceFoot = abstract_cast<FootClass*>(pSource);
		auto const pTargetFoot = abstract_cast<FootClass*>(pTarget);
		auto const pSourceType = pSource ? pSource->GetTechnoType() : nullptr;
		auto const pSourceTypeExt = pSourceType ? TechnoTypeExt::ExtMap.Find(pSourceType) : nullptr;

		const bool sourceWantsSwap = pSourceTypeExt && pSourceTypeExt->A87_PositionSwap.Get();

		const auto isInfantryOrVehicle = [](FootClass* pFoot)
		{
			const auto kind = pFoot ? pFoot->WhatAmI() : AbstractType::None;
			return kind == AbstractType::Infantry || kind == AbstractType::Unit;
		};

		// Sample the raw state of both objects; the pure rule turns it into both the
		// allow decision and the specific rejection the FC06 logs must show. The old
		// isGroundFoot lambda folded all of this into one bool, which is why every
		// structural rejection used to surface as the single opaque reason "rule".
		const Reinforcements::SwapStateQuery state {
			/* Enabled            */ sourceWantsSwap,
			/* SourceValid        */ pSourceFoot && pSourceFoot->Owner,
			/* SourceAlive        */ pSourceFoot && pSourceFoot->IsAlive && pSourceFoot->Health > 0,
			/* SourceLimbo        */ pSourceFoot && pSourceFoot->InLimbo,
			/* SourceTransported  */ pSourceFoot && pSourceFoot->Transporter,
			/* SourceGroundKind   */ isInfantryOrVehicle(pSourceFoot),
			/* SourceAirborne     */ pSourceFoot && pSourceFoot->IsInAir(),
			/* TargetValid        */ pTargetFoot && pTargetFoot->Owner,
			/* TargetAlive        */ pTargetFoot && pTargetFoot->IsAlive && pTargetFoot->Health > 0,
			/* TargetLimbo        */ pTargetFoot && pTargetFoot->InLimbo,
			/* TargetTransported  */ pTargetFoot && pTargetFoot->Transporter,
			/* TargetGroundKind   */ isInfantryOrVehicle(pTargetFoot),
			/* TargetAirborne     */ pTargetFoot && pTargetFoot->IsInAir(),
			/* SameObject         */ pSourceFoot == pTargetFoot
		};

		const auto reject = [sourceWantsSwap, pSourceType](const char* pReason)
		{
			if (!sourceWantsSwap)
				return;

#ifndef IS_RELEASE_VER
			AuditLog("[A87] swap rejected source=%s reason=%s\n",
				pSourceType && pSourceType->ID ? pSourceType->ID : "none", pReason);
#else
			static_cast<void>(pReason);
#endif
		};

		// Attack cadence: only every third shot of an A87 position-swap unit reaches the swap
		// itself. Sources without A87.PositionSwap never take a counter, so ordinary weapons
		// stay untouched.
		if (sourceWantsSwap && !AdvanceSwapCadence(pSource))
			return;

		// Entry marker and rejection tracing, keyed on the source actually carrying
		// A87.PositionSwap. Ordinary weapons reach this function on every shot, so gating on
		// the source keeps the audit log free of unrelated traffic while still separating
		// "never fired" from "fired and the swap was rejected".
		if (sourceWantsSwap)
		{
#ifndef IS_RELEASE_VER
			{
				const auto sourceCell = CellClass::Coord2Cell(pSource->GetCoords());
				const auto targetCell = pTargetFoot
					? CellClass::Coord2Cell(pTargetFoot->GetCoords())
					: CellStruct { static_cast<short>(-1), static_cast<short>(-1) };
				AuditLog("[A87] swap attempt source=%s target=%s sourceCell=(%d,%d) targetCell=(%d,%d)\n",
					pSourceType && pSourceType->ID ? pSourceType->ID : "none",
					pTargetFoot && pTargetFoot->GetTechnoType() ? pTargetFoot->GetTechnoType()->ID : "none",
					sourceCell.X, sourceCell.Y, targetCell.X, targetCell.Y);
			}
#endif
		}

		const auto rejection = Reinforcements::ExplainSwapRejection(state);
		if (rejection != Reinforcements::SwapRejection::None)
		{
			reject(Reinforcements::SwapRejectionReason(rejection));
			return;
		}

		// A target pushed onto the shooter's own cell (melee push-through) would turn the
		// exchange into a no-op that stacks both objects on one cell. The user accepted the
		// overlap as cosmetic, but an explicit refusal keeps every swap a real exchange
		// (docs/38 section 9.2 finding 6).
		{
			const auto sourceCell = CellClass::Coord2Cell(pSourceFoot->GetCoords());
			const auto targetCell = CellClass::Coord2Cell(pTargetFoot->GetCoords());
			if (sourceCell.X == targetCell.X && sourceCell.Y == targetCell.Y)
			{
				reject("same cell");
				return;
			}
		}

		// Terrain precheck before anything is touched (docs/30 section 4.5 step 3): each
		// side must be able to stand on the other's cell, on that cell's bridge layer.
		// Failing here leaves both objects exactly where they were -- the cheapest and
		// safest rollback there is.
		auto const sourceLocation = pSourceFoot->GetCoords();
		auto const targetLocation = pTargetFoot->GetCoords();
		auto const pSourceLandingCell = MapClass::Instance.TryGetCellAt(CellClass::Coord2Cell(targetLocation));
		auto const pTargetLandingCell = MapClass::Instance.TryGetCellAt(CellClass::Coord2Cell(sourceLocation));
		if (!pSourceLandingCell || !pTargetLandingCell)
		{
			reject("landing cell missing");
			return;
		}

		auto const pSourceFootType = pSourceFoot->GetTechnoType();
		auto const pTargetFootType = pTargetFoot->GetTechnoType();
		if (!pSourceFootType || !pTargetFootType)
		{
			reject("techno type missing");
			return;
		}

		// Sample both bridge states up front: the precheck below has to test the layer each
		// object will end up on, and that layer is decided by the other object's current state.
		const bool sourceOnBridge = pSourceFoot->OnBridge;
		const bool targetOnBridge = pTargetFoot->OnBridge;

		// Log the layer inputs before any terrain rejection. FC07/FC08 need this evidence
		// for the rejected branch just as much as the successful branch.
#ifndef IS_RELEASE_VER
		AuditLog("[A87] swap layers source=%s cell=(%d,%d) Z=%d OnBridge=%d | "
			"target=%s cell=(%d,%d) Z=%d OnBridge=%d | deck cells CB(%d,%d)=%d CB(%d,%d)=%d "
			"isBridge(src->tgt)=%d isBridge(tgt->src)=%d\n",
			pSourceFoot->GetTechnoType() ? pSourceFoot->GetTechnoType()->ID : "none",
			CellClass::Coord2Cell(sourceLocation).X, CellClass::Coord2Cell(sourceLocation).Y,
			pSourceFoot->GetZ(), pSourceFoot->OnBridge ? 1 : 0,
			pTargetFoot->GetTechnoType() ? pTargetFoot->GetTechnoType()->ID : "none",
			CellClass::Coord2Cell(targetLocation).X, CellClass::Coord2Cell(targetLocation).Y,
			pTargetFoot->GetZ(), pTargetFoot->OnBridge ? 1 : 0,
			CellClass::Coord2Cell(targetLocation).X, CellClass::Coord2Cell(targetLocation).Y,
			pSourceLandingCell->ContainsBridge() ? 1 : 0,
			CellClass::Coord2Cell(sourceLocation).X, CellClass::Coord2Cell(sourceLocation).Y,
			pTargetLandingCell->ContainsBridge() ? 1 : 0,
			targetOnBridge ? 1 : 0, sourceOnBridge ? 1 : 0);
#endif

		// IsClearToMove only receives speed/movement-zone data, so it cannot enforce the
		// UnitType-specific TooBigToFitUnderBridge rule. The pure bridge-layer rule owns
		// that decision, so the runtime and the exhaustive C++/Python parity matrix
		// (scripts/verify_a87_reinforcements) share one code path.
		auto const pSourceUnitType = pSourceFoot->WhatAmI() == AbstractType::Unit
			? static_cast<UnitTypeClass*>(pSourceFootType) : nullptr;
		auto const pTargetUnitType = pTargetFoot->WhatAmI() == AbstractType::Unit
			? static_cast<UnitTypeClass*>(pTargetFootType) : nullptr;
		const Reinforcements::BridgeLayerQuery bridgeQuery {
			sourceOnBridge, targetOnBridge,
			pSourceLandingCell->ContainsBridge(), pTargetLandingCell->ContainsBridge(),
			pSourceUnitType != nullptr,
			pTargetUnitType != nullptr,
			pSourceUnitType && pSourceUnitType->TooBigToFitUnderBridge,
			pTargetUnitType && pTargetUnitType->TooBigToFitUnderBridge,
		};
		const auto bridgeRejection = Reinforcements::ExplainBridgeRejection(bridgeQuery);
		if (bridgeRejection != Reinforcements::BridgeRejection::None)
		{
			reject(Reinforcements::BridgeRejectionReason(bridgeRejection));
			return;
		}

		// ignoreInfantry/ignoreVehicles are set on purpose: both cells are still occupied by
		// the very objects that are about to exchange places, so counting occupancy here
		// rejected every single swap. isGroundFoot has already proved both sides are live
		// ground foot units, so all this check has to decide is whether the terrain accepts
		// the mover.
		//
		// The isBridge argument must be the layer the mover will actually be placed on, which
		// is the *other* object's current bridge state -- that is exactly what the placement
		// below does (pSourceFoot->OnBridge = targetOnBridge). Reading
		// pSourceLandingCell->ContainsBridge() instead asks "does this cell have a bridge at
		// all", which is true even for a unit standing underneath one: the precheck then
		// validated the deck layer while the drop put the unit on the ground layer, so a
		// swap between a unit on the bridge and one below it was checked against the wrong
		// terrain and could be accepted or refused for the wrong reason (FC07).
		if (!pSourceLandingCell->IsClearToMove(pSourceFootType->SpeedType, true, true, -1,
				pSourceFootType->MovementZone, -1, targetOnBridge))
		{
			reject("source cannot stand on target cell");
			return;
		}

		if (!pTargetLandingCell->IsClearToMove(pTargetFootType->SpeedType, true, true, -1,
				pTargetFootType->MovementZone, -1, sourceOnBridge))
		{
			reject("target cannot stand on source cell");
			return;
		}

		pSourceFoot->AbortMotion();
		pTargetFoot->AbortMotion();
		pSourceFoot->SetDestination(nullptr, false);
		pTargetFoot->SetDestination(nullptr, false);

		// Lift both objects from the map before either is placed at the other's
		// coordinates. This avoids the first placement colliding with the target.
		pSourceFoot->Mark(MarkType::Up);
		pTargetFoot->Mark(MarkType::Up);
		pSourceFoot->OnBridge = targetOnBridge;
		pTargetFoot->OnBridge = sourceOnBridge;
		pSourceFoot->SetLocation(targetLocation);
		pTargetFoot->SetLocation(sourceLocation);
		pSourceFoot->Mark(MarkType::Down);
		pTargetFoot->Mark(MarkType::Down);

		// The drop is the one step with no return value, so verify it landed and, if it
		// did not, put both objects back exactly where they started.
		if (pSourceFoot->GetCell() == pSourceLandingCell && pTargetFoot->GetCell() == pTargetLandingCell)
		{
#ifndef IS_RELEASE_VER
			AuditLog("[A87] swap source=%s->(%d,%d) target=%s->(%d,%d)\n",
				pSourceFoot->GetTechnoType() ? pSourceFoot->GetTechnoType()->ID : "none",
				CellClass::Coord2Cell(targetLocation).X, CellClass::Coord2Cell(targetLocation).Y,
				pTargetFoot->GetTechnoType() ? pTargetFoot->GetTechnoType()->ID : "none",
				CellClass::Coord2Cell(sourceLocation).X, CellClass::Coord2Cell(sourceLocation).Y);
#endif
			return;
		}

		pSourceFoot->Mark(MarkType::Up);
		pTargetFoot->Mark(MarkType::Up);
		pSourceFoot->OnBridge = sourceOnBridge;
		pTargetFoot->OnBridge = targetOnBridge;
		pSourceFoot->SetLocation(sourceLocation);
		pTargetFoot->SetLocation(targetLocation);
		pSourceFoot->Mark(MarkType::Down);
		pTargetFoot->Mark(MarkType::Down);

#ifndef IS_RELEASE_VER
		AuditLog("[A87] swap ROLLED BACK source=%s target=%s\n",
			pSourceFoot->GetTechnoType() ? pSourceFoot->GetTechnoType()->ID : "none",
			pTargetFoot->GetTechnoType() ? pTargetFoot->GetTechnoType()->ID : "none");
#endif
	}

	// A87 note: this file used to export ShouldAllowMiningOverflowEnter and
	// HandleMiningFactoryEnter, the two halves the entry hooks called. Live testing showed the
	// hooks at 0x71067B / 0x737671 / 0x51A2A7 / 0x51A383 never fired even though their jump
	// bytes were installed, so both functions were removed and the conversion now runs from
	// MiningFactoryTick above. ResolveMiningEntryQuery and the pure rule it feeds are kept and
	// are still what decides the outcome.

	void DrawGroupLabel(TechnoClass* pTechno, Point2D* pLocation, RectangleStruct* pBounds)
	{
		if (!pTechno || !pLocation || !pBounds || !pTechno->Owner)
			return;

		const auto whatAmI = pTechno->WhatAmI();
		if (whatAmI != AbstractType::Infantry && whatAmI != AbstractType::Unit)
			return;

		auto const pExt = TechnoExt::ExtMap.Find(pTechno);
		if (!pExt || pExt->A87_GroupId == NoGroupId)
			return;

		// Group membership is internal information. Show it to the owning player,
		// allies and observers, but do not leak an enemy formation through fog/UI.
		if (!HouseClass::IsCurrentPlayerObserver()
			&& !pTechno->Owner->IsAlliedWith(HouseClass::CurrentPlayer))
		{
			return;
		}

		wchar_t label[0x20];
		swprintf_s(label, L"G%u", pExt->A87_GroupId);

		Point2D position = *pLocation;
		position.X += whatAmI == AbstractType::Infantry ? 13 : 22;
		position.Y -= 12;

		const auto color = Drawing::RGB_To_Int(pTechno->Owner->Color);
		DSurface::Temp->DrawText(label, pBounds, &position, color, 0,
			TextPrintType::FullShadow | TextPrintType::Center);
	}

	void DrawSelectedStatueRanges()
	{
		for (auto const pTechno : TechnoClass::Array)
		{
			auto const pStatue = abstract_cast<BuildingClass*>(pTechno);
			if (!pStatue || !pStatue->IsSelected || !pStatue->IsAlive
				|| pStatue->Health <= 0 || pStatue->InLimbo || !pStatue->Owner)
			{
				continue;
			}

			auto const pTypeExt = BuildingTypeExt::ExtMap.Find(pStatue->Type);
			if (!pTypeExt || !pTypeExt->A87_GroupingEnabled.Get())
				continue;

			const int range = std::max(0, pTypeExt->A87_GroupingRange.Get());
			if (range == 0)
				continue;

			CoordStruct coords = pStatue->GetCenterCoords();
			coords.Z = MapClass::Instance.GetCellFloorHeight(coords);
			Game::DrawRadialIndicator(false, true, coords, pStatue->Owner->Color,
				static_cast<float>(range), false, true);
		}
	}

#ifndef IS_RELEASE_VER
	// DevBuild-only probe for the A8 statue's own firing behaviour (0.8.35 design item
	// P1-1: the statue gained Primary=A87PillGun plus CanPassiveAquire/CanRetaliate).
	// Nothing else can see it: the stagef object dump filters vanilla techno types out,
	// so a fixture victim's health steps are unobservable there, and a static INI gate
	// cannot prove acquisition happens at runtime. It rides the existing
	// TechnoExt::ExtData::OnEarlyUpdate driver (patches/0023) rather than adding a hook,
	// because a wrong DEFINE_HOOK size is exactly what crashed 0.8.34/0.8.35.
	// Logs only on change, so a full run costs a handful of lines.
	void StatueFireProbe(BuildingClass* pStatue)
	{
		struct ProbeState
		{
			int Frames = 0;
			uint32_t LastTargetId = 0;
			int LastHp = -1;
		};

		static std::unordered_map<uint32_t, ProbeState> states;
		auto const pState = &states[pStatue->UniqueID];

		if (++pState->Frames < 15)
			return;

		pState->Frames = 0;

		auto const pTypeExt = BuildingTypeExt::ExtMap.Find(pStatue->Type);
		if (!pTypeExt || !pTypeExt->A87_GroupingEnabled.Get())
			return;

		auto const pTarget = pStatue->Target
			? abstract_cast<TechnoClass*>(pStatue->Target)
			: nullptr;

		const auto statueCoords = pStatue->GetMapCoords();

		if (!pTarget || !pTarget->IsAlive)
		{
			if (pState->LastTargetId != 0)
			{
				AuditLog("[A87] statuefire statue=%s statueId=%u statueCell=(%d,%d) "
					"targetId=%u cleared\n",
					pStatue->Type->ID, pStatue->UniqueID, statueCoords.X, statueCoords.Y,
					pState->LastTargetId);

				pState->LastTargetId = 0;
				pState->LastHp = -1;
			}

			return;
		}

		auto const pTargetType = pTarget->GetTechnoType();
		if (!pTargetType)
			return;

		if (pTarget->UniqueID == pState->LastTargetId && pTarget->Health == pState->LastHp)
			return;

		const auto targetCoords = pTarget->GetMapCoords();

		AuditLog("[A87] statuefire statue=%s statueId=%u statueCell=(%d,%d) target=%s "
			"targetId=%u targetCell=(%d,%d) targetHp=%d targetMax=%d\n",
			pStatue->Type->ID, pStatue->UniqueID, statueCoords.X, statueCoords.Y,
			pTargetType->ID, pTarget->UniqueID, targetCoords.X, targetCoords.Y,
			pTarget->Health, pTargetType->Strength);

		pState->LastTargetId = pTarget->UniqueID;
		pState->LastHp = pTarget->Health;
	}

	// DevBuild-only damage attribution for the A8 statue. StatueFireProbe can only watch
	// its target's health move, which does not prove the statue dealt the hit, and the
	// stagef object dump filters vanilla techno types out entirely. This rides the
	// ReceiveDamage entry hook that patches/0020 already installs (no new hook, no hook
	// size touched), logging the damage handed in plus the victim's health before the
	// hit, so consecutive lines are the statue's own per-shot delta.
	void StatueDamageProbe(TechnoClass* pVictim, TechnoClass* pAttacker, const int* pDamage)
	{
		if (!pVictim || !pAttacker || !pDamage || !pVictim->Owner)
			return;

		auto const pStatue = abstract_cast<BuildingClass*>(pAttacker);
		if (!pStatue || !pStatue->Type)
			return;

		auto const pTypeExt = BuildingTypeExt::ExtMap.Find(pStatue->Type);
		if (!pTypeExt || !pTypeExt->A87_GroupingEnabled.Get())
			return;

		auto const pAttackerType = pAttacker->GetTechnoType();
		auto const pVictimType = pVictim->GetTechnoType();
		const auto statueCoords = pStatue->GetMapCoords();
		const auto victimCoords = pVictim->GetMapCoords();

		AuditLog("[A87] statuedamage statue=%s statueId=%u statueCell=(%d,%d) victim=%s "
			"victimId=%u victimCell=(%d,%d) victimHpBefore=%d damageIn=%d\n",
			pAttackerType ? pAttackerType->ID : "?", pAttacker->UniqueID,
			statueCoords.X, statueCoords.Y,
			pVictimType ? pVictimType->ID : "?", pVictim->UniqueID,
			victimCoords.X, victimCoords.Y, pVictim->Health, *pDamage);
	}
#endif

	// A87.HealthShare (docs/sync-update 7.5 item 34, player 0.8.47). The statue shares
	// health the way the resonance coil shares firepower: no groups at all. Every
	// Interval frames the pulse re-reads its radius and shares across whoever is
	// standing in it at that moment - units that walked in join, units that left stop
	// taking part, nothing is ever written to a formation record. The maths below is
	// the same pool-conserving equal-ratio pass the 0.8.36 playtest validated; only
	// the gate, the cadence and the radius moved from the retired grouping keys onto
	// the statue's own A87.HealthShare.* keys.
	void StatueHealthShareTick(TechnoClass* pStatue)
	{
		if (!pStatue || !pStatue->Owner)
			return;

		auto const pStatueBuilding = abstract_cast<BuildingClass*>(pStatue);
		if (!pStatueBuilding)
			return;

#ifndef IS_RELEASE_VER
		StatueFireProbe(pStatueBuilding);
#endif

		// BuildingTypeExt::ExtMap is keyed by BuildingTypeClass, and GetTechnoType()
		// only hands back the TechnoTypeClass base, so read the type off the building
		// cast above instead of going through the generic accessor.
		auto const pTypeExt = BuildingTypeExt::ExtMap.Find(pStatueBuilding->Type);

		if (!pTypeExt || !pTypeExt->A87_HealthShareEnabled.Get())
			return;
		auto const pExt = TechnoExt::ExtMap.Find(pStatue);
		if (!pExt)
			return;
		int& timer = pExt->A87_State.HealthShareTicks;
		if (!pStatue->IsAlive || pStatue->Health <= 0 || pStatue->InLimbo)
		{
			timer = 0;
			return;
		}

		const int interval = std::max(1, pTypeExt->A87_HealthShareInterval.Get());
		++timer;

		if (timer < interval)
			return;

		timer = 0;

		auto candidates = CollectCandidates(pStatueBuilding, pTypeExt,
			std::max(0, pTypeExt->A87_HealthShareRange.Get()));
		if (candidates.empty())
			return;

		const int64_t poolBefore = HealthPool(candidates, false);
		const size_t memberCount = candidates.size();

		ApplyEqualRatioOnce(candidates);

#ifndef IS_RELEASE_VER
		AuditLog("[A87] healthshare pulse statue=%s id=%u members=%u health=%lld->%lld\n",
			pStatueBuilding->Type->ID, pStatue->UniqueID, static_cast<unsigned int>(memberCount),
			static_cast<long long>(poolBefore),
			static_cast<long long>(HealthPool(candidates, false)));
#endif
	}

	void OnStatuePlaced(BuildingClass* pStatue)
	{
		if (!pStatue || !pStatue->Type)
			return;

		auto const pTypeExt = BuildingTypeExt::ExtMap.Find(pStatue->Type);
		if (!pTypeExt->A87_GroupingEnabled.Get()
			|| pTypeExt->A87_GroupingTrigger.Get() != GroupTrigger::OnGrandOpening)
			return;

		auto const pStatueExt = TechnoExt::ExtMap.Find(pStatue);
		if (pStatueExt->A87_FormationId != NoGroupId)
			return;

		auto candidates = CollectCandidates(pStatue, pTypeExt);
		if (candidates.empty()) {
#ifndef IS_RELEASE_VER
			Debug::Log("[A87] Statue %s (id=%u) found no eligible candidate(s)\n",
				pStatue->Type->ID, pStatue->UniqueID);
			AuditLog("[A87] Statue %s (id=%u) found no eligible candidate(s)\n",
				pStatue->Type->ID, pStatue->UniqueID);
#endif
			return;
		}

		auto groups = Grouping::ClusterMembers(std::move(candidates), pTypeExt->A87_GroupingCapacity.Get());
		if (groups.empty())
			return;

		auto const pScenarioExt = ScenarioExt::Global();
		const uint32_t formationId = pScenarioExt->A87_NextGroupId++;
		pStatueExt->A87_FormationId = formationId;
		const bool equalRatio = pTypeExt->A87_GroupingHealthMode.Get() == GroupHealthMode::EqualRatioOnce;

#ifndef IS_RELEASE_VER
		int memberCount = 0;
		for (auto const& group : groups)
			memberCount += static_cast<int>(group.Members.size());

		Debug::Log("[A87] Statue %s (id=%u) grouped %d candidate(s) into %d group(s), formation=%u\n",
			pStatue->Type->ID, pStatue->UniqueID, memberCount, static_cast<int>(groups.size()), formationId);
		AuditLog("[A87] Statue %s (id=%u) grouped %d candidate(s) into %d group(s), formation=%u\n",
			pStatue->Type->ID, pStatue->UniqueID, memberCount, static_cast<int>(groups.size()), formationId);
#endif

		for (auto& group : groups)
		{
			const uint32_t groupId = pScenarioExt->A87_NextGroupId++;

#ifndef IS_RELEASE_VER
			const int64_t healthBefore = HealthPool(group.Members, false);
#endif

			GroupRecord record {
				groupId,
				formationId,
				pStatue->UniqueID,
				pStatue->Owner->ArrayIndex,
				static_cast<int>(group.TotalValue()),
				{}
			};
			record.Members.reserve(group.Members.size());

			for (auto& member : group.Members)
			{
				DetachMember(member.Object);
				auto const pExt = TechnoExt::ExtMap.Find(member.Object);
				pExt->A87_GroupId = groupId;
				pExt->A87_FormationId = formationId;
				pExt->A87_OriginStatueId = pStatue->UniqueID;
				record.Members.push_back({
					member.ObjectId,
					member.Value,
					static_cast<int>(member.Object->WhatAmI()),
					member.Object->GetTechnoType()->GetArrayIndex()
				});
			}
			pScenarioExt->A87_Groups.push_back(std::move(record));

#ifndef IS_RELEASE_VER
			AuditLog("[A87]   registry group %u house=%d members=%u total=%lld\n",
				groupId, pStatue->Owner->ArrayIndex, static_cast<unsigned int>(group.Members.size()),
				static_cast<long long>(group.TotalValue()));
#endif

			if (equalRatio)
				ApplyEqualRatioOnce(group.Members);

#ifndef IS_RELEASE_VER
			std::string memberIds;
			for (auto const& member : group.Members)
			{
				if (!memberIds.empty())
					memberIds += ',';
				memberIds += std::to_string(member.ObjectId);
			}

			Debug::Log("[A87]   group %u value=%lld health=%lld->%lld members=[%s]\n",
				groupId, static_cast<long long>(group.TotalValue()),
				static_cast<long long>(healthBefore), static_cast<long long>(HealthPool(group.Members, false)),
				memberIds.c_str());
			AuditLog("[A87]   group %u value=%lld health=%lld->%lld members=[%s]\n",
				groupId, static_cast<long long>(group.TotalValue()),
				static_cast<long long>(healthBefore), static_cast<long long>(HealthPool(group.Members, false)),
				memberIds.c_str());
#endif
		}
	}
}

// BuildingClass::Place(bool) owns the engine's grand-opening path. The instance
// marker above makes repeated/capture placement calls idempotent.
DEFINE_HOOK(0x445F80, BuildingClass_Place_A87StatueGrouping, 0x5)
{
	GET(BuildingClass*, pThis, ECX);
	GET_STACK(bool, captured, 0x4);

	if (!captured)
	{
		A87::OnStatuePlaced(pThis);
		// Same event, second mechanic: the A8 admin's on-placement card sweep. It only
		// schedules itself here - the sweep runs a few frames later off the techno update,
		// because a scenario is still creating its infantry records while Place fires.
		A87::OnAdminPlaced(pThis);
	}

	return 0;
}
