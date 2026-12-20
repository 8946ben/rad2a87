#pragma once

#include <cstdint>
#include <vector>

#include <GeneralStructures.h>
#include <Utilities/TemplateDef.h>

class BuildingClass;
class UnitClass;
class TechnoClass;
class FootClass;
class AbstractClass;
class CCINIClass;
class PhobosStreamReader;
class PhobosStreamWriter;

// A87 runtime extension. ext/a87 is the source of truth; build_phobos.ps1
// copies it into the pinned Phobos submodule before building.
extern "C" __declspec(dllexport) const char* A87_ExtensionTag();

namespace A87
{
	constexpr int MemberValueMin = 1;
	constexpr int MemberValueMax = 30;
	constexpr int DefaultGroupCapacity = 30;

	// Each TechnoExt owns its own progress. Scenario-local UniqueIDs can recur
	// after loading an earlier save or starting another game in this process.
	struct InstanceState
	{
		int SwapShots = 0;
		int HealthShareTicks = 0;
		int HealTicks = 0;
		int HostilityTicks = 0;
		int ResonanceTicks = 0;
		int LureTicks = 0;
		bool LureFired = false;
		int AdminDue = -1;
		bool AdminDone = false;
		int CrateTicks = 0;
		std::vector<CellStruct> LiveCrates;

		template<typename Stream>
		void Serialize(Stream& stream)
		{
			stream.Process(SwapShots).Process(HealthShareTicks).Process(HealTicks)
				.Process(HostilityTicks).Process(ResonanceTicks)
				.Process(LureTicks).Process(LureFired)
				.Process(AdminDue).Process(AdminDone)
				.Process(CrateTicks).Process(LiveCrates);
		}
	};

	// A87 mining factory design bounds (docs/28 section 5.1). An A87MM truck is born with
	// five miners (SlavesNumber=5), a factory built directly as A87MMM with none;
	// either way every convertible entrant turns into a miner until DefaultMaxMiners, and
	// only then holds up to DefaultFortressCapacity garrison slots. Conversion therefore
	// precedes garrison.
	constexpr int DefaultFortressCapacity = 15;
	constexpr int FortressCapacityMin = 1;
	constexpr int FortressCapacityMax = 100;
	constexpr int DefaultMaxMiners = 20;

	// 0.8.53 (player) garrison-gun bounds. The floor is what an empty factory sits at: the gun
	// still fires, the shot resolves to zero damage. The ceiling is the one the resonance
	// coil already clamps to, so fifteen garrisoned regulars cannot run away with it.
	constexpr double MinGarrisonFirepower = 0.01;
	constexpr double MaxGarrisonFirepower = 100.0;

	// A87 deploy-heal aura defaults (docs/update_a87_1010 row 5). The design heals in
	// whole seconds, and the engine runs 15 frames per second, so one tick is one
	// second of healing.
	constexpr int DefaultDeployHealRange = 4;
	constexpr int DefaultDeployHealInterval = 15;

	// A87 hit-spawn default threshold (docs/sync-update section 7.4, the A87
	// prototype). The prototype hands out a card every ten hits it takes; the
	// threshold stays a rule value so a future carrier can pick its own cadence.
	constexpr int DefaultHitSpawnThreshold = 10;

	enum class GroupTrigger : int
	{
		OnGrandOpening = 0
	};

	enum class GroupHealthMode : int
	{
		EqualRatioOnce = 0,
		// Same apportionment, but on a pulse instead of at placement. The statue
		// keeps its OnGrandOpening clustering either way; only the health sharing
		// moves onto a timer, so the group keeps re-balancing as it takes losses.
		EqualRatioPeriodic = 1
	};

	constexpr uint32_t NoGroupId = 0;

	struct GroupMemberRecord
	{
		uint32_t ObjectId;
		int MemberValue;
		int ObjectKind;
		int TypeArrayIndex;

		bool Load(PhobosStreamReader& stream, bool registerForChange);
		bool Save(PhobosStreamWriter& stream) const;
	};

	struct GroupRecord
	{
		uint32_t GroupId;
		uint32_t FormationId;
		uint32_t OriginStatueId;
		int HouseIndex;
		int TotalValue;
		std::vector<GroupMemberRecord> Members;

		bool Load(PhobosStreamReader& stream, bool registerForChange);
		bool Save(PhobosStreamWriter& stream) const;
	};

	void OnStatuePlaced(BuildingClass* pStatue);

	// A87.HealthShare (docs/sync-update 7.5 item 34, player 0.8.47): the statue's
	// periodic health-sharing pulse, modelled on the resonance coil. It never groups
	// anything - every Interval frames it re-reads its radius and shares across
	// whoever is standing in it at that moment, the same way the coil re-reads its
	// own reach. Called from TechnoExt::ExtData::OnEarlyUpdate; a type without the
	// Enabled switch costs one map lookup per tick and nothing else.
	void StatueHealthShareTick(TechnoClass* pStatue);
	// docs/sync-update 7.5 item 36 (player 0.8.48, reworked 0.8.51): the engine's own
	// "Short Game" checkbox is what decides whether a side is eliminated once its last
	// building is destroyed, and it already treats a mobile base as a building.
	// rulesmd seeds that checkbox to yes but the live session had it off, which is why
	// sessions outlived the fight; 0.8.48's own polled judge answered that with a scan
	// that also ended matches with both sides still standing. This pulse pins
	// Unsorted::ShortGame on and leaves every defeat to the engine's event-driven pass.
	void EnsureShortGameTick();
	void DetachMember(TechnoClass* pTechno);
	void ValidateMember(TechnoClass* pTechno);

	// Per-tick A87 mining-factory driver. Called from TechnoExt::ExtData::OnEarlyUpdate, the
	// same place ValidateMember is called from, because that path is proven to run on the live
	// engine while the entry hooks at 0x71067B / 0x51A383 never fired on it. It does two things
	// on one call site: it keeps the deployed form's garrison gun worth the sum of whoever is
	// inside (0.8.53), and it lets a convertible infantry board normally (the open fortress has
	// free slots, so vanilla allows it) and then, on the following tick, consumes it into the
	// SlaveManager roster as long as the miner cap is not reached - a recruit into the factory's
	// basic A87MINER, a blue or yellow card into its graded miner named by
	// A87.MiningFactory.MinerType. Once the cap is reached the infantry simply stays aboard as an
	// ordinary fortress occupant, which is exactly the design in docs/28 sections 1 and 5.2.
	void MiningFactoryTick(TechnoClass* pTechno);

	// Forgets the statue the members were grouped by. Called when the statue is
	// destroyed so a later object reusing its UniqueID cannot inherit the safe zone.
	void DetachStatue(uint32_t statueId);

	// True for types that join A87 cross-group friendly fire (A87.GroupCombat=yes).
	// Everything else keeps the engine default of never treating an ally as a target.
	bool IsGroupCombatUnit(TechnoClass* pTechno);

	// Narrows the permission that the A87.GroupCombat/AttackFriendlies pair grants to
	// the manual order path: an allied target may be kept only when the two sides sit
	// in different small groups and neither is still under a statue's protection.
	bool IsValidCrossGroupTarget(TechnoClass* pAttacker, TechnoClass* pTarget);

	// The engine transplants only the SlaveManager when an A87 mining factory switches between
	// its A87MM vehicle and A87MMM building form: UnitClass::Deploy and BuildingClass::Mission_Selling
	// both funnel through the same hand-over code, which moves the SlaveManager (so the miner roster
	// survives) but neither Passengers nor Occupants. The fortress garrison is therefore carried
	// across by hand at those two hand-over points, while both objects are still alive.
	void CarryGarrisonIntoVehicle(BuildingClass* pBuilding, UnitClass* pUnit);
	void CarryGarrisonIntoBuilding(UnitClass* pUnit, BuildingClass* pBuilding);

	// Executes rank-dependent death and kill reinforcement plans once per victim.
	// Called from the existing TechnoClass::RegisterDestruction hook while victim,
	// killer, coordinates and veterancy are still valid.
	void OnTechnoDestroyed(TechnoClass* pVictim, TechnoClass* pKiller);

	// Counts one received hit on a type carrying A87.HitSpawn.Enabled and hands out
	// that type's rank card once the threshold is reached. Called from the
	// TechnoClass::ReceiveDamage entry hook; a type without the switch is ignored
	// before it ever takes a counter, so ordinary units are untouched.
	void OnTechnoDamaged(TechnoClass* pVictim, TechnoClass* pAttacker);

	// Clamp only lethal promotion shots after armor and minimum-damage rounding.
	void LimitPromotionDamage(TechnoClass* pVictim, TechnoClass* pAttacker, int& damage);

	// A87 deferred cloning (docs/sync-update section 7.3, the production centre).
	// The vanilla cloning vat hands the free copy over the moment its twin leaves
	// the barracks. This one keeps the copy on the building instead and pays the
	// whole buffer out when the building itself is destroyed or sold; every released
	// unit comes out at A87.DeferredCloning.Rank and, by default, under the neutral
	// house. A87.DeferredCloning.Rank counts engine levels, where 1 is the level the
	// design docs call "1 级 / 老兵" and 0 is a fresh rookie.
	constexpr int DefaultDeferredCloneRank = 1;

	// docs/sync-update 7.4 defaults, in engine frames (15 per second). The signal
	// device sweeps often so newly spawned cards are pulled quickly; the resonance
	// coil pulses on the designed thirty-second cadence.
	constexpr int DefaultNeutralLureInterval = 75;
	constexpr int DefaultResonanceInterval = 450;

	// docs/sync-update 7.5 item 21. The mutual-hostility pulse shares the signal
	// device's five-second cadence: it is a reaction delay, not a behaviour change.
	constexpr int DefaultNeutralHostilityInterval = 75;

	// docs/sync-update 7.5 item 23. How long a freshly placed A8 admin waits before it
	// sweeps for neutral cards to subvert. Not a feel number - BuildingClass::Place runs
	// while a scenario is still creating its [Infantry] records, so a sweep issued in the
	// same frame would look at an empty map and silently convert nothing.
	constexpr int DefaultAdminOnBuildDelay = 30;

	// The statue's periodic health-sharing pulse shares the resonance coil's
	// thirty-second cadence, in the same engine frames.
	constexpr int DefaultGroupingHealthInterval = 450;

	// docs/sync-update 7.5 item 34 (0.8.47): the group-free health-share defaults -
	// same thirty-second cadence and the same ten-cell reach the old grouping used.
	constexpr int DefaultHealthShareInterval = 450;
	constexpr int DefaultHealthShareRange = 10;

	// docs/sync-update 7.5 item 32 (player, 0.8.46): the cartoonist drops one crate
	// inside its range every ten seconds. The kind is the engine's Powerup enum,
	// 0 = Money. 0.8.52 adds a cap on how many of its own crates may sit uncollected
	// at once, so a long-lived cartoonist cannot walk the map up to the engine's
	// CrateRules CrateMaximum.
	constexpr int DefaultCrateSpawnerInterval = 150;
	constexpr int DefaultCrateSpawnerRange = 10;
	constexpr int DefaultCrateSpawnerKind = 0;
	constexpr int DefaultCrateSpawnerMaxLive = 5;

	// Per-tick crate driver for the cartoonist. Called from
	// TechnoExt::ExtData::OnEarlyUpdate like every other building mechanic; a type
	// without A87.CrateSpawner.Enabled costs one map lookup per tick and nothing
	// else. Crates are neutral pickups, whoever walks over one keeps it.
	void CrateSpawnerTick(TechnoClass* pBuilding);

	// Appends one entry to the owning house's production-centre buffer. Called from
	// the HouseClass::UnitFromFactory hook, so it only ever sees real factory
	// output; units created by A87's own spawn paths never come through that path
	// and therefore cannot feed the buffer back into itself.
	void OnUnitProduced(TechnoClass* pProduced);

	// Releases one building's buffer. Idempotent: the buffer is moved out before the
	// units are created, so the destruction path and the removal path can both call
	// it and whichever runs second does nothing.
	void ReleaseDeferredClones(TechnoClass* pBuilding);

	// Fanchuan primary-hit effect. Only two live, non-allied ground FootClass
	// objects may exchange cells; buildings, aircraft and transported units are
	// deliberately rejected.
	void TrySwapPositions(TechnoClass* pSource, AbstractClass* pTarget);

	// Tactical UI feedback: assigned infantry/vehicles show their group id above
	// the upper-right corner, and selecting a statue shows its grouping radius.
	void DrawGroupLabel(TechnoClass* pTechno, Point2D* pLocation, RectangleStruct* pBounds);
	void DrawSelectedStatueRanges();

	// Applies the reserved map section [A87.TechnoOverrides] to the named TechnoTypes
	// while the scenario loads. A case map cannot change a shipped TechnoType any other
	// way, and shipped rules must stay untouched, so this is the only place a Stage-F
	// map may turn on target acquisition for the Fanchuan. See A87MapOverrides.cpp.
	void ApplyMapTechnoOverrides(CCINIClass* pINI);

#ifndef IS_RELEASE_VER
	// DevBuild-only FC06 harness driver (docs/44 stage C): called once per early
	// update from TechnoExt::ExtData::OnEarlyUpdate. One-shot per scenario; a map
	// arms it with [A87.Debug] Fc06Harness=yes. See A87MapOverrides.cpp.
	void Fc06HarnessTick();

	// Appends one formatted line to a87-grouping.log, the audit trail the reinforcement
	// and position-swap paths already write to. DevBuild only.
	void AuditLog(const char* format, ...);

	// DevBuild-only A8 statue damage attribution (0.8.35 P1-1). Called from the
	// ReceiveDamage entry hook patches/0020 already installs; logs the damage handed in
	// plus the victim's health before the hit, but only when the attacker is an
	// A87.Grouping.Enabled building, i.e. the statue. No new hook, no hook size touched.
	void StatueDamageProbe(TechnoClass* pVictim, TechnoClass* pAttacker, const int* pDamage);
	void SnipeDamageProbe(TechnoClass* pVictim, TechnoClass* pAttacker, int damage);
#endif
}

namespace detail
{
	template <>
	inline bool read<A87::GroupTrigger>(A87::GroupTrigger& value, INI_EX& parser, const char* pSection, const char* pKey)
	{
		if (parser.ReadString(pSection, pKey))
		{
			if (_strcmpi(parser.value(), "ongrandopening") == 0)
			{
				value = A87::GroupTrigger::OnGrandOpening;
				return true;
			}

			Debug::INIParseFailed(pSection, pKey, parser.value(), "Expected an A87 grouping trigger");
			return false;
		}

		return false;
	}

	template <>
	inline bool read<A87::GroupHealthMode>(A87::GroupHealthMode& value, INI_EX& parser, const char* pSection, const char* pKey)
	{
		if (parser.ReadString(pSection, pKey))
		{
			if (_strcmpi(parser.value(), "equalratioonce") == 0)
			{
				value = A87::GroupHealthMode::EqualRatioOnce;
				return true;
			}

			if (_strcmpi(parser.value(), "equalratioperiodic") == 0)
			{
				value = A87::GroupHealthMode::EqualRatioPeriodic;
				return true;
			}

			Debug::INIParseFailed(pSection, pKey, parser.value(), "Expected an A87 grouping health mode");
			return false;
		}

		return false;
	}
}
