#include <Ext/A87/A87Ext.h>
#include <Ext/A87/A87Mechanics.h>

#include <CCINIClass.h>
#include <CellClass.h>
#include <BombListClass.h>
#include <OverlayTypeClass.h>
#include <BuildingClass.h>
#include <FootClass.h>
#include <HouseClass.h>
// 0.8.28 (docs/update_a87_1010): the new-unit fixtures read the broadcaster's
// deployed state (InfantryClass::IsDeployed) and order its deploy mission.
#include <InfantryClass.h>
#include <MapClass.h>
// 0.8.42: the role-list reading walks RulesClass's own building lists.
#include <RulesClass.h>
// 0.8.41: the superweapon probe reads the house's SuperClass list.
#include <SuperClass.h>
#include <SuperWeaponTypeClass.h>
#include <TechnoClass.h>
#include <TechnoTypeClass.h>
#include <UnitClass.h>
#include <Unsorted.h>
#include <WeaponTypeClass.h>

#include <Helpers/Macro.h>

#include <Ext/Techno/Body.h>
#include <Ext/TechnoType/Body.h>
#include <Ext/WeaponType/Body.h>

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

// 0.8.21: StageFLogModuleBases walks this process's own module list so a fatal
// address can be resolved to "module + offset" (docs/71 section 5).
#include <TlHelp32.h>

#ifndef IS_RELEASE_VER
// Input diagnostic (docs/43 stage 2): every 500ms log what this process perceives of
// the mouse - cursor position, button states, foreground window class - so injected
// input delivery can be verified from the game's own perspective.
//
// DevBuild-only in code and in lifetime (docs/44 stage A, findings R1/R3): AuditLog
// does not exist in Release, so the whole machinery lives behind IS_RELEASE_VER here.
// The timer registers only when the loaded map explicitly opts in via
// [A87.Debug] InputDiag=yes (default off: normal sessions never write inputdiag
// lines), the timer id is kept so every registration first kills the previous timer,
// and reloading scenarios in one process can therefore never stack a second 2Hz
// stream. There is no scenario-unload hook wired up: the kill-on-register invariant
// is what keeps the process at exactly one live timer.
namespace
{
	void CALLBACK A87InputDiagTimerProc(HWND, UINT, UINT_PTR, DWORD)
	{
		static int tick = 0;
		POINT pt {};
		if (!GetCursorPos(&pt))
			return;
		const bool left = (GetAsyncKeyState(VK_LBUTTON) & 0x8000) != 0;
		const bool right = (GetAsyncKeyState(VK_RBUTTON) & 0x8000) != 0;
		const HWND foreground = GetForegroundWindow();
		char className[64] {};
		if (foreground)
			GetClassName(foreground, className, 64);
		A87::AuditLog("[A87] inputdiag tick=%d cursor=(%d,%d) l=%d r=%d fg=%s\n",
			++tick, pt.x, pt.y, left ? 1 : 0, right ? 1 : 0, className);
	}

	UINT_PTR A87InputDiagTimerId = 0;

	void A87RegisterInputDiagTimer(CCINIClass* pINI)
	{
		if (A87InputDiagTimerId != 0)
		{
			KillTimer(nullptr, A87InputDiagTimerId);
			A87InputDiagTimerId = 0;
		}

		if (!pINI || !pINI->ReadBool("A87.Debug", "InputDiag", false))
			return;

		A87InputDiagTimerId = SetTimer(nullptr, 0, 500, A87InputDiagTimerProc);
		if (A87InputDiagTimerId != 0)
			A87::AuditLog("[A87] inputdiag registered interval=500ms\n");
	}

	// ---- FC06 invalid-target harness (docs/44 stage C) --------------------------
	//
	// A map carrying [A87.Debug] Fc06Harness=yes arms a one-shot DevBuild harness
	// that deterministically exercises the swap gate against an invalid target
	// state. Once the scenario has run Fc06Delay frames it injects one of three
	// states into the designated target - limbo, a borrowed Transporter pointer,
	// or zero health - logs the full state (type/id/cell/flags), then calls the
	// real A87::TrySwapPositions entry Fc06Rounds*3 times so the existing 1-in-3
	// cadence produces exactly Fc06Rounds attempts, all inside this single frame
	// (docs/44 C2: state confirmation and the swap entry share one frame).
	// Fields that can be restored safely are restored afterwards, and the
	// before/after coordinates in the log prove whether any exchange slipped
	// through. A map without the section never arms the harness; this is test
	// instrumentation, not a rule.
	struct Fc06HarnessConfig
	{
		bool Enabled = false;
		bool Done = false;
		int DelayFrames = 60;
		int Rounds = 10;
		char Mode[16] = "limbo";        // limbo | transport | kill
		char SourceTypeId[64] = "A87FC";
		char TargetTypeId[64] = "E1";
		char TransportTypeId[64] = "FTRK";
	};

	Fc06HarnessConfig g_fc06;

	void Fc06ReadConfig(CCINIClass* pINI)
	{
		g_fc06 = {};
		if (!pINI || !pINI->ReadBool("A87.Debug", "Fc06Harness", false))
			return;

		g_fc06.Enabled = true;
		pINI->ReadString("A87.Debug", "Fc06Mode", "limbo", g_fc06.Mode, 16);
		pINI->ReadString("A87.Debug", "Fc06SourceType", "A87FC", g_fc06.SourceTypeId, 64);
		pINI->ReadString("A87.Debug", "Fc06TargetType", "E1", g_fc06.TargetTypeId, 64);
		pINI->ReadString("A87.Debug", "Fc06TransportType", "FTRK", g_fc06.TransportTypeId, 64);
		g_fc06.DelayFrames = pINI->ReadInteger("A87.Debug", "Fc06Delay", 60);
		g_fc06.Rounds = pINI->ReadInteger("A87.Debug", "Fc06Rounds", 10);
	}

	FootClass* Fc06FindUnit(const char* pTypeId)
	{
		for (auto const pTechno : TechnoClass::Array)
		{
			auto const pFoot = abstract_cast<FootClass*>(pTechno);
			if (!pFoot || !pFoot->IsAlive || pFoot->Health <= 0 || pFoot->InLimbo)
				continue;

			auto const pType = pFoot->GetTechnoType();
			if (pType && pType->ID && _strcmpi(pType->ID, pTypeId) == 0)
				return pFoot;
		}

		return nullptr;
	}

	void Fc06LogTargetState(const char* pPhase, FootClass* pTarget)
	{
		const auto cell = CellClass::Coord2Cell(pTarget->GetCoords());
		A87::AuditLog("[A87] fc06 %s target=%s id=%u cell=(%d,%d) IsAlive=%d Health=%d InLimbo=%d Transporter=%p\n",
			pPhase,
			pTarget->GetTechnoType() && pTarget->GetTechnoType()->ID ? pTarget->GetTechnoType()->ID : "none",
			pTarget->UniqueID, cell.X, cell.Y,
			pTarget->IsAlive ? 1 : 0, pTarget->Health,
			pTarget->InLimbo ? 1 : 0,
			static_cast<void*>(pTarget->Transporter));
	}

	void Fc06Execute()
	{
		auto const pSource = Fc06FindUnit(g_fc06.SourceTypeId);
		auto const pTarget = Fc06FindUnit(g_fc06.TargetTypeId);
		if (!pSource || !pTarget)
		{
			A87::AuditLog("[A87] fc06 harness aborted reason=%s%s%s\n",
				pSource ? "" : " source",
				(!pSource && !pTarget) ? " +" : "",
				pTarget ? "" : " target");
			return;
		}

		const auto sourceCellBefore = CellClass::Coord2Cell(pSource->GetCoords());
		const auto targetCellBefore = CellClass::Coord2Cell(pTarget->GetCoords());
		Fc06LogTargetState("baseline", pTarget);

		// Inject the requested invalid state. transport borrows a live vehicle for
		// the Transporter field only - that field is exactly what the guard reads,
		// and the borrowed value is cleared again right after the rounds.
		const char* mode = g_fc06.Mode;
		FootClass* pBorrowedVehicle = nullptr;
		const int savedHealth = pTarget->Health;

		if (_strcmpi(mode, "transport") == 0)
		{
			auto const pVehicle = Fc06FindUnit(g_fc06.TransportTypeId);
			if (!pVehicle)
			{
				A87::AuditLog("[A87] fc06 harness missing transport type %s - falling back to limbo\n",
					g_fc06.TransportTypeId);
				mode = "limbo";
			}
			else
			{
				pBorrowedVehicle = pVehicle;
				pTarget->Transporter = pVehicle;
			}
		}

		if (_strcmpi(mode, "limbo") == 0)
			pTarget->Limbo();
		else if (_strcmpi(mode, "kill") == 0)
			pTarget->Health = 0;

		Fc06LogTargetState("injected", pTarget);

		// Three calls per attempt: the first two only advance the cadence counter,
		// the third reaches the gate. No attempt may exchange anything, so all of
		// them run against the same injected state on the same frame.
		const int calls = g_fc06.Rounds * 3;
		for (int i = 0; i < calls; ++i)
			A87::TrySwapPositions(pSource, pTarget);

		const auto sourceCellAfter = CellClass::Coord2Cell(pSource->GetCoords());
		const auto targetCellAfter = CellClass::Coord2Cell(pTarget->GetCoords());
		Fc06LogTargetState("after", pTarget);
		A87::AuditLog("[A87] fc06 harness done mode=%s rounds=%d calls=%d sourceCell=(%d,%d)->(%d,%d) targetCell=(%d,%d)->(%d,%d)\n",
			mode, g_fc06.Rounds, calls,
			sourceCellBefore.X, sourceCellBefore.Y, sourceCellAfter.X, sourceCellAfter.Y,
			targetCellBefore.X, targetCellBefore.Y, targetCellAfter.X, targetCellAfter.Y);

		if (pBorrowedVehicle)
			pTarget->Transporter = nullptr;

		if (_strcmpi(mode, "kill") == 0)
			pTarget->Health = savedHealth;
	}

	// ---- Remaining Stage-F deterministic runtime harness -----------------------
	//
	// Every formal remaining-case map carries [A87.TestCase] Id=... . In DevBuild
	// only, that opt-in enables evidence snapshots and the few actions that cannot be
	// delivered reliably through this machine's injected right mouse button. Normal
	// maps have no section; Release compiles this entire block out. The harness calls
	// the same engine/runtime entries as the UI (Capture mission, CanBuild, selection
	// gate, weapon detonation and OnStatuePlaced) instead of reimplementing outcomes.
	struct StageFCaseHarnessConfig
	{
		bool Enabled = false;
		bool BaselineLogged = false;
		bool ActionDone = false;
		bool MidLogged = false;
		bool FinalLogged = false;
		// 0.8.23: A87 mining harness (min-* cases). It only stages an initial state,
		// issues the engine's own Enter/Deploy orders and reads state -- the conversion
		// itself still comes from A87::MiningFactoryTick through the real enter chain.
		bool MiningMidLogged = false;
		bool MiningLateLogged = false;
		// The harness tick runs once per techno per frame (patches/0017), so the
		// periodic mining snapshot would otherwise be written once per live object.
		// Guard it to one write per frame; the old 88x duplication produced a 30 MB
		// log whose slow scan blocked the file and could swallow the stop marker.
		int MiningLastTickLogged = -1;
		bool MiningDeployDone = false;
		bool MiningDeployLogged = false;
		// 0.8.24: batch delivery for the multi-entrant cases (MIN-V04/MIN-M06a/
		// MIN-M06b). The harness still issues only the engine's own Mission::Enter
		// order, once per entrant, spaced out so each one boards before the next is
		// ordered; it never writes SlaveCount/SlaveNodes/Occupants/Passengers.
		int MiningBatchTarget = 0;    // entrants to deliver (0 = single-order mode)
		int MiningBatchSent = 0;
		int MiningBatchFrame = 0;     // frame of the last issued order
		bool MiningBatchDone = false;
		int MiningDamageCount = 0;    // managed miners to kill after the batch
		int MiningDamageAfter = 0;    // entrant count that must be reached first
		bool MiningDamageDone = false;
		int MiningDamageFrame = 0;    // frame at which the kill order fires
		// 0.8.25: MIN-M06a/MIN-M06b need the roster boarded in a no-ore staging
		// area (the packed A87MM vehicle -- the only proven boarding path), then a
		// legal move order to carry it onto ore so the engine deploys the A87MMM
		// building and the limbo slaves materialise and harvest. MinMove{X,Y} is
		// factory A's destination; MinMoveBX/BY is factory B's (MIN-M06b). All -1
		// keeps every earlier map on the pre-0.8.25 path.
		int MiningMoveX = -1;
		int MiningMoveY = -1;
		int MiningMoveBX = -1;
		int MiningMoveBY = -1;
		bool MiningDeliveryDone = false;
		bool MiningMoveLogged = false;
		bool MiningExpandLogged = false;
		int MiningKillAtFrame = -1;   // kill fires once the deployed roster settles
		int MiningPostDamageAt = -1;  // a few frames after the kill so the node
		                              // state (Dead/Respawning) has actually updated
		bool MiningPostDamageLogged = false;
		// MIN-M06b gives the two factories different roster sizes so "two
		// independent counts" is a fact, not two equal halves. MiningBatchTarget
		// is factory A's count; MiningBatchTargetB (0 = none) is factory B's.
		int MiningBatchTargetB = 0;
		int MiningSentA = 0;
		int MiningSentB = 0;
		// Entrants already given their one legal Enter order, so a unit still
		// walking to the factory is never re-ordered before it boards.
		unsigned MiningOrderedIds[64] {};
		int MiningOrderedCount = 0;
		// 0.8.26: MIN-M05 player-build mode. The player really produces and places
		// a mining factory (A87MMM directly, or an A87MM it deploys); the harness
		// issues NO order of its own. It only watches for the player's factory to
		// appear, records that it started with an empty roster (slaveCount=0), then
		// reads the engine's own conversion, harvest and income evidence. This is
		// what makes MIN-M05 a "player-built factory" result instead of the map
		// pre-placement the other min-* cases use.
		bool MiningM05 = false;
		bool MiningM05Appeared = false;
		unsigned MiningM05FactoryId = 0;
		int MiningM05BaseFunds = 0;
		bool MiningM05ConvertLogged = false;
		bool MiningM05IncomeLogged = false;
		bool MiningM05Done = false;
		// 0.8.27: MIN-V05 permission fixture. The harness issues the engine's own
		// Mission::Enter from a fixed set of non-A87 infantry (a same-owner occupier
		// and two enemy samples) plus one A87N control onto the factory, then reads
		// which of them actually converted. It never writes a container; the only
		// conversion still comes from MiningFactoryTick consuming a boarded entrant.
		bool MiningV05 = false;
		int MiningV05Count = 0;
		unsigned MiningV05Ids[16] {};
		// 0.8.27: MIN-V06 "disturb the conversion in progress". The harness orders
		// one A87N's Enter and, in the very same tick, a player-level Move order on
		// the still-packed A87MM, so the disturbance provably lands inside the
		// enter/convert window (the convert log line can only appear later).
		bool MiningV06 = false;
		// 0.8.53 (player's report "cards still cannot enter the mining truck"): the
		// click-path legality read. The engine decides whether a click on a transport
		// means "enter" by asking the pair the radio query QueryCanEnter - that is what
		// Phobos' own mouse-action hook does (Ext/Building/Hooks.Grinding.cpp), and it is
		// the gate a player hits. The harness' QueueMission(Mission::Enter) does NOT pass
		// through it, which is exactly why min-m07 could convert cards that the player
		// cannot board. This probe only asks and logs; it never writes a container.
		bool MiningEnterProbe = false;
		bool MiningEnterProbePre = false;
		bool MiningEnterProbePost = false;
		// 0.8.27 MIN-P01 "roster survives the form round-trip". When the roster
		// completes (slaveCount == MinBatch) the harness triggers the deploy with
		// the engine's own UnitClass::TryToDeploy (the deploy-button command; user
		// decision docs/81 section 3.4 Q1), then passively logs every
		// vehicle<->building transition with the live slaveCount so the verifier
		// can prove the count survives the deploy and the engine's own no-ore
		// undeploy without ever writing the roster itself.
		bool MiningP01 = false;
		bool MiningP01Deployed = false;
		bool MiningP01FormSeen = false;
		bool MiningP01WasBuilding = false;
		// 0.8.27 MIN-V03 "the surplus garrison really fires". Once the roster is
		// complete the fixture only watches: it locks the enemy sample parked
		// beside the packed A87MM and samples its health every 30 frames. The
		// garrison rides the open top with its own Crash weapon, so a falling
		// enemy health is the accepted evidence (user decision docs/81 3.4 Q4).
		// If nothing has fired by the arm frame the fixture falls back to the
		// player's own command -- SetTarget + Mission::Attack on the factory --
		// and logs that it did.
		bool MiningV03 = false;
		unsigned MiningV03TargetId = 0;
		int MiningV03BaseHp = 0;
		int MiningV03LastFrame = 0;
		int MiningV03ArmFrame = 0;
		bool MiningV03Ordered = false;
		// 0.8.27 MIN-B05: the deployed A87MMM must keep its manager and its
		// mining behaviour through damage, through a blackout (the case map
		// removes every A87POWER, so the house runs at a power deficit -- user
		// decision docs/81 3.4 Q2: a blackout is expected to have no effect on
		// A87MMM) and through an engineer repair (user decision Q3: the repair
		// is done by a real A87ENGINEER, ordered with the engine's own
		// Mission::Capture -- the same entry the proven e-repair case uses).
		bool MiningB05 = false;
		bool MiningB05Seen = false;
		bool MiningB05BlackoutDone = false;
		bool MiningB05BlackoutLogged = false;
		bool MiningB05Damaged = false;
		bool MiningB05PostLogged = false;
		bool MiningB05RepairOrdered = false;
		bool MiningB05RepairLogged = false;
		int MiningB05ArmFrame = 0;
		int MiningB05PostAt = 0;
		int MiningB05BlackoutFrame = 0;
		int MiningB05LastLog = 0;
		int MiningB05HpBefore = 0;
		int MiningB05HpDamaged = 0;
		int MiningB05HpBlackout = 0;
		// 0.8.27: a case may cap its own final frame (0 = use the case default), so
		// the shorter new fixtures do not have to wait out the 4800-frame window.
		int MiningFinalFrame = 0;
		// 0.8.28 (docs/update_a87_1010): the five new-unit mechanics fixtures
		// (rows 5-9). Each one only stages a starting state, issues the engine's own
		// command (Mission::Unload for the broadcaster's deploy, Mission::Attack for
		// the sniper, Mission::Capture for the spy infiltration) or one engine
		// weapon detonation for the Tanya kills, and then reads state. Nothing here
		// ever writes a heal, a conversion, an unlock or a spawned card -- those all
		// come from A87Mechanics.cpp / A87Ext.cpp through the real engine paths.
		bool NewUnits = false;
		bool NewUnitsOrdered = false;
		// One sample stream per case, spaced so the whole run produces a readable
		// log while a mid-window target change (the neutral card re-acquiring) is
		// still caught.
		int NewUnitsSamplePeriod = 120;
		int NewUnitsLastSample = -100000;
		// a87-spy-unlock: the pre-infiltration answer is logged with the order, the
		// post one the first frame the engine really reports the type buildable.
		bool NewUnitsSpyUnlocked = false;
		// Watched object ids, filled by the order (ids[0] is the unit under test).
		unsigned NewUnitsIds[8] {};
		int NewUnitsIdCount = 0;
		// 0.8.40 (docs/sync-update 7.5 item 26): sample the buildability table at every
		// dump phase as well. A case that loses a BuildLimit=1 unit has to show the slot
		// coming back, and the interesting reading is the one after the loss - not the one
		// the action frame happens to catch.
		bool BuildabilityTrack = false;
		// 0.8.41: the same for the house's superweapon list and power budget, so a "the
		// button does nothing" report can be split into never-granted / still-charging /
		// no-power without a screenshot of the sidebar.
		bool SuperWeaponTrack = false;
		// 0.8.42: read every rules role list back through the engine's own lookup for every
		// house. That is the data the AI base plan dereferences without a null check, and an
		// A87 house that cannot answer for a list is player's crash.
		bool RoleListTrack = false;
		char CaseId[64] {};
	};

	StageFCaseHarnessConfig g_stageFCase;

	bool StageFTypeIsRelevant(const char* pTypeId)
	{
		if (!pTypeId)
			return false;

		if (std::strncmp(pTypeId, "A87", 3) == 0)
			return true;

		// 0.8.18: the engineer bridge/disarm cases observe the repair hut and the
		// bomb carrier, so both have to reach the object dump. docs/65 recorded
		// their absence as the reason those cases were UNTESTED.
		// 0.8.21: IVAN joins them because the disarm fixture's bomb now comes from
		// a real Crazy Ivan, and "the planter is still alive and where it went"
		// is part of the evidence.
		return _strcmpi(pTypeId, "MTNK") == 0
			|| _strcmpi(pTypeId, "INIT") == 0
			|| _strcmpi(pTypeId, "IVAN") == 0
			|| _strcmpi(pTypeId, "NAPOWR") == 0
			|| _strcmpi(pTypeId, "ATESLA") == 0
			|| _strcmpi(pTypeId, "ZEP") == 0
			|| _strcmpi(pTypeId, "HORV") == 0
			|| _strcmpi(pTypeId, "CABHUT") == 0;
	}

	const char* StageFOwnerId(TechnoClass* pTechno)
	{
		return pTechno && pTechno->Owner && pTechno->Owner->Type
			? pTechno->Owner->Type->ID
			: "none";
	}

	TechnoClass* StageFFindTechno(const char* pTypeId, const char* pOwnerId,
		short cellX = -1, short cellY = -1)
	{
		for (auto const pTechno : TechnoClass::Array)
		{
			if (!pTechno || !pTechno->IsAlive || pTechno->Health <= 0 || pTechno->InLimbo)
				continue;

			auto const pType = pTechno->GetTechnoType();
			if (!pType || !pType->ID || _strcmpi(pType->ID, pTypeId) != 0)
				continue;

			if (pOwnerId && _strcmpi(StageFOwnerId(pTechno), pOwnerId) != 0)
				continue;

			if (cellX >= 0 && cellY >= 0)
			{
				const auto cell = CellClass::Coord2Cell(pTechno->GetCoords());
				if (cell.X != cellX || cell.Y != cellY)
					continue;
			}

			return pTechno;
		}

		return nullptr;
	}

	// A87 admin mind-control filter fixture (docs/sync-update section 4). A map that
	// carries [A87.Debug] AdminFilterHarness=yes runs a scripted pass over the three
	// claims the 0.8.37 change rests on: the tower must not auto-acquire a non-A87
	// target, a forced attack order against one must be refused where the link is
	// created, and the same order against a neutral A87 card must still succeed. Every
	// step uses an engine-native command (SetTarget + Mission::Attack) and reads state
	// back; the harness never writes a link, an owner or a count.
	struct AdminFilterConfig
	{
		bool Enabled = false;
		bool Done = false;
		int DelayFrames = 120;
		int NextFrame = 0;
		int Stage = 0;
		int Samples = 0;
		char TowerTypeId[64] = "A87ADMIN";
		char FriendTypeId[64] = "A87BLUE";
		char EnemyTypeId[64] = "E1";
		// Once the tower links the card its owner flips to ours, so every stage after
		// the first has to re-resolve by UniqueID rather than by owner+type.
		unsigned TowerId = 0u;
		unsigned FriendId = 0u;
		unsigned EnemyId = 0u;
	};

	AdminFilterConfig g_adminFilter;

	void AdminFilterReadConfig(CCINIClass* pINI)
	{
		g_adminFilter = {};
		if (!pINI || !pINI->ReadBool("A87.Debug", "AdminFilterHarness", false))
			return;

		g_adminFilter.Enabled = true;
		pINI->ReadString("A87.Debug", "AdminFilterTowerType", "A87ADMIN",
			g_adminFilter.TowerTypeId, 64);
		pINI->ReadString("A87.Debug", "AdminFilterFriendType", "A87BLUE",
			g_adminFilter.FriendTypeId, 64);
		pINI->ReadString("A87.Debug", "AdminFilterEnemyType", "E1",
			g_adminFilter.EnemyTypeId, 64);
		g_adminFilter.DelayFrames = pINI->ReadInteger("A87.Debug", "AdminFilterDelay", 120);
	}

	const char* AdminFilterTargetId(TechnoClass* pTechno, unsigned& targetId)
	{
		auto const pTarget = pTechno ? abstract_cast<TechnoClass*>(pTechno->Target) : nullptr;
		auto const pType = pTarget ? pTarget->GetTechnoType() : nullptr;
		targetId = pTarget ? pTarget->UniqueID : 0u;
		return pType && pType->ID ? pType->ID : "none";
	}

	TechnoClass* AdminFilterFindById(unsigned id)
	{
		if (!id)
			return nullptr;

		for (auto const pTechno : TechnoClass::Array)
		{
			if (pTechno && pTechno->UniqueID == id && pTechno->IsAlive && pTechno->Health > 0
				&& !pTechno->InLimbo)
				return pTechno;
		}

		return nullptr;
	}

	void AdminFilterOrderAttack(TechnoClass* pTower, TechnoClass* pTarget)
	{
		pTower->SetTarget(pTarget);
		pTower->QueueMission(Mission::Attack, true);
	}

	void AdminFilterTickInternal()
	{
		if (!g_adminFilter.Enabled || g_adminFilter.Done)
			return;

		const int frame = Unsorted::CurrentFrame;
		if (frame < g_adminFilter.DelayFrames || frame < g_adminFilter.NextFrame)
			return;

		auto const pTower = g_adminFilter.TowerId
			? AdminFilterFindById(g_adminFilter.TowerId)
			: StageFFindTechno(g_adminFilter.TowerTypeId, nullptr);
		auto const pFriend = g_adminFilter.FriendId
			? AdminFilterFindById(g_adminFilter.FriendId)
			: StageFFindTechno(g_adminFilter.FriendTypeId, nullptr);
		auto const pEnemy = g_adminFilter.EnemyId
			? AdminFilterFindById(g_adminFilter.EnemyId)
			: StageFFindTechno(g_adminFilter.EnemyTypeId, nullptr);
		if (!pTower || !pFriend || !pEnemy)
		{
			if (frame > g_adminFilter.DelayFrames + 900)
			{
				g_adminFilter.Done = true;
				A87::AuditLog("[A87] adminfilter aborted tower=%d friend=%d enemy=%d\n",
					pTower ? 1 : 0, pFriend ? 1 : 0, pEnemy ? 1 : 0);
				// Name every object of the three searched types so the reason is readable
				// from this log alone - wrong cell (never placed), dead, or limboed.
				for (auto const pTechno : TechnoClass::Array)
				{
					auto const pType = pTechno ? pTechno->GetTechnoType() : nullptr;
					if (!pType || !pType->ID)
						continue;

					if (_strcmpi(pType->ID, g_adminFilter.TowerTypeId) != 0
						&& _strcmpi(pType->ID, g_adminFilter.FriendTypeId) != 0
						&& _strcmpi(pType->ID, g_adminFilter.EnemyTypeId) != 0)
						continue;

					const auto cell = CellClass::Coord2Cell(pTechno->GetCoords());
					A87::AuditLog("[A87] adminfilter candidate type=%s id=%u owner=%s "
						"cell=(%d,%d) alive=%d limbo=%d hp=%d\n",
						pType->ID, pTechno->UniqueID, StageFOwnerId(pTechno),
						cell.X, cell.Y, pTechno->IsAlive ? 1 : 0,
						pTechno->InLimbo ? 1 : 0, pTechno->Health);
				}
			}
			return;
		}

		switch (g_adminFilter.Stage)
		{
		case 0:
		{
			const auto towerCell = CellClass::Coord2Cell(pTower->GetCoords());
			const auto friendCell = CellClass::Coord2Cell(pFriend->GetCoords());
			const auto enemyCell = CellClass::Coord2Cell(pEnemy->GetCoords());
			A87::AuditLog("[A87] adminfilter step=armed tower=%s towerId=%u towerOwner=%s "
				"towerCell=(%d,%d) friend=%s friendId=%u friendOwner=%s friendCell=(%d,%d) "
				"enemy=%s enemyId=%u enemyOwner=%s enemyCell=(%d,%d)\n",
				g_adminFilter.TowerTypeId, pTower->UniqueID, StageFOwnerId(pTower),
				towerCell.X, towerCell.Y,
				g_adminFilter.FriendTypeId, pFriend->UniqueID, StageFOwnerId(pFriend),
				friendCell.X, friendCell.Y,
				g_adminFilter.EnemyTypeId, pEnemy->UniqueID, StageFOwnerId(pEnemy),
				enemyCell.X, enemyCell.Y);
			g_adminFilter.TowerId = pTower->UniqueID;
			g_adminFilter.FriendId = pFriend->UniqueID;
			g_adminFilter.EnemyId = pEnemy->UniqueID;
			g_adminFilter.Stage = 1;
			g_adminFilter.NextFrame = frame + 30;
			break;
		}
		case 1:
		{
			// Passive window: with no player command at all the tower must never
			// point its link weapon at the vanilla enemy sample.
			unsigned targetId = 0u;
			A87::AuditLog("[A87] adminfilter step=acq n=%d towerTarget=%s towerTargetId=%u "
				"friendOwner=%s enemyOwner=%s\n",
				g_adminFilter.Samples, AdminFilterTargetId(pTower, targetId), targetId,
				StageFOwnerId(pFriend), StageFOwnerId(pEnemy));
			if (++g_adminFilter.Samples >= 4)
			{
				g_adminFilter.Stage = 2;
				g_adminFilter.NextFrame = frame + 30;
			}
			else
			{
				g_adminFilter.NextFrame = frame + 30;
			}
			break;
		}
		case 2:
			AdminFilterOrderAttack(pTower, pEnemy);
			A87::AuditLog("[A87] adminfilter step=order-enemy enemyId=%u enemyOwner=%s\n",
				pEnemy->UniqueID, StageFOwnerId(pEnemy));
			g_adminFilter.Stage = 3;
			g_adminFilter.NextFrame = frame + 180;
			break;
		case 3:
		{
			unsigned targetId = 0u;
			A87::AuditLog("[A87] adminfilter step=check-enemy enemyOwner=%s enemyHp=%d "
				"towerTarget=%s towerTargetId=%u\n",
				StageFOwnerId(pEnemy), pEnemy->Health,
				AdminFilterTargetId(pTower, targetId), targetId);
			AdminFilterOrderAttack(pTower, pFriend);
			A87::AuditLog("[A87] adminfilter step=order-friend friendId=%u friendOwner=%s\n",
				pFriend->UniqueID, StageFOwnerId(pFriend));
			g_adminFilter.Stage = 4;
			g_adminFilter.NextFrame = frame + 180;
			break;
		}
		default:
			A87::AuditLog("[A87] adminfilter step=check-friend friendOwner=%s friendHp=%d\n",
				StageFOwnerId(pFriend), pFriend->Health);
			g_adminFilter.Done = true;
			break;
		}
	}

	// 0.8.38 (docs/sync-update section 7.5 item 21): harness for the mutual-hostility
	// pulse. The pulse's whole claim is a correction of a state the engine produces on
	// its own, and waiting for that state to appear naturally is exactly how the 0.8.37
	// "PASS" turned out to be vacuous. So this harness manufactures the precondition and
	// then only observes: it injects a neutral card's lock on an A87 building, waits past
	// the pulse interval, and reads back which target the card holds now. It never writes
	// a target, an owner or a count for the unit under test, and it never decides whether
	// the behaviour is correct - the runtime-log verifier does that from these lines.
	//
	// Two modes because the two halves of the design pull in different directions:
	//   lock - the card must lose the injected illegal lock and take a real enemy.
	//   lure - the card must KEEP a lock on the red-dot signal device, because that
	//          building is the designed exemption and the pulse must not clear it.
	struct HostilityConfig
	{
		bool Enabled = false;
		bool Done = false;
		int DelayFrames = 120;
		int NextFrame = 0;
		int Stage = 0;
		int WaitFrames = 200;
		char Mode[16] = "lock";
		char CardTypeId[64] = "A87BLUE";
		char HunterTypeId[64] = "A87N";
		char BuildingTypeId[64] = "A87POWER";
		// The lab map already owns A87 buildings of the same type, and a type+owner
		// lookup returns whichever comes first in the array - which is how the first run
		// ended up injecting a lock on a power plant fifteen cells away instead of the one
		// this case stages. The cell pins the fixture to the object it means.
		short CardCellX = -1;
		short CardCellY = -1;
		short HunterCellX = -1;
		short HunterCellY = -1;
		short BuildingCellX = -1;
		short BuildingCellY = -1;
		// A building reports the cell at the centre of its foundation, not the cell the map
		// record names, so a pin taken from the record cannot match it exactly: the first
		// lure run pinned the signal device at (26,110) and read back (27,111), and found
		// nothing. Anything within this many cells of the pin is the object the fixture means.
		int CellTolerance = 3;
		unsigned CardId = 0u;
		unsigned HunterId = 0u;
		unsigned BuildingId = 0u;
		int CardHpAtInject = 0;
	};

	HostilityConfig g_hostility;

	void HostilityReadConfig(CCINIClass* pINI)
	{
		g_hostility = {};
		if (!pINI || !pINI->ReadBool("A87.Debug", "HostilityHarness", false))
			return;

		g_hostility.Enabled = true;
		pINI->ReadString("A87.Debug", "HostilityMode", "lock", g_hostility.Mode, 16);
		pINI->ReadString("A87.Debug", "HostilityCardType", "A87BLUE",
			g_hostility.CardTypeId, 64);
		pINI->ReadString("A87.Debug", "HostilityHunterType", "A87N",
			g_hostility.HunterTypeId, 64);
		pINI->ReadString("A87.Debug", "HostilityBuildingType", "A87POWER",
			g_hostility.BuildingTypeId, 64);
		g_hostility.DelayFrames = pINI->ReadInteger("A87.Debug", "HostilityDelay", 120);
		g_hostility.WaitFrames = pINI->ReadInteger("A87.Debug", "HostilityWait", 200);
		g_hostility.CardCellX = static_cast<short>(
			pINI->ReadInteger("A87.Debug", "HostilityCardX", -1));
		g_hostility.CardCellY = static_cast<short>(
			pINI->ReadInteger("A87.Debug", "HostilityCardY", -1));
		g_hostility.HunterCellX = static_cast<short>(
			pINI->ReadInteger("A87.Debug", "HostilityHunterX", -1));
		g_hostility.HunterCellY = static_cast<short>(
			pINI->ReadInteger("A87.Debug", "HostilityHunterY", -1));
		g_hostility.BuildingCellX = static_cast<short>(
			pINI->ReadInteger("A87.Debug", "HostilityBuildingX", -1));
		g_hostility.BuildingCellY = static_cast<short>(
			pINI->ReadInteger("A87.Debug", "HostilityBuildingY", -1));
		g_hostility.CellTolerance = pINI->ReadInteger("A87.Debug", "HostilityCellTolerance", 3);
	}

	// Re-resolve by UniqueID: in lock mode the hunter is shooting the card, and in lure
	// mode the card walks off, so a type+owner lookup would find the wrong object or none.
	// Same walk as StageFFindTechno but accepting any cell within a tolerance, so a
	// building pinned by its map record still resolves to its own centre cell.
	TechnoClass* HostilityFindNear(const char* pTypeId, const char* pOwnerId,
		short cellX, short cellY, int tolerance)
	{
		if (cellX < 0 || cellY < 0 || tolerance < 0)
			return StageFFindTechno(pTypeId, pOwnerId, cellX, cellY);

		TechnoClass* nearest = nullptr;
		int nearestSquared = 0x7fffffff;
		for (auto const pTechno : TechnoClass::Array)
		{
			if (!pTechno || !pTechno->IsAlive || pTechno->Health <= 0 || pTechno->InLimbo)
				continue;

			auto const pType = pTechno->GetTechnoType();
			if (!pType || !pType->ID || _strcmpi(pType->ID, pTypeId) != 0)
				continue;

			if (pOwnerId && _strcmpi(StageFOwnerId(pTechno), pOwnerId) != 0)
				continue;

			const auto cell = CellClass::Coord2Cell(pTechno->GetCoords());
			const int dx = cell.X - cellX;
			const int dy = cell.Y - cellY;
			const int squared = dx * dx + dy * dy;
			if (squared > tolerance * tolerance || squared >= nearestSquared)
				continue;

			nearest = pTechno;
			nearestSquared = squared;
		}

		return nearest;
	}

	TechnoClass* HostilityFindById(unsigned id)
	{
		if (!id)
			return nullptr;

		for (auto const pTechno : TechnoClass::Array)
		{
			if (pTechno && pTechno->UniqueID == id && pTechno->IsAlive && pTechno->Health > 0
				&& !pTechno->InLimbo)
				return pTechno;
		}

		return nullptr;
	}

	const char* HostilityTargetType(TechnoClass* pTechno)
	{
		auto const pTarget = pTechno ? abstract_cast<TechnoClass*>(pTechno->Target) : nullptr;
		auto const pType = pTarget ? pTarget->GetTechnoType() : nullptr;
		return pType && pType->ID ? pType->ID : "none";
	}

	void HostilityTickInternal()
	{
		if (!g_hostility.Enabled || g_hostility.Done)
			return;

		const bool isLure = _strcmpi(g_hostility.Mode, "lure") == 0;
		const bool isAcquire = _strcmpi(g_hostility.Mode, "acquire") == 0;
		const int frame = Unsorted::CurrentFrame;
		if (frame < g_hostility.DelayFrames || frame < g_hostility.NextFrame)
			return;

		auto const pCard = g_hostility.CardId
			? HostilityFindById(g_hostility.CardId)
			: HostilityFindNear(g_hostility.CardTypeId, "Neutral",
				g_hostility.CardCellX, g_hostility.CardCellY, g_hostility.CellTolerance);
		auto const pHunter = g_hostility.HunterId
			? HostilityFindById(g_hostility.HunterId)
			: HostilityFindNear(g_hostility.HunterTypeId, "ZJTRCountry",
				g_hostility.HunterCellX, g_hostility.HunterCellY, g_hostility.CellTolerance);
		// In lock mode this is the building the pulse must clear; in lure mode it is the
		// red-dot signal device, the one A87 building the pulse must leave alone.
		auto const pBuilding = g_hostility.BuildingId
			? HostilityFindById(g_hostility.BuildingId)
			: HostilityFindNear(g_hostility.BuildingTypeId, "ZJTRCountry",
				g_hostility.BuildingCellX, g_hostility.BuildingCellY, g_hostility.CellTolerance);

		// Each mode stages only what its assertion reads: lock needs the card and the
		// building it is force-locked onto, lure needs the card and the signal device,
		// acquire needs one of ours and the card. A missing object is not a failure of the
		// pulse, it is a failure of the fixture, so it says so instead of silently passing.
		const bool missing = isAcquire ? (!pHunter || !pCard) : (!pCard || !pBuilding);
		if (missing)
		{
			if (frame > g_hostility.DelayFrames + 900)
			{
				g_hostility.Done = true;
				A87::AuditLog("[A87] hostility aborted mode=%s card=%d hunter=%d building=%d\n",
					g_hostility.Mode, pCard ? 1 : 0, pHunter ? 1 : 0, pBuilding ? 1 : 0);
			}
			return;
		}

		const auto cardCell = CellClass::Coord2Cell(pCard->GetCoords());
		const auto hunterCell = pHunter ? CellClass::Coord2Cell(pHunter->GetCoords()) : cardCell;
		const auto bCell = pBuilding ? CellClass::Coord2Cell(pBuilding->GetCoords()) : cardCell;

		switch (g_hostility.Stage)
		{
		case 0:
			g_hostility.CardId = pCard->UniqueID;
			g_hostility.HunterId = pHunter ? pHunter->UniqueID : 0u;
			g_hostility.BuildingId = pBuilding ? pBuilding->UniqueID : 0u;
			A87::AuditLog("[A87] hostility step=armed mode=%s card=%s cardId=%u cardOwner=%s "
				"cardCell=(%d,%d) cardTarget=%s hunter=%s hunterId=%u hunterOwner=%s "
				"hunterCell=(%d,%d) hunterTarget=%s building=%s buildingId=%u "
				"buildingCell=(%d,%d) wait=%d\n",
				g_hostility.Mode, g_hostility.CardTypeId, pCard->UniqueID,
				StageFOwnerId(pCard), cardCell.X, cardCell.Y, HostilityTargetType(pCard),
				pHunter ? g_hostility.HunterTypeId : "-", g_hostility.HunterId,
				pHunter ? StageFOwnerId(pHunter) : "-",
				hunterCell.X, hunterCell.Y, HostilityTargetType(pHunter),
				g_hostility.BuildingTypeId, pBuilding ? pBuilding->UniqueID : 0u,
				bCell.X, bCell.Y, g_hostility.WaitFrames);
			g_hostility.Stage = 1;
			g_hostility.NextFrame = frame + 30;
			break;

		case 1:
			if (isAcquire)
			{
				// The control sample. This fires before the first pulse can (the shipped
				// Interval is 75 frames and this stage lands around frame 60), so a target
				// here is the engine's own doing and not the pulse's. Without it a run where
				// the prey was already acquired would look identical to a run the pulse won.
				A87::AuditLog("[A87] hostility step=pre mode=acquire hunterId=%u "
					"hunterTarget=%s hunterHp=%d cardTarget=%s cardOwner=%s cardHp=%d\n",
					g_hostility.HunterId, HostilityTargetType(pHunter),
					pHunter ? pHunter->Health : 0, HostilityTargetType(pCard),
					StageFOwnerId(pCard), pCard->Health);
				g_hostility.Stage = 2;
				g_hostility.NextFrame = frame + g_hostility.WaitFrames;
				break;
			}

			if (isLure)
			{
				// Nothing is injected here: the signal device's own pulse is what has to
				// have claimed the card by now, and the next stage reads whether the
				// hostility pulse left that claim in place.
				A87::AuditLog("[A87] hostility step=lure-wait mode=lure cardId=%u "
					"cardTarget=%s cardHp=%d\n",
					pCard->UniqueID, HostilityTargetType(pCard), pCard->Health);
				g_hostility.Stage = 2;
				g_hostility.NextFrame = frame + g_hostility.WaitFrames;
				break;
			}

			// The precondition the user reported: the card holds a lock on an A87
			// building it can never damage. Issued with the engine's own commands, the
			// same pair a player's forced attack produces.
			pCard->SetTarget(pBuilding);
			pCard->QueueMission(Mission::Attack, true);
			g_hostility.CardHpAtInject = pCard->Health;
			A87::AuditLog("[A87] hostility step=inject cardId=%u cardTarget=%s cardHp=%d "
				"building=%s\n",
				pCard->UniqueID, HostilityTargetType(pCard), pCard->Health,
				g_hostility.BuildingTypeId);
			g_hostility.Stage = 2;
			g_hostility.NextFrame = frame + g_hostility.WaitFrames;
			break;

		case 2:
			A87::AuditLog("[A87] hostility step=check-card mode=%s cardId=%u cardTarget=%s "
				"cardOwner=%s cardHp=%d cardCell=(%d,%d) hunterTarget=%s hunterHp=%d\n",
				g_hostility.Mode, pCard->UniqueID, HostilityTargetType(pCard),
				StageFOwnerId(pCard), pCard->Health,
				cardCell.X, cardCell.Y,
				pHunter ? HostilityTargetType(pHunter) : "-",
				pHunter ? pHunter->Health : 0);
			g_hostility.Stage = 3;
			g_hostility.NextFrame = frame + g_hostility.WaitFrames;
			break;

		default:
			A87::AuditLog("[A87] hostility step=final mode=%s cardId=%u cardTarget=%s "
				"cardHp=%d cardHpAtInject=%d hunterTarget=%s hunterHp=%d hunterAlive=%d\n",
				g_hostility.Mode, pCard->UniqueID, HostilityTargetType(pCard), pCard->Health,
				g_hostility.CardHpAtInject,
				pHunter ? HostilityTargetType(pHunter) : "-",
				pHunter ? pHunter->Health : 0, pHunter ? 1 : 0);
			g_hostility.Done = true;
			break;
		}
	}


	void StageFLogObjects(const char* pPhase)
	{
		int relevant = 0;
		A87::AuditLog("[A87] stagef case=%s phase=%s frame=%d begin\n",
			g_stageFCase.CaseId, pPhase, Unsorted::CurrentFrame);

		for (auto const pTechno : TechnoClass::Array)
		{
			if (!pTechno)
				continue;

			auto const pType = pTechno->GetTechnoType();
			if (!pType || !StageFTypeIsRelevant(pType->ID))
				continue;

			const auto cell = CellClass::Coord2Cell(pTechno->GetCoords());
			auto const pExt = TechnoExt::ExtMap.Find(pTechno);
			const uint32_t groupId = pExt ? pExt->A87_GroupId : A87::NoGroupId;
			auto const pTargetTechno = pTechno->Target
				? abstract_cast<TechnoClass*>(pTechno->Target)
				: nullptr;
			auto const pTargetType = pTargetTechno ? pTargetTechno->GetTechnoType() : nullptr;
			A87::AuditLog(
				"[A87] stagef object case=%s phase=%s type=%s owner=%s id=%u "
				"cell=(%d,%d) z=%d bridge=%d hp=%d alive=%d limbo=%d mission=%d "
				"selected=%d group=%u gatlingStage=%d gatlingValue=%d target=%s targetId=%u "
				// 0.8.18: docs/65 listed "the log never shows AttachedBomb" as a
				// reason the disarm case stayed UNTESTED. AttachedBomb/BombVisible are
				// read here, and a bare pointer is printed as a flag so a stale bomb
				// left behind by the engine is still visible in the evidence.
				"bombAttached=%d bombVisible=%d bombs=%d\n",
				g_stageFCase.CaseId, pPhase, pType->ID, StageFOwnerId(pTechno),
				pTechno->UniqueID, cell.X, cell.Y, pTechno->GetCoords().Z,
				pTechno->OnBridge ? 1 : 0, pTechno->Health,
				pTechno->IsAlive ? 1 : 0, pTechno->InLimbo ? 1 : 0,
				static_cast<int>(pTechno->CurrentMission), pTechno->IsSelected ? 1 : 0,
				groupId, pTechno->CurrentGattlingStage, pTechno->GattlingValue,
				pTargetType && pTargetType->ID ? pTargetType->ID : "none",
				pTargetTechno ? pTargetTechno->UniqueID : 0,
				pTechno->AttachedBomb ? 1 : 0, pTechno->BombVisible ? 1 : 0,
				BombListClass::Instance.Bombs.Count);
			++relevant;
		}

		A87::AuditLog("[A87] stagef case=%s phase=%s end relevant=%d\n",
			g_stageFCase.CaseId, pPhase, relevant);
	}

	// 0.8.28: a case may ask for more than one reading (a87-spy-unlock logs one
	// before the infiltration and one after), so every line carries the phase. The
	// cursor cases keep the default and their archived evidence stays comparable.
	void StageFLogBuildability(const char* pPhase = "once")
	{
		auto const pHouse = HouseClass::CurrentPlayer;
		static constexpr const char* TypeIds[] = {
			"A87ENGINEER", "A87KUANG", "A87FC", "A87TY",
			"A87KC", "A87WX", "A87YZJ", "A87BLUE", "A87YELLOW",
			// 0.8.40 (docs/sync-update 7.5 item 26): the two BuildLimit=1 A87 types whose
			// slot has to come back when the unit is lost. The counter pair is what tells a
			// stuck build limit apart from a missing prerequisite: a type can be unbuildable
			// for either reason, and only ownedNow says which.
			"A87TANY", "A87REDBOMB",
			// 0.8.42 (player): the two the user could not build at all - the repair depot and
			// the base car gated behind it. TechLevel above the skirmish cap of 10 hides a
			// type from the sidebar the same way a missing prerequisite does, so the reading
			// is the only way to tell "greyed out" from "never offered".
			"A87REPA", "A87BASEM"
		};

		for (auto const pTypeId : TypeIds)
		{
			auto const pType = TechnoTypeClass::Find(pTypeId);
			const int result = pHouse && pType
				? static_cast<int>(pHouse->CanBuild(pType, false, false))
				: -99;
			const int ownedNow = pHouse && pType ? pHouse->CountOwnedNow(pType) : -1;
			const int ownedEver = pHouse && pType ? pHouse->CountOwnedEver(pType) : -1;
			A87::AuditLog("[A87] stagef buildability case=%s phase=%s type=%s result=%d "
				"ownedNow=%d ownedEver=%d\n",
				g_stageFCase.CaseId, pPhase, pTypeId, result, ownedNow, ownedEver);
		}
	}

	// 0.8.41: what the house can actually fire, plus its power budget. A superweapon the
	// house was never granted and one that is still charging look exactly alike from the
	// outside - both are a button that does nothing - so the two have to be told apart by
	// reading the house's own list rather than by watching the sidebar.
	void StageFLogSuperWeapons(const char* pPhase = "once")
	{
		auto const pHouse = HouseClass::CurrentPlayer;

		A87::AuditLog("[A87] stagef superweapons case=%s phase=%s house=%s supers=%d "
			"powerOut=%d powerDrain=%d\n",
			g_stageFCase.CaseId, pPhase,
			pHouse && pHouse->Type && pHouse->Type->ID ? pHouse->Type->ID : "none",
			pHouse ? pHouse->Supers.Count : -1,
			pHouse ? pHouse->PowerOutput : -1,
			pHouse ? pHouse->PowerDrain : -1);

		if (!pHouse)
			return;

		for (auto const pSuper : pHouse->Supers)
		{
			if (!pSuper || !pSuper->Type || !pSuper->Type->ID)
				continue;

			A87::AuditLog("[A87] stagef superweapon case=%s phase=%s type=%s present=%d "
				"ready=%d oneTime=%d suspended=%d timeLeft=%d\n",
				g_stageFCase.CaseId, pPhase, pSuper->Type->ID,
				pSuper->IsPresent ? 1 : 0, pSuper->IsReady ? 1 : 0,
				pSuper->IsOneTime ? 1 : 0, pSuper->IsSuspended ? 1 : 0,
				pSuper->RechargeTimer.GetTimeLeft());
		}
	}

	// 0.8.42 (player): the role lists, read back through the engine's own lookup.
	//
	// HouseClass::UpdateAI plans an AI house's base by walking these lists and keeping the
	// first type whose Owner bit is set for that house's country, and the pointer it gets back
	// is dereferenced with no null check. Every vanilla entry lists only the ten vanilla
	// countries, so an A87 house's scan returned null and the process died at 0x4F671D -
	// player's dump is exactly that (Exception code C0000005, EAX=0, the instruction right after
	// the BuildWeapons scan; two ZJTRCountry houses, IsHumanPlayer 1 and 0, and the AI one
	// crashed).
	//
	// The engine only runs that planning outside a campaign session, which is why no Stage F
	// fixture ever reached it: they are all campaign launches. A base-plan entry probe at
	// 0x4F6540 logged nothing across a full 1200-frame ai-house run, so the reading below
	// calls the engine's own finder, 0x5051E0 - the same helper UpdateAI calls at 0x4F6718 -
	// once per list and per house. A list that cannot answer for the A87 house is the crash;
	// a vanilla house still answering with its own vanilla type is the control that says the
	// A87 entry was appended and not inserted.
	struct RoleListReading
	{
		const char* Key;
		const void* List;
	};

	void StageFLogRoleLists(const char* pPhase)
	{
		using FindFn = BuildingTypeClass* (__thiscall*)(HouseClass*, const void*);
		auto const pFind = reinterpret_cast<FindFn>(0x5051E0);
		if (!pFind)
			return;

		static const RoleListReading Readings[] = {
			{ "RepairBay", &RulesClass::Instance->RepairBay },
			{ "Shipyard", &RulesClass::Instance->Shipyard },
			{ "BuildConst", &RulesClass::Instance->BuildConst },
			{ "BuildPower", &RulesClass::Instance->BuildPower },
			{ "BuildRefinery", &RulesClass::Instance->BuildRefinery },
			{ "BuildBarracks", &RulesClass::Instance->BuildBarracks },
			{ "BuildTech", &RulesClass::Instance->BuildTech },
			{ "BuildWeapons", &RulesClass::Instance->BuildWeapons },
			{ "AlliedBaseDefenses", &RulesClass::Instance->AlliedBaseDefenses },
			{ "BuildRadar", &RulesClass::Instance->BuildRadar },
			{ "ConcreteWalls", &RulesClass::Instance->ConcreteWalls },
			{ "BuildNavalYard", &RulesClass::Instance->BuildNavalYard },
			{ "BuildDummy", &RulesClass::Instance->BuildDummy },
		};

		for (int index = 0; index < HouseClass::Array.Count; ++index)
		{
			auto const pHouse = HouseClass::Array.GetItem(index);
			if (!pHouse || !pHouse->Type || !pHouse->Type->ID)
				continue;

			for (auto const& reading : Readings)
			{
				auto const pType = pFind(pHouse, reading.List);
				A87::AuditLog("[A87] stagef rolelist case=%s phase=%s house=%s key=%s type=%s\n",
					g_stageFCase.CaseId, pPhase, pHouse->Type->ID, reading.Key,
					pType && pType->ID ? pType->ID : "none");
			}
		}
	}

	void StageFQueueEngineerMission(const char* pTargetOwner, const char* pTargetType,
		short targetX, short targetY)
	{		auto const pEngineer = abstract_cast<FootClass*>(
			StageFFindTechno("A87ENGINEER", "ZJTRCountry"));
		auto const pTarget = StageFFindTechno(pTargetType, pTargetOwner, targetX, targetY);
		if (!pEngineer || !pTarget)
		{
			A87::AuditLog("[A87] stagef engineer action case=%s aborted engineer=%d target=%d\n",
				g_stageFCase.CaseId, pEngineer ? 1 : 0, pTarget ? 1 : 0);
			return;
		}

		pEngineer->SetTarget(pTarget);
		pEngineer->SetDestination(pTarget, true);
		pEngineer->QueueMission(Mission::Capture, true);
		A87::AuditLog("[A87] stagef engineer action case=%s target=%s owner=%s id=%u "
			"health=%d mission=Capture\n",
			g_stageFCase.CaseId, pTargetType, pTargetOwner,
			pTarget->UniqueID, pTarget->Health);
	}

	// ---- 0.8.18 engineer bridge / disarm fixtures ----------------------------
	//
	// docs/65 closed both behaviours as UNTESTED because the harness could neither
	// create the starting state nor observe the outcome: StageFLogObjects had no
	// bridge-damage or bomb field, CABHUT was filtered out of the object dump, and
	// the engineer action hard-coded NAPOWR/A87POWER targets. These two fixtures
	// close the observation half and create a deterministic start state. They only
	// ever *set up* and *watch*: the repair and the defuse must still be performed
	// by the engine's own engineer logic, so calling Repair*BridgeAt or Disarm
	// directly is deliberately not done here (docs/65 section 4).
	struct EngineerCaseState
	{
		short CellX = -1;
		short CellY = -1;
		bool Logged = false;
	};

	EngineerCaseState g_engBridge;

	// 0.8.21: the e-disarm fixture no longer plants anything itself. docs/71
	// section 4 recorded that the only systematic difference between the
	// 0.8.20 fatal and the healthy control was BombListClass::Plant being
	// called on an INIT, a unit with no bomb capability at all, so the bomb
	// now has to arrive the way a real one does: a real Crazy Ivan fires
	// IvanBomber and the engine's own Plant runs. Nothing here writes
	// AttachedBomb, BombVisible or any bomb field; those are only ever read.
	//
	// The run is therefore a small event-driven state machine instead of one
	// shot at a fixed frame. The old fixture planted at frame 90 and immediately
	// ordered the engineer, which for a real Ivan is wrong: the bomb does not
	// exist yet at frame 90, so the order would be issued against a clean
	// carrier. The stages below wait for the engine to actually attach the
	// bomb, and only then branch into observe / probe / attack.
	struct DisarmCaseState
	{
		bool Setup = false;
		bool PlantRequested = false;
		bool Planted = false;
		// The engineer order is deferred until the engine has actually *shown* the
		// bomb, which is a later frame than the plant. BombVisible is maintained by
		// BombListClass::Update from the detector list, and the Phobos hook at
		// 0x51E462 only offers Action::DisarmBomb when AttachedBomb **and**
		// BombVisible are both set. The 0.8.21 attack run ordered the engineer on
		// the same frame the bomb appeared and the probe read bombVisible=0, so
		// the order could not have been a defuse order. Waiting for the engine's
		// own visibility flag is what makes the order a real one.
		bool OrderIssued = false;
		int RequestFrame = -1;
		int PlantedFrame = -1;
		int VisibleFrame = -1;
		int GiveUpFrame = -1;
		int PlantingFrame = -1;
		int DetonationFrame = -1;
		uint32_t CarrierId = 0;
		uint32_t PlanterId = 0;
		// Anchor cells, not just anchors: the lab source is full of A87N recruits,
		// so "the first A87N in the array" would be one 60 cells away and the case
		// would depend on a long walk instead of on the defuse. These two cells
		// are what the case generator writes and are within BombSight=4 of the
		// parked engineer, so BombVisible can actually become true.
		short CarrierX = 113;
		short CarrierY = 43;
		short PlanterX = 111;
		short PlanterY = 43;
		char CarrierType[32] = "A87N";
		char CarrierOwner[32] = "ZJTRCountry";
		char PlanterType[32] = "IVAN";
		char PlanterOwner[32] = "Russians";
	};

	DisarmCaseState g_engDisarm;

	// 0.8.19: the three disarm paths are one map case with a mode read from
	// [A87.TestCase] Mode, so a run says which hypothesis it is testing instead of
	// only saying "e-disarm". docs/69 proved the previous batch's two orders were
	// the wrong question: the original ObjectClickedAction (0x51F190) maps
	// Action::DisarmBomb=57 through the table at 0x51F20C to index 2, which is
	// `mov eax,5` = Action::Attack, and hands Action 5 to the Foot handler at
	// 0x4D74E0. That handler maps Action 5 through the table at 0x4D7D04 to index 4
	// (0x4D769F), which calls vtable+0x9c and then QueueMission with argument 1.
	// So the engine's own defuse order is Mission::Attack(1) -- neither
	// Mission::Capture(8) nor Mission::Enter(7), which is what the crash evidence
	// in docs/68 actually exercised. Confirmed by reading the runtime tables
	// directly, not inferred from the Phobos source comment.
	//   Mode=observe  - let the real bomb run, then issue no engineer order at
	//                   all. This is the control: it covers the whole detonation
	//                   countdown, so "the engineer order crashed" and "the bomb
	//                   detonated on its own" become distinguishable.
	//   Mode=probe    - same, plus BombSight/WhatAction/visibility read at every
	//                   snapshot without changing anything.
	//   Mode=attack   - same, then hand the engineer the real Attack order once
	//                   the engine has actually attached the bomb.
	char DisarmMode[32] {};

	void StageFLogEngineerCase(const char* pPhase);

	// Defined before StageFDisarmTick, which calls it on both the planting frame
	// and every frame after.
	void StageFDisarmTryOrder();

	// 0.8.19: the bomb object itself, not just the two flags on the carrier.
	// docs/69 asked for "the bomb state and the first fatal exception"; the old
	// log only had Bombs.Count, which cannot tell a planted bomb from a countdown
	// that has already run out. BombClass::TimeToExplode (0x438A70) compares
	// Unsorted::CurrentFrame against DetonationFrame and is the engine's own
	// answer to "is this bomb about to go off", so it is logged directly.
	//
	// 0.8.21: the bomb's identity is logged too -- its Owner's type and
	// UniqueID, and the Target's UniqueID -- because "the bomb went away" is only
	// evidence if it is provably the *same* bomb that was planted. Without the
	// target UniqueID a second, unrelated bomb could satisfy the assertion.
	void StageFLogBombList(const char* pPhase)
	{
		int index = 0;
		for (auto const pBomb : BombListClass::Instance.Bombs)
		{
			if (!pBomb)
				continue;

			auto const pTarget = abstract_cast<ObjectClass*>(pBomb->Target);
			auto const pTargetTechno = abstract_cast<TechnoClass*>(pBomb->Target);
			auto const pOwner = abstract_cast<TechnoClass*>(pBomb->Owner);
			const auto targetCell = pTarget
				? CellClass::Coord2Cell(pTarget->GetCoords())
				: CellStruct { -1, -1 };
			A87::AuditLog("[A87] stagef bomb phase=%s index=%d frame=%d "
				"plantingFrame=%d detonationFrame=%d timeToExplode=%d deathBomb=%d "
				"harmless=%d target=%s targetId=%u targetCell=(%d,%d) attachedBack=%d "
				"planter=%s planterId=%u\n",
				pPhase, index, Unsorted::CurrentFrame,
				pBomb->PlantingFrame, pBomb->DetonationFrame,
				pBomb->TimeToExplode() ? 1 : 0, pBomb->DeathBomb ? 1 : 0,
				pBomb->Harmless ? 1 : 0,
				pTargetTechno && pTargetTechno->GetTechnoType()
					? pTargetTechno->GetTechnoType()->ID : "none",
				pTarget ? pTarget->UniqueID : 0u,
				targetCell.X, targetCell.Y,
				pTarget && pTarget->AttachedBomb ? 1 : 0,
				pOwner && pOwner->GetTechnoType() ? pOwner->GetTechnoType()->ID : "none",
				pOwner ? pOwner->UniqueID : 0u);
			++index;
		}

		A87::AuditLog("[A87] stagef bomb phase=%s summary count=%d detectors=%d\n",
			pPhase, index, BombListClass::Instance.Detectors.Count);
	}

	// The bridge state the fixture watches. ContainsBridge() answers "is there a
	// deck here at all", which is not the question: a destroyed span keeps its
	// tiles but stops carrying traffic, and MapClass::IsLinkedBridgeDestroyed is
	// the engine's own answer. Both are logged so the two cannot be confused.
	void StageFLogBridgeState(const char* pPhase, short x, short y)
	{
		auto const pCell = MapClass::Instance.TryGetCellAt(CellStruct { x, y });
		A87::AuditLog("[A87] stagef engineer-bridge phase=%s cell=(%d,%d) found=%d "
			"containsBridge=%d linkedDestroyed=%d tile=%d level=%d flags=%u\n",
			pPhase, x, y, pCell ? 1 : 0,
			pCell && pCell->ContainsBridge() ? 1 : 0,
			MapClass::Instance.IsLinkedBridgeDestroyed(CellStruct { x, y }) ? 1 : 0,
			pCell ? pCell->IsoTileTypeIndex : -1,
			pCell ? static_cast<int>(pCell->Level) : -1,
			pCell ? static_cast<unsigned int>(pCell->Flags) : 0u);
	}

	void StageFLogHutState(const char* pPhase, BuildingClass* pHut)
	{
		if (!pHut)
		{
			A87::AuditLog("[A87] stagef engineer-hut phase=%s found=0\n", pPhase);
			return;
		}

		const auto cell = CellClass::Coord2Cell(pHut->GetCoords());
		A87::AuditLog("[A87] stagef engineer-hut phase=%s found=1 type=%s id=%u "
			"cell=(%d,%d) hp=%d alive=%d bridgeRepairHut=%d repairable=%d mission=%d\n",
			pPhase, pHut->Type && pHut->Type->ID ? pHut->Type->ID : "none",
			pHut->UniqueID, cell.X, cell.Y, pHut->Health, pHut->IsAlive ? 1 : 0,
			pHut->Type && pHut->Type->BridgeRepairHut ? 1 : 0,
			pHut->Type && pHut->Type->Repairable ? 1 : 0,
			static_cast<int>(pHut->CurrentMission));
	}

	BuildingClass* StageFFindRepairHut()
	{
		for (auto const pTechno : TechnoClass::Array)
		{
			auto const pBuilding = abstract_cast<BuildingClass*>(pTechno);
			if (!pBuilding || !pBuilding->IsAlive || pBuilding->InLimbo || !pBuilding->Type)
				continue;

			if (pBuilding->Type->BridgeRepairHut)
				return pBuilding;
		}

		return nullptr;
	}

	// Why this sweep exists: the first run of the bridge fixture called
	// DestroyConcreteBridgeAt on the cell next to the hut and nothing changed --
	// same tile, same level, same Flags, linkedDestroyed still 0. Rather than
	// guess at a second destroy entry point, decode the flags of every bridge cell
	// in the neighbourhood. CellFlags::BridgeOwner (0x80) is documented in the
	// YRpp headers as "where the repair hut should be put", so the fixture needs to
	// know whether the lab map has one at all before it can claim anything about
	// bridge damage. This logs the answer instead of inferring it.
	void StageFSweepBridgeTopology(short aroundX, short aroundY)
	{
		int bridgeCells = 0;
		int ownerCells = 0;
		int bodyCells = 0;
		for (short y = aroundY - 8; y <= aroundY + 8; ++y)
		{
			for (short x = aroundX - 8; x <= aroundX + 8; ++x)
			{
				auto const pCell = MapClass::Instance.TryGetCellAt(CellStruct { x, y });
				if (!pCell)
					continue;

				const unsigned int flags = static_cast<unsigned int>(pCell->Flags);
				if (!(flags & static_cast<unsigned int>(CellFlags::Bridge)))
					continue;

				++bridgeCells;
				if (flags & static_cast<unsigned int>(CellFlags::BridgeOwner))
					++ownerCells;
				if (flags & static_cast<unsigned int>(CellFlags::BridgeBody))
					++bodyCells;

				A87::AuditLog("[A87] stagef bridge-topology cell=(%d,%d) tile=%d level=%d "
					"flags=0x%X head=%d body=%d owner=%d dir=%d ownerCell=%d "
					"linkedDestroyed=%d\n",
					x, y, pCell->IsoTileTypeIndex, static_cast<int>(pCell->Level), flags,
					(flags & static_cast<unsigned int>(CellFlags::BridgeHead)) ? 1 : 0,
					(flags & static_cast<unsigned int>(CellFlags::BridgeBody)) ? 1 : 0,
					(flags & static_cast<unsigned int>(CellFlags::BridgeOwner)) ? 1 : 0,
					(flags & static_cast<unsigned int>(CellFlags::BridgeDir)) ? 1 : 0,
					pCell->BridgeOwnerCell ? 1 : 0,
					MapClass::Instance.IsLinkedBridgeDestroyed(CellStruct { x, y }) ? 1 : 0);
			}
		}

		A87::AuditLog("[A87] stagef bridge-topology summary around=(%d,%d) bridgeCells=%d "
			"ownerCells=%d bodyCells=%d\n",
			aroundX, aroundY, bridgeCells, ownerCells, bodyCells);
	}

	// Bridge case: confirm the hut/bridge association and the damaged start state
	// first, then hand the engineer the same Capture order a player would give by
	// entering the hut. The bridge is damaged by the engine's own
	// DestroyConcreteBridgeAt so the start state is the real one; the repair
	// itself is left to the engineer.
	void StageFSetupBridgeRepair()
	{
		auto const pEngineer = abstract_cast<FootClass*>(
			StageFFindTechno("A87ENGINEER", "ZJTRCountry"));
		auto const pHut = StageFFindRepairHut();
		if (!pEngineer || !pHut)
		{
			A87::AuditLog("[A87] stagef engineer action case=%s mode=bridge-repair "
				"aborted engineer=%d hut=%d\n",
				g_stageFCase.CaseId, pEngineer ? 1 : 0, pHut ? 1 : 0);
			return;
		}

        // Official high-bridge huts stand beside the head, not immediately
        // beside a cell with BridgeHead flags. Find the nearest real bridge
        // deck in a bounded neighbourhood of the sole fixture hut. The native
        // linked-damage query and successful hut entry verify the association.
		short bridgeX = -1;
		short bridgeY = -1;
		const auto hutCell = CellClass::Coord2Cell(pHut->GetCoords());
        int bestDistance = 100;
        for (short dy = -4; dy <= 4; ++dy)
		{
            for (short dx = -4; dx <= 4; ++dx)
			{
                const short cx = static_cast<short>(hutCell.X + dx);
                const short cy = static_cast<short>(hutCell.Y + dy);
                auto const pCell = MapClass::Instance.TryGetCellAt(CellStruct { cx, cy });
                const int distance = std::abs(dx) + std::abs(dy);
                if (pCell && pCell->ContainsBridge() && distance < bestDistance)
                {
                    bridgeX = cx;
                    bridgeY = cy;
                    bestDistance = distance;
                }
			}
		}

		if (bridgeX < 0)
		{
			A87::AuditLog("[A87] stagef engineer action case=%s mode=bridge-repair "
                "aborted reason=no-bridge-near-hut hutCell=(%d,%d)\n",
				g_stageFCase.CaseId, hutCell.X, hutCell.Y);
			return;
		}

		g_engBridge.CellX = bridgeX;
		g_engBridge.CellY = bridgeY;
		StageFSweepBridgeTopology(bridgeX, bridgeY);
		StageFLogHutState("before-destroy", pHut);
		StageFLogBridgeState("before-destroy", bridgeX, bridgeY);

		// Two distinct engine paths are tried, and which one ran is logged, so a
		// failure says "neither entry point could express damage on this map"
		// instead of leaving it ambiguous:
		//   1. MapClass::DestroyConcreteBridgeAt / DestroyWoodBridgeAt on the span,
		//      chosen by the tileset the cell actually carries (277..292 = concrete).
		//   2. CellClass::BlowUpBridge, the cell's own destruction entry point.
		// The topology sweep above matters here: on the lab bridge every cell is
		// BridgeHead, 15 of them are BridgeOwner and none is BridgeBody, which is
		// what a span that the map's own flags never fully built looks like.
		auto const pBridgeCell = MapClass::Instance.TryGetCellAt(CellStruct { bridgeX, bridgeY });
		const char* pPath = "none";
		if (!MapClass::Instance.IsLinkedBridgeDestroyed(CellStruct { bridgeX, bridgeY }))
		{
			if (pBridgeCell && pBridgeCell->IsoTileTypeIndex >= 277
				&& pBridgeCell->IsoTileTypeIndex <= 292)
			{
				MapClass::Instance.DestroyConcreteBridgeAt(CellStruct { bridgeX, bridgeY });
				pPath = "DestroyConcreteBridgeAt";
			}
			else
			{
				MapClass::Instance.DestroyWoodBridgeAt(CellStruct { bridgeX, bridgeY });
				pPath = "DestroyWoodBridgeAt";
			}

			StageFLogBridgeState("after-destroy-at", bridgeX, bridgeY);

			if (!MapClass::Instance.IsLinkedBridgeDestroyed(CellStruct { bridgeX, bridgeY })
				&& pBridgeCell)
			{
				pBridgeCell->BlowUpBridge();
				pPath = "BlowUpBridge";
			}
		}
		else
		{
			pPath = "already-destroyed";
		}

		A87::AuditLog("[A87] stagef engineer action case=%s mode=bridge-repair "
			"destroyPath=%s linkedDestroyed=%d\n",
			g_stageFCase.CaseId, pPath,
			MapClass::Instance.IsLinkedBridgeDestroyed(CellStruct { bridgeX, bridgeY }) ? 1 : 0);

		StageFLogBridgeState("after-destroy", bridgeX, bridgeY);

		pEngineer->SetTarget(pHut);
		pEngineer->SetDestination(pHut, true);
		pEngineer->QueueMission(Mission::Capture, true);
		const auto engineerCell = CellClass::Coord2Cell(pEngineer->GetCoords());
		A87::AuditLog("[A87] stagef engineer action case=%s mode=bridge-repair "
			"engineer=1 hut=1 hutCell=(%d,%d) bridgeCell=(%d,%d) "
			"engineerCell=(%d,%d) mission=Capture\n",
			g_stageFCase.CaseId, hutCell.X, hutCell.Y, bridgeX, bridgeY,
			engineerCell.X, engineerCell.Y);
	}

	// 0.8.21: the disarm fixture has to keep watching one specific bomb on one
	// specific carrier across frames, and storing a raw pointer across frames is
	// exactly the dangling-pointer hazard the plan forbids. ObjectClass exposes
	// no id lookup, so this re-finds the object by UniqueID every time and
	// re-checks IsAlive/Health/InLimbo before the caller touches it. A UniqueID
	// is never reused within a scenario, so a miss means the object is gone.
	TechnoClass* StageFFindTechnoById(uint32_t id)
	{
		if (id == 0)
			return nullptr;

		for (auto const pTechno : TechnoClass::Array)
		{
			if (!pTechno || pTechno->UniqueID != id)
				continue;

			if (!pTechno->IsAlive || pTechno->Health <= 0 || pTechno->InLimbo)
				return nullptr;

			return pTechno;
		}

		return nullptr;
	}

	// 0.8.21: log where the code that faults actually lives.
	//
	// docs/71 section 5 recorded that the previous fatal could not be attributed:
	// 0x505D7453 is not inside the gamemd image (0x400000-0xB93000) and does not
	// equal the Ares/Phobos preferred base, but the run never captured the real
	// load addresses, so no module could be named. Every run of these two cases
	// now prints the loaded base and size of each module once, which is enough to
	// turn any address a later fatal reports into "module + offset" offline.
	// Read-only: it enumerates the process's own module list and logs it.
	void StageFLogModuleBases(const char* pPhase)
	{
		HANDLE snapshot = CreateToolhelp32Snapshot(
			TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, GetCurrentProcessId());
		if (snapshot == INVALID_HANDLE_VALUE)
		{
			A87::AuditLog("[A87] stagef modules phase=%s snapshot=failed err=%lu\n",
				pPhase, GetLastError());
			return;
		}

		MODULEENTRY32 entry {};
		entry.dwSize = sizeof(entry);
		int count = 0;
		if (Module32First(snapshot, &entry))
		{
			do
			{
				// Only the modules a fault could plausibly be in. Listing all of
				// them every run would bury the rest of the case log.
				const char* name = entry.szModule;
				const bool interesting = _strcmpi(name, "gamemd.exe") == 0
					|| _strcmpi(name, "Phobos.dll") == 0
					|| _strcmpi(name, "Ares.dll") == 0
					|| _strcmpi(name, "SyringeEx.dll") == 0;
				if (interesting)
				{
					A87::AuditLog("[A87] stagef modules phase=%s module=%s base=0x%lX "
						"size=0x%lX end=0x%lX\n",
						pPhase, name,
						static_cast<unsigned long>(reinterpret_cast<uintptr_t>(entry.modBaseAddr)),
						static_cast<unsigned long>(entry.modBaseSize),
						static_cast<unsigned long>(reinterpret_cast<uintptr_t>(entry.modBaseAddr)
							+ entry.modBaseSize));
				}

				++count;
			} while (Module32Next(snapshot, &entry));
		}

		A87::AuditLog("[A87] stagef modules phase=%s summary enumerated=%d\n", pPhase, count);
		CloseHandle(snapshot);
	}

	// Engine queries can enter Ares/Phobos hooks. Keep them out of the observe
	// control and bracket each call so a crash does not erase its last boundary.
	// BombVisible is read, never forced.
	//
	// 0.8.21: the target is the recorded carrier UniqueID, not "an INIT on some
	// cell", so the probe can never end up describing a different unit than the
	// one the bomb was planted on.
	void StageFLogDisarmProbe(const char* pPhase)
	{
		auto const pEngineer = abstract_cast<FootClass*>(
			StageFFindTechno("A87ENGINEER", "ZJTRCountry"));
		auto const pTarget = abstract_cast<FootClass*>(
			StageFFindTechnoById(g_engDisarm.CarrierId));
		if (!pEngineer || !pTarget)
		{
			A87::AuditLog("[A87] stagef disarm-probe phase=%s engineer=%d target=%d "
				"carrierId=%u\n",
				pPhase, pEngineer ? 1 : 0, pTarget ? 1 : 0, g_engDisarm.CarrierId);
			return;
		}

		A87::AuditLog("[A87] stagef disarm-probe phase=%s call=MouseOverObject enter\n", pPhase);
		const int action = static_cast<int>(pEngineer->MouseOverObject(pTarget, false));
		A87::AuditLog("[A87] stagef disarm-probe phase=%s call=MouseOverObject leave action=%d\n", pPhase, action);
		A87::AuditLog("[A87] stagef disarm-probe phase=%s call=SelectWeapon enter\n", pPhase);
		const int weaponIndex = pEngineer->SelectWeapon(pTarget);
		A87::AuditLog("[A87] stagef disarm-probe phase=%s call=SelectWeapon leave index=%d\n", pPhase, weaponIndex);
		A87::AuditLog("[A87] stagef disarm-probe phase=%s call=GetWeapon enter\n", pPhase);
		auto const pWeapon = weaponIndex >= 0 ? pEngineer->GetWeapon(weaponIndex) : nullptr;
		A87::AuditLog("[A87] stagef disarm-probe phase=%s call=GetWeapon leave found=%d\n", pPhase, pWeapon ? 1 : 0);
		auto const pWarhead = pWeapon ? pWeapon->WeaponType
			? pWeapon->WeaponType->Warhead : nullptr : nullptr;
		const auto engineerCell = CellClass::Coord2Cell(pEngineer->GetCoords());
		const auto targetCell = CellClass::Coord2Cell(pTarget->GetCoords());
		const int distance = std::abs(engineerCell.X - targetCell.X)
			+ std::abs(engineerCell.Y - targetCell.Y);

		A87::AuditLog("[A87] stagef disarm-probe phase=%s frame=%d whatAction=%d "
			"selectWeapon=%d weapon=%s warhead=%s bombDisarm=%d "
			"engineerCell=(%d,%d) targetCell=(%d,%d) distance=%d "
			"attachedBomb=%d bombVisible=%d bombSight=%d\n",
			pPhase, Unsorted::CurrentFrame, action, weaponIndex,
			pWeapon && pWeapon->WeaponType && pWeapon->WeaponType->ID
				? pWeapon->WeaponType->ID : "none",
			pWarhead && pWarhead->ID ? pWarhead->ID : "none",
			pWarhead && pWarhead->BombDisarm ? 1 : 0,
			engineerCell.X, engineerCell.Y, targetCell.X, targetCell.Y, distance,
			pTarget->AttachedBomb ? 1 : 0, pTarget->BombVisible ? 1 : 0,
			pEngineer->GetTechnoType()
				&& pEngineer->GetTechnoType()->BombSight
				? pEngineer->GetTechnoType()->BombSight : 0);

		// Is the engineer actually registered as a bomb detector? BombListClass
		// keeps a Detectors vector and BombSight units are added to it by the
		// engine, so membership is a direct, non-invasive read of "the engineer is
		// the kind of unit that can see this bomb at all".
		bool registered = false;
		for (auto const pDetector : BombListClass::Instance.Detectors)
		{
			if (pDetector == pEngineer)
			{
				registered = true;
				break;
			}
		}

		A87::AuditLog("[A87] stagef disarm-probe phase=%s registeredDetector=%d "
			"controlledByPlayer=%d engineerMission=%d engineerTargetId=%u\n",
			pPhase, registered ? 1 : 0,
			pEngineer->Owner && pEngineer->Owner->IsControlledByCurrentPlayer() ? 1 : 0,
			static_cast<int>(pEngineer->CurrentMission),
			pEngineer->Target ? pEngineer->Target->UniqueID : 0u);
	}

	// Disarm case, 0.8.21 rewrite.
	//
	// The old fixture called BombListClass::Plant on an INIT and ordered the
	// engineer in the same frame. docs/71 section 4 showed that run was the only
	// one that fatal-errored while the real-IVAN control over the same window was
	// clean, and that INIT has no bomb capability at all (Primary=PsychicJab), so
	// the bomb it produced was never a real one. This version therefore plants
	// nothing. It points a real Crazy Ivan at a real carrier with the ordinary
	// SetTarget + QueueMission(Attack) pair a player's click produces, and lets
	// the engine's own weapon -> Plant path do the rest.
	//
	// Two properties matter for the evidence and are enforced here:
	//  - the bomb must actually exist before anything else happens. With a real
	//    Ivan walking to the carrier the plant lands on an unpredictable frame,
	//    so the case is a per-frame state machine (StageFDisarmTick) instead of a
	//    single action at frame 90.
	//  - only one bomb may ever be in play. The Ivan is put on Guard right after
	//    it plants so it cannot walk onto a second carrier, and the case aborts
	//    rather than continuing if a second carrier is found carrying a bomb.
	void StageFSetupDisarm()
	{
		auto const pEngineer = abstract_cast<FootClass*>(
			StageFFindTechno("A87ENGINEER", "ZJTRCountry"));
		// The carrier is the recorded A87N recruit at the anchor cell. The planter is
		// the recorded Russian IVAN, found by type and owner rather than by cell:
		// under Hunt it starts walking the moment the scenario loads, and the
		// 0.8.21 run that first reached this code found the Ivan already at
		// (111,42) instead of its (111,43) start, so an anchor-cell lookup
		// reported "planter=0" for a map that plainly had one. The carrier, by
		// contrast, is on Guard and does stay on its cell.
		//
		// Both units come from the case generator with explicit owners so the two
		// are hostile, which is what makes the Ivan willing to plant at all.
		auto const pCarrier = abstract_cast<FootClass*>(
			StageFFindTechno(g_engDisarm.CarrierType, g_engDisarm.CarrierOwner,
				g_engDisarm.CarrierX, g_engDisarm.CarrierY));
		auto const pPlanter = StageFFindTechno(g_engDisarm.PlanterType, g_engDisarm.PlanterOwner);

		if (!pEngineer || !pCarrier || !pPlanter)
		{
			A87::AuditLog("[A87] stagef engineer action case=%s mode=disarm "
				"aborted engineer=%d carrier=%d planter=%d\n",
				g_stageFCase.CaseId, pEngineer ? 1 : 0, pCarrier ? 1 : 0, pPlanter ? 1 : 0);
			return;
		}

		if (pCarrier->UniqueID == pPlanter->UniqueID)
		{
			A87::AuditLog("[A87] stagef engineer action case=%s mode=disarm "
				"aborted reason=carrier-is-planter id=%u\n",
				g_stageFCase.CaseId, pCarrier->UniqueID);
			return;
		}

		g_engDisarm.CarrierId = pCarrier->UniqueID;
		g_engDisarm.PlanterId = pPlanter->UniqueID;
		const auto carrierCell = CellClass::Coord2Cell(pCarrier->GetCoords());
		const auto planterCell = CellClass::Coord2Cell(pPlanter->GetCoords());
		g_engDisarm.CarrierX = carrierCell.X;
		g_engDisarm.CarrierY = carrierCell.Y;
		g_engDisarm.PlanterX = planterCell.X;
		g_engDisarm.PlanterY = planterCell.Y;
		g_engDisarm.Setup = true;

		const auto engineerCell = CellClass::Coord2Cell(pEngineer->GetCoords());
		A87::AuditLog("[A87] stagef engineer action case=%s mode=disarm "
			"disarmMode=%s engineerCell=(%d,%d) carrierCell=(%d,%d) "
			"planterCell=(%d,%d) engineerType=%s carrierType=%s planterType=%s "
			"carrierId=%u planterId=%u\n",
			g_stageFCase.CaseId, DisarmMode,
			engineerCell.X, engineerCell.Y, carrierCell.X, carrierCell.Y,
			planterCell.X, planterCell.Y,
			pEngineer->GetTechnoType() && pEngineer->GetTechnoType()->ID
				? pEngineer->GetTechnoType()->ID : "none",
			pCarrier->GetTechnoType() && pCarrier->GetTechnoType()->ID
				? pCarrier->GetTechnoType()->ID : "none",
			pPlanter->GetTechnoType() && pPlanter->GetTechnoType()->ID
				? pPlanter->GetTechnoType()->ID : "none",
			pCarrier->UniqueID, pPlanter->UniqueID);

		if (_strcmpi(DisarmMode, "observe") != 0)
		{
			StageFLogDisarmProbe("before-plant");
		}

		// 0.8.21, second revision: the plant is driven by an explicit order, and the
		// fatal that briefly looked like an ordering problem was a defect in the
		// log line right below these calls.
		//
		// What actually happened: the earlier version of that line read
		// "...disarmMode=%s action=..." but passed the planter's UniqueID where the
		// char* belonged. vfprintf therefore treated 0x1032015 as a string pointer
		// and walked it. The fixture's own module-base log put the faulting
		// address at Phobos+0xC25C0, a bounded NUL-scan, which is that read. The
		// defect is fixed, and scripts/verify_a87_auditlog_formats.py now fails the
		// build inputs if any AuditLog call repeats it.
		//
		// So the explicit order stays, because it is what makes the run
		// interpretable: Hunt picks the nearest hostile, and the engineer is parked
		// one cell from the carrier. Without an order the Ivan planted on the
		// engineer first (observed at frame 32, before this code even armed at
		// frame 90) and the case never reached the defuse. SetTarget pins the bomb
		// to the recorded carrier; the engineer order later in this function is
		// then the only other order the case issues.
		//
		// Each call is bracketed by its own log line. The first 0.8.21 run faulted
		// with no boundary after the setup line, which made "which call did it"
		// unanswerable; the boundaries make any future fault self-locating.
		StageFLogModuleBases("disarm-setup");

		A87::AuditLog("[A87] stagef disarm-order call=SetTarget enter planterId=%u "
			"carrierId=%u\n", pPlanter->UniqueID, pCarrier->UniqueID);
		pPlanter->SetTarget(pCarrier);
		A87::AuditLog("[A87] stagef disarm-order call=SetTarget leave\n");
		A87::AuditLog("[A87] stagef disarm-order call=SetDestination enter\n");
		pPlanter->SetDestination(pCarrier, true);
		A87::AuditLog("[A87] stagef disarm-order call=SetDestination leave\n");
		A87::AuditLog("[A87] stagef disarm-order call=QueueMission enter mission=Attack\n");
		pPlanter->QueueMission(Mission::Attack, true);
		A87::AuditLog("[A87] stagef disarm-order call=QueueMission leave mission=Attack\n");

		g_engDisarm.PlantRequested = true;
		g_engDisarm.RequestFrame = Unsorted::CurrentFrame;

		A87::AuditLog("[A87] stagef engineer action case=%s mode=disarm "
			"disarmMode=%s action=ivan-attack-carrier order=SetTarget+Attack "
			"planterId=%u carrierId=%u carrierHp=%d engineerId=%u requestFrame=%d\n",
			g_stageFCase.CaseId, DisarmMode,
			pPlanter->UniqueID, pCarrier->UniqueID,
			pCarrier->Health, pEngineer->UniqueID, g_engDisarm.RequestFrame);
	}

	// Per-frame driver for the e-disarm case. Called from the same tick that runs
	// the baseline/mid/final snapshots, so the case reacts to the engine actually
	// producing the bomb instead of assuming a frame.
	void StageFDisarmTick()
	{
		if (!g_engDisarm.Setup)
			return;

		const int frame = Unsorted::CurrentFrame;
		auto const pCarrier = abstract_cast<FootClass*>(
			StageFFindTechnoById(g_engDisarm.CarrierId));

		// Before the plant: nothing else to do but make sure it still happens.
		// Give up rather than run to the end of the scenario if the Ivan never
		// plants, so a run that cannot reach the feature says so instead of
		// looking like a defuse that failed.
		if (!g_engDisarm.Planted)
		{
			if (!pCarrier)
			{
				if (!g_engDisarm.OrderIssued)
				{
					g_engDisarm.OrderIssued = true;
					A87::AuditLog("[A87] stagef engineer action case=%s mode=disarm "
						"aborted reason=carrier-lost frame=%d carrierId=%u\n",
						g_stageFCase.CaseId, frame, g_engDisarm.CarrierId);
				}

				return;
			}

			if (pCarrier->AttachedBomb)
			{
				g_engDisarm.Planted = true;
				g_engDisarm.PlantedFrame = frame;

				// Read the countdown the engine itself stored. The whole
				// acceptance turns on "past the real detonation frame", so it is
				// captured from the bomb object rather than recomputed from
				// Rules/IvanTimedDelay.
				g_engDisarm.PlantingFrame = -1;
				g_engDisarm.DetonationFrame = -1;
				for (auto const pBomb : BombListClass::Instance.Bombs)
				{
					if (!pBomb)
						continue;

					auto const pBombTarget = abstract_cast<ObjectClass*>(pBomb->Target);
					if (!pBombTarget || pBombTarget->UniqueID != g_engDisarm.CarrierId)
						continue;

					g_engDisarm.PlantingFrame = pBomb->PlantingFrame;
					g_engDisarm.DetonationFrame = pBomb->DetonationFrame;
					break;
				}

				A87::AuditLog("[A87] stagef engineer action case=%s mode=disarm "
					"engineer=1 target=%s targetId=%u targetCell=(%d,%d) targetHp=%d "
					"attachedBomb=1 bombVisible=%d bombs=%d plantedFrame=%d "
					"plantingFrame=%d detonationFrame=%d\n",
					g_stageFCase.CaseId, g_engDisarm.CarrierType, pCarrier->UniqueID,
					g_engDisarm.CarrierX, g_engDisarm.CarrierY, pCarrier->Health,
					pCarrier->BombVisible ? 1 : 0,
					BombListClass::Instance.Bombs.Count, frame,
					g_engDisarm.PlantingFrame, g_engDisarm.DetonationFrame);
				StageFLogBombList("after-plant");
				StageFLogEngineerCase("after-plant");

				// The Ivan has done its job. Put it on Guard so it cannot walk off
				// and plant a second bomb on something else, which would make the
				// later "the bomb list is empty" assertion meaningless. It is left
				// alive on purpose: the bomb's Owner points at it, and deleting or
				// blowing up the planter is exactly what docs/71 could not rule out
				// as a cause of the previous fatal.
				auto const pPlanter = StageFFindTechnoById(g_engDisarm.PlanterId);
				if (pPlanter)
				{
					pPlanter->QueueMission(Mission::Guard, true);
					const auto planterCellNow = CellClass::Coord2Cell(pPlanter->GetCoords());
					A87::AuditLog("[A87] stagef engineer action case=%s mode=disarm "
						"planter-guard planterId=%u planterCell=(%d,%d) alive=1\n",
						g_stageFCase.CaseId, pPlanter->UniqueID,
						planterCellNow.X, planterCellNow.Y);
				}
				else
				{
					A87::AuditLog("[A87] stagef engineer action case=%s mode=disarm "
						"planter-guard planterId=%u alive=0\n",
						g_stageFCase.CaseId, g_engDisarm.PlanterId);
				}

				// Mode=observe: stop here on purpose. No engineer order at all, so
				// the countdown runs to its end and the log answers the question
				// docs/69 left open -- did the real bomb detonate by itself, and did
				// anything fatal happen without a command?
				if (_strcmpi(DisarmMode, "observe") == 0)
				{
					g_engDisarm.OrderIssued = true;
					A87::AuditLog("[A87] stagef engineer action case=%s mode=disarm "
						"disarmMode=observe order=none control=1\n", g_stageFCase.CaseId);
					return;
				}

				StageFLogDisarmProbe("after-plant");

				// Mode=probe: also no order, but the state is re-read at every
				// snapshot so BombVisible/BombSight/WhatAction are seen changing (or
				// not) over time.
				if (_strcmpi(DisarmMode, "probe") == 0)
				{
					g_engDisarm.OrderIssued = true;
					A87::AuditLog("[A87] stagef engineer action case=%s mode=disarm "
						"disarmMode=probe order=none control=1\n", g_stageFCase.CaseId);
					return;
				}

				// Mission::Attack(1), not Mission::Capture(8) and not
				// Mission::Enter(7). docs/69's static analysis points at this order,
				// and reading the two runtime tables confirms it end to end:
				//   ObjectClickedAction 0x51F190 calls WhatAction, gets
				//     Action::DisarmBomb (=57) from the Phobos hook, indexes the
				//     byte table at 0x51F20C with 57-1 and jumps through 0x51F1FC.
				//     Byte 56 of that table is 2 and jump slot 2 is 0x51F1C2 =
				//     `mov eax,5` -- Action::Attack.
				//   The Foot handler 0x4D74E0 then indexes the byte table at
				//     0x4D7D04 with Action-1; byte 4 is 4, and jump slot 4 is
				//     0x4D769F, which calls vtable+0x9c then QueueMission(1).
				// 1 is Mission::Attack. So the engine defuses by attacking the
				// carrier with the DefuseKit, whose Warhead=BombDisarm performs the
				// defuse on impact. Capture and Enter were both wrong targets for
				// this engine version.
				//
				// The order is deliberately NOT issued here. On this frame the plant
				// has just been noticed, and the 0.8.21 run proved the engine has not
				// made the bomb visible yet -- its own probe read bombVisible=0 on
				// exactly this frame. The Phobos hook needs AttachedBomb *and*
				// BombVisible before it will even offer DisarmBomb, so ordering now
				// would be ordering something that cannot become a defuse. The order
				// waits for the frame after the bomb becomes visible; see
				// StageFDisarmTryOrder.
				StageFDisarmTryOrder();
			}
			else if (frame >= 900 && !g_engDisarm.OrderIssued)
			{
				// The countdown runs on IvanTimedDelay frames after the plant, so
				// 900 frames is far past any legitimate plant frame. Reaching this
				// means the real Ivan never planted on the recorded carrier.
				g_engDisarm.OrderIssued = true;
				A87::AuditLog("[A87] stagef engineer action case=%s mode=disarm "
					"aborted reason=no-plant frame=%d carrierId=%u "
					"carrierAttachedBomb=0 bombs=%d\n",
					g_stageFCase.CaseId, frame, g_engDisarm.CarrierId,
					BombListClass::Instance.Bombs.Count);
			}

			return;
		}

		// Planted. Attack mode issues its order only once the engine has made the
		// bomb visible; observe and probe never get here because they set
		// OrderIssued at the plant.
		StageFDisarmTryOrder();

		// After the plant: nothing is ordered in observe mode, and in attack mode
		// the engineer order has already been issued. What is left to watch is
		// whether a *second* bomb appears on the carrier, which would mean some
		// other unit planted one and would quietly satisfy "the bomb went away".
		// Sampled rather than logged every frame: the earlier version logged the
		// whole bomb list each tick and buried the case log in hundreds of lines.
		if (!pCarrier || !g_engDisarm.OrderIssued)
			return;

		if (frame % 60 == 0
			&& BombListClass::Instance.Bombs.Count > 0 && pCarrier->AttachedBomb)
		{
			StageFLogBombList("post-order");
		}
	}

	// Issues the engineer's defuse order, but only once the bomb is genuinely visible.
	//
	// 0.8.21: the plant and the visibility of that plant are separate engine
	// events. BombListClass::Update maintains AttachedBomb's companion
	// BombVisible from the detector list, and the Phobos hook at 0x51E462 only
	// offers Action::DisarmBomb when AttachedBomb **and** BombVisible are both
	// set. The first attack run ordered the engineer on the same frame the plant
	// was noticed, and the fixture's own probe read bombVisible=0 on exactly that
	// frame -- so that order could not have become a defuse no matter what
	// happened next. Waiting for the engine's flag is what makes the order real.
	//
	// Called every frame while the case is live; it is a no-op unless the plant
	// has happened, the bomb is visible, and no order has been issued yet.
	void StageFDisarmTryOrder()
	{
		if (!g_engDisarm.Setup || !g_engDisarm.Planted || g_engDisarm.OrderIssued)
			return;

		const int frame = Unsorted::CurrentFrame;
		auto const pCarrier = abstract_cast<FootClass*>(
			StageFFindTechnoById(g_engDisarm.CarrierId));
		if (!pCarrier || !pCarrier->AttachedBomb)
			return;

		// Not visible yet. Give the engine until well before the countdown ends so
		// a run that never becomes visible aborts with a reason instead of looking
		// like a defuse that failed. BombList::UpdateDelay defaults to 100 frames,
		// so visibility normally appears long before this deadline.
		if (!pCarrier->BombVisible)
		{
			if (g_engDisarm.DetonationFrame > 0
				&& frame >= g_engDisarm.DetonationFrame - 120)
			{
				g_engDisarm.OrderIssued = true;
				A87::AuditLog("[A87] stagef engineer action case=%s mode=disarm "
					"aborted reason=bomb-never-visible frame=%d carrierId=%u "
					"bombVisible=0 detonationFrame=%d\n",
					g_stageFCase.CaseId, frame, g_engDisarm.CarrierId,
					g_engDisarm.DetonationFrame);
			}

			return;
		}

		if (g_engDisarm.VisibleFrame < 0)
		{
			g_engDisarm.VisibleFrame = frame;
			A87::AuditLog("[A87] stagef engineer action case=%s mode=disarm "
				"bomb-visible carrierId=%u bombVisible=1 visibleFrame=%d "
				"plantedFrame=%d detonationFrame=%d\n",
				g_stageFCase.CaseId, g_engDisarm.CarrierId, frame,
				g_engDisarm.PlantedFrame, g_engDisarm.DetonationFrame);
			StageFLogDisarmProbe("at-visible");
			// One frame of separation is enough for the flag, but the probe above
			// has now shown the engine what the engineer would do; the order goes
			// out on the following frame so the log records the engine's answer
			// *before* the order rather than after.
			return;
		}

		if (frame <= g_engDisarm.VisibleFrame)
			return;

		auto const pEngineer = abstract_cast<FootClass*>(
			StageFFindTechno("A87ENGINEER", "ZJTRCountry"));
		if (!pEngineer)
		{
			g_engDisarm.OrderIssued = true;
			A87::AuditLog("[A87] stagef engineer action case=%s mode=disarm "
				"aborted reason=no-engineer-after-plant frame=%d\n",
				g_stageFCase.CaseId, frame);
			return;
		}

		// Bracketed call by call, for the same reason as the planter order: the
		// first 0.8.21 fatal faulted inside this region with no boundary to say
		// which call did it.
		A87::AuditLog("[A87] stagef disarm-order call=engineer-SetTarget enter "
			"engineerId=%u carrierId=%u\n", pEngineer->UniqueID, pCarrier->UniqueID);
		pEngineer->SetTarget(pCarrier);
		A87::AuditLog("[A87] stagef disarm-order call=engineer-SetTarget leave\n");
		A87::AuditLog("[A87] stagef disarm-order call=engineer-SetDestination enter\n");
		pEngineer->SetDestination(pCarrier, true);
		A87::AuditLog("[A87] stagef disarm-order call=engineer-SetDestination leave\n");
		A87::AuditLog("[A87] stagef disarm-order call=engineer-QueueMission enter "
			"mission=Attack\n");
		pEngineer->QueueMission(Mission::Attack, true);
		A87::AuditLog("[A87] stagef disarm-order call=engineer-QueueMission leave "
			"mission=Attack\n");

		g_engDisarm.OrderIssued = true;
		const auto engineerCellNow = CellClass::Coord2Cell(pEngineer->GetCoords());
		A87::AuditLog("[A87] stagef engineer action case=%s mode=disarm "
			"disarmMode=attack mission=Attack engineerId=%u engineerCell=(%d,%d) "
			"targetCell=(%d,%d) targetId=%u bombVisible=%d orderFrame=%d "
			"detonationFrame=%d\n",
			g_stageFCase.CaseId, pEngineer->UniqueID,
			engineerCellNow.X, engineerCellNow.Y,
			g_engDisarm.CarrierX, g_engDisarm.CarrierY, pCarrier->UniqueID,
			pCarrier->BombVisible ? 1 : 0, frame, g_engDisarm.DetonationFrame);
	}

	// Called from the mid and final snapshots so the state change is logged even
	// when the engineer never finishes the job: an unchanged bridge or a still
	// attached bomb is exactly the evidence a failed case needs.
	void StageFLogEngineerCase(const char* pPhase)
	{
		if (g_engBridge.CellX >= 0)
		{
			StageFLogBridgeState(pPhase, g_engBridge.CellX, g_engBridge.CellY);
			StageFLogHutState(pPhase, StageFFindRepairHut());
		}

		if (g_engDisarm.Setup)
		{
			// 0.8.21: tracked by UniqueID, not by cell. The carrier can be shuffled
			// by the blast or walked into, and "some unit is on that cell" is not
			// the same claim as "the bomb carrier is still there".
			auto const pCarrier = abstract_cast<FootClass*>(
				StageFFindTechnoById(g_engDisarm.CarrierId));
			const auto carrierCell = pCarrier
				? CellClass::Coord2Cell(pCarrier->GetCoords())
				: CellStruct { -1, -1 };
			A87::AuditLog("[A87] stagef engineer-disarm phase=%s id=%u cell=(%d,%d) found=%d "
				"attachedBomb=%d bombVisible=%d bombs=%d hp=%d\n",
				pPhase, g_engDisarm.CarrierId, carrierCell.X, carrierCell.Y,
				pCarrier ? 1 : 0,
				pCarrier && pCarrier->AttachedBomb ? 1 : 0,
				pCarrier && pCarrier->BombVisible ? 1 : 0,
				BombListClass::Instance.Bombs.Count,
				pCarrier ? pCarrier->Health : -1);

			// 0.8.19: the bomb object and the engine's own view of the target at
			// every snapshot. The control (Mode=observe) needs this to tell
			// "still ticking" from "already detonated" from "defused", which
			// Bombs.Count alone cannot do.
			StageFLogBombList(pPhase);
			if (_strcmpi(DisarmMode, "observe") != 0)
			{
				StageFLogDisarmProbe(pPhase);
			}
		}
	}

	void StageFTriggerGrouping()
	{
		int statues = 0;
		for (auto const pTechno : TechnoClass::Array)
		{
			auto const pStatue = abstract_cast<BuildingClass*>(pTechno);
			if (!pStatue || !pStatue->IsAlive || pStatue->InLimbo || !pStatue->Type
				|| _strcmpi(pStatue->Type->ID, "A87BELIEF") != 0)
				continue;

			A87::OnStatuePlaced(pStatue);
			++statues;
		}

		A87::AuditLog("[A87] stagef grouping action case=%s statues=%d\n",
			g_stageFCase.CaseId, statues);
	}

	void StageFCheckNeutralSelection()
	{
		for (auto const pTypeId : { "A87BLUE", "A87YELLOW" })
		{
			auto const pTechno = StageFFindTechno(pTypeId, "Neutral");
			const bool controlled = pTechno && pTechno->Owner
				&& pTechno->Owner->IsControlledByCurrentPlayer();
			const bool selectable = pTechno && pTechno->CanBeSelected()
				&& pTechno->CanBeSelectedNow() && !pTechno->InLimbo;
			const bool uiEligible = controlled && selectable;
			A87::AuditLog("[A87] stagef neutral-selection case=%s type=%s found=%d "
				"controlled=%d selectable=%d uiEligible=%d mission=%d target=%s\n",
				g_stageFCase.CaseId, pTypeId, pTechno ? 1 : 0,
				controlled ? 1 : 0, selectable ? 1 : 0, uiEligible ? 1 : 0,
				pTechno ? static_cast<int>(pTechno->CurrentMission) : -1,
				pTechno && pTechno->Target && abstract_cast<TechnoClass*>(pTechno->Target)
					&& abstract_cast<TechnoClass*>(pTechno->Target)->GetTechnoType()
					? abstract_cast<TechnoClass*>(pTechno->Target)->GetTechnoType()->ID
					: "none");
		}
	}

	void StageFDetonateArea(const char* pWeaponType, const char* pKillerType, const char* pKillerOwner,
		const char* pVictimType, const char* pVictimOwner, short victimX, short victimY,
		int damage, int killerRank = -1)
	{
		// killerRank >= 0 picks the source by rank instead of "the first one of that
		// type", which is what the wx-rookie / wx-veteran / wx-elite cases need: the
		// map keeps several Wanxiang tanks and only one of them carries the rank the
		// case is about.
		auto const pKiller = killerRank < 0
			? StageFFindTechno(pKillerType, pKillerOwner)
			: [&]
			{
				for (auto const pTechno : TechnoClass::Array)
				{
					if (!pTechno || !pTechno->IsAlive || pTechno->Health <= 0 || pTechno->InLimbo)
						continue;

					auto const pType = pTechno->GetTechnoType();
					if (!pType || !pType->ID || _strcmpi(pType->ID, pKillerType) != 0)
						continue;

					if (pKillerOwner && _strcmpi(StageFOwnerId(pTechno), pKillerOwner) != 0)
						continue;

					const int rank = pTechno->Veterancy.IsElite()
						? 2 : (pTechno->Veterancy.IsVeteran() ? 1 : 0);
					if (rank == killerRank)
						return pTechno;
				}

				return static_cast<TechnoClass*>(nullptr);
			}();
		auto const pVictim = StageFFindTechno(pVictimType, pVictimOwner, victimX, victimY);
		auto const pWeapon = WeaponTypeClass::Find(pWeaponType);
		if (!pKiller || !pVictim || !pWeapon)
		{
			A87::AuditLog("[A87] stagef detonate case=%s aborted killer=%d victim=%d weapon=%d\n",
				g_stageFCase.CaseId, pKiller ? 1 : 0, pVictim ? 1 : 0, pWeapon ? 1 : 0);
			return;
		}

		WeaponTypeExt::DetonateAt(pWeapon, pVictim, pKiller, damage, pKiller->Owner);
		A87::AuditLog("[A87] stagef detonate case=%s weapon=%s killer=%s victim=%s "
			"cell=(%d,%d) damage=%d\n",
			g_stageFCase.CaseId, pWeaponType, pKillerType, pVictimType,
			victimX, victimY, damage);
	}

	void StageFRunPressure()
	{
		auto const pKiller = StageFFindTechno("A87YZJ", "ZJTRCountry");
		auto const pWeapon = WeaponTypeClass::Find("BlimpBomb");
		if (!pKiller || !pWeapon)
		{
			A87::AuditLog("[A87] stagef pressure case=%s aborted killer=%d weapon=%d\n",
				g_stageFCase.CaseId, pKiller ? 1 : 0, pWeapon ? 1 : 0);
			return;
		}

		int detonations = 0;
		for (; detonations < 20; ++detonations)
		{
			TechnoClass* pVictim = nullptr;
			for (auto const pTechno : TechnoClass::Array)
			{
				if (!pTechno || !pTechno->IsAlive || pTechno->Health <= 0 || pTechno->InLimbo
					|| _strcmpi(StageFOwnerId(pTechno), "Russians") != 0)
					continue;

				auto const pType = pTechno->GetTechnoType();
				if (pType && pType->ID
					&& (_strcmpi(pType->ID, "A87KUANG") == 0 || _strcmpi(pType->ID, "A87TY") == 0))
				{
					pVictim = pTechno;
					break;
				}
			}

			if (!pVictim)
				break;

			WeaponTypeExt::DetonateAt(pWeapon, pVictim, pKiller, 5000, pKiller->Owner);
		}

		A87::AuditLog("[A87] stagef pressure case=%s detonations=%d\n",
			g_stageFCase.CaseId, detonations);
	}

	bool StageFPlaceSwapFixture(FootClass* pSource, FootClass* pTarget,
		short sourceX, short sourceY, bool sourceOnBridge,
		short targetX, short targetY, bool targetOnBridge,
		int synthetic, const char* pMode)
	{
		const CellStruct sourceCell { sourceX, sourceY };
		const CellStruct targetCell { targetX, targetY };
		auto const pSourceCell = MapClass::Instance.TryGetCellAt(sourceCell);
		auto const pTargetCell = MapClass::Instance.TryGetCellAt(targetCell);
		if (!pSource || !pTarget || !pSourceCell || !pTargetCell)
		{
			A87::AuditLog("[A87] stagef swap-fixture case=%s mode=%s aborted "
				"source=%d target=%d sourceCell=%d targetCell=%d\n",
				g_stageFCase.CaseId, pMode, pSource ? 1 : 0, pTarget ? 1 : 0,
				pSourceCell ? 1 : 0, pTargetCell ? 1 : 0);
			return false;
		}

		pSource->AbortMotion();
		pTarget->AbortMotion();
		pSource->SetDestination(nullptr, false);
		pTarget->SetDestination(nullptr, false);
		pSource->QueueMission(Mission::Sleep, true);
		pTarget->QueueMission(Mission::Sleep, true);

		// Lift both objects before placing either one. This is deliberately the same
		// occupancy discipline as the production swap path. The synthetic flag is
		// chosen by the caller: the top->under bridge state is natural play, the
		// reverse under->top start is not reachable through normal pathfinding.
		pSource->Mark(MarkType::Up);
		pTarget->Mark(MarkType::Up);
		pSource->OnBridge = sourceOnBridge;
		pTarget->OnBridge = targetOnBridge;
		pSource->SetLocation(sourceOnBridge
			? pSourceCell->GetCoordsWithBridge() : pSourceCell->GetCoords());
		pTarget->SetLocation(targetOnBridge
			? pTargetCell->GetCoordsWithBridge() : pTargetCell->GetCoords());
		pSource->Mark(MarkType::Down);
		pTarget->Mark(MarkType::Down);

		const auto actualSource = CellClass::Coord2Cell(pSource->GetCoords());
		const auto actualTarget = CellClass::Coord2Cell(pTarget->GetCoords());
		A87::AuditLog("[A87] stagef swap-fixture case=%s mode=%s synthetic=%d "
			"source=%s id=%u cell=(%d,%d) z=%d bridge=%d containsBridge=%d "
			"target=%s id=%u cell=(%d,%d) z=%d bridge=%d containsBridge=%d\n",
			g_stageFCase.CaseId, pMode, synthetic,
			pSource->GetTechnoType()->ID, pSource->UniqueID,
			actualSource.X, actualSource.Y, pSource->GetCoords().Z,
			pSource->OnBridge ? 1 : 0, pSourceCell->ContainsBridge() ? 1 : 0,
			pTarget->GetTechnoType()->ID, pTarget->UniqueID,
			actualTarget.X, actualTarget.Y, pTarget->GetCoords().Z,
			pTarget->OnBridge ? 1 : 0, pTargetCell->ContainsBridge() ? 1 : 0);

		return actualSource.X == sourceX && actualSource.Y == sourceY
			&& actualTarget.X == targetX && actualTarget.Y == targetY;
	}

	// Mirrors the production swap precheck call shape so the harness asks the same
	// engine question the runtime will ask (ignoreInfantry/ignoreVehicles set, level
	// -1, and the layer the mover ends up on).
	bool StageFCanStandOn(CellClass* pCell, TechnoTypeClass* pType, bool isBridge)
	{
		if (!pCell || !pType)
			return false;

		return pCell->IsClearToMove(pType->SpeedType, true, true, -1,
			pType->MovementZone, -1, isBridge);
	}

	// Deterministic terrain-bridge discovery for FC07 (docs/58 section 4.1). A
	// candidate must really report ContainsBridge() AND carry a tile from the
	// TEMPERATE Bridges tileset (absolute tiles 277..292); the scan is confined to
	// the footprint neighbourhood of the lab source (tile 280 at x=100..104 /
	// y=148..150) so an unrelated bridge elsewhere on the map can never be picked
	// by accident. The returned pair is a deck cell A87FC can legally stand on at
	// bridge height plus a distinct under cell INIT can stand under -- both genuine
	// bridge cells, so both branches exercise the production precheck against real
	// bridge layers instead of a fabricated outcome.
	bool StageFFindTerrainBridgeFixture(FootClass* pSource, FootClass* pTarget,
		bool reverse, short& sourceX, short& sourceY, short& targetX, short& targetY)
	{
		if (!pSource || !pTarget)
			return false;

		auto const pSourceType = pSource->GetTechnoType();
		auto const pTargetType = pTarget->GetTechnoType();
		if (!pSourceType || !pTargetType)
			return false;

		struct Candidate
		{
			short X;
			short Y;
			int Tile;
			int Level;
			unsigned int Flags;
			bool Deck;
			bool Under;
		};

		std::vector<Candidate> candidates;
		int bridgeFlagged = 0;   // ContainsBridge()==1 regardless of tileset
		int tilesetOnly = 0;     // Bridges tileset tile without the bridge flag

		// Diagnostic (DevBuild only): authoritative full-map sweep for any cell the
		// engine actually marks as a bridge. docs/57 section 3.3 inferred from one
		// old log that the tile 280 footprint establishes CellFlags::BridgeHead; the
		// recorded sweep either confirms that or shows the map has no bridge cell at
		// all, so the FC07 conclusion rests on the engine state, not one coordinate.
		{
			int cbCount = 0;
			int cbExCount = 0;
			int ownerCount = 0;
			int logged = 0;
			for (short sy = 1; sy < 200; ++sy)
			{
				for (short sx = 1; sx < 200; ++sx)
				{
					auto const pCell = MapClass::Instance.TryGetCellAt(CellStruct { sx, sy });
					if (!pCell)
						continue;

					const bool cb = pCell->ContainsBridge();
					const bool cbEx = pCell->ContainsBridgeEx();
					const bool owner = pCell->BridgeOwnerCell != nullptr;
					if (!cb && !cbEx && !owner)
						continue;

					if (cb) ++cbCount;
					if (cbEx) ++cbExCount;
					if (owner) ++ownerCount;
					if (logged < 40)
					{
						++logged;
						A87::AuditLog("[A87] stagef bridge-sweep cell=(%d,%d) tile=%d "
							"level=%d flags=%u containsBridge=%d containsBridgeEx=%d "
							"ownerCell=%d\n",
							sx, sy, pCell->IsoTileTypeIndex, static_cast<int>(pCell->Level),
							static_cast<unsigned int>(pCell->Flags),
							cb ? 1 : 0, cbEx ? 1 : 0, owner ? 1 : 0);
					}
				}
			}
			A87::AuditLog("[A87] stagef bridge-sweep-summary containsBridgeCells=%d "
				"containsBridgeExCells=%d ownerCells=%d\n", cbCount, cbExCount, ownerCount);
		}

		for (short y = 146; y <= 152; ++y)
		{
			for (short x = 98; x <= 106; ++x)
			{
				auto const pCell = MapClass::Instance.TryGetCellAt(CellStruct { x, y });
				if (!pCell)
					continue;

				const int tile = pCell->IsoTileTypeIndex;
				const bool containsBridge = pCell->ContainsBridge();
				const bool tilesetTile = tile >= 277 && tile <= 292;
				if (!containsBridge && !tilesetTile)
					continue;

				A87::AuditLog("[A87] stagef terrain-probe cell=(%d,%d) tile=%d level=%d "
					"flags=%u containsBridge=%d tilesetTile=%d\n",
					x, y, tile, static_cast<int>(pCell->Level),
					static_cast<unsigned int>(pCell->Flags),
					containsBridge ? 1 : 0, tilesetTile ? 1 : 0);

				if (containsBridge)
					++bridgeFlagged;
				else
					++tilesetOnly;

				if (!containsBridge || !tilesetTile)
					continue;

				const Candidate candidate {
					pCell->MapCoords.X, pCell->MapCoords.Y, tile,
					static_cast<int>(pCell->Level), static_cast<unsigned int>(pCell->Flags),
					StageFCanStandOn(pCell, pSourceType, true),
					StageFCanStandOn(pCell, pTargetType, false)
				};
				A87::AuditLog("[A87] stagef terrain-bridge cell=(%d,%d) tile=%d level=%d "
					"flags=%u containsBridge=1 deckStandable=%d underStandable=%d\n",
					candidate.X, candidate.Y, candidate.Tile, candidate.Level,
					candidate.Flags, candidate.Deck ? 1 : 0, candidate.Under ? 1 : 0);
				candidates.push_back(candidate);
			}
		}

		// Deterministic choice: the first candidate (scan order, so lowest y then x)
		// the source can stand on at bridge height is the deck cell, and the first
		// distinct candidate the target can stand under is the under cell.
		int deckIndex = -1;
		for (int i = 0; i < static_cast<int>(candidates.size()); ++i)
		{
			if (candidates[i].Deck)
			{
				deckIndex = i;
				break;
			}
		}

		int underIndex = -1;
		for (int i = 0; deckIndex >= 0 && i < static_cast<int>(candidates.size()); ++i)
		{
			if (i != deckIndex && candidates[i].Under)
			{
				underIndex = i;
				break;
			}
		}

		if (deckIndex < 0 || underIndex < 0)
		{
			A87::AuditLog("[A87] stagef terrain-bridge selection aborted case=%s reverse=%d "
				"candidates=%u deckStandable=%d underStandable=%d bridgeFlagged=%d tilesetOnly=%d\n",
				g_stageFCase.CaseId, reverse ? 1 : 0,
				static_cast<unsigned int>(candidates.size()),
				deckIndex >= 0 ? 1 : 0, underIndex >= 0 ? 1 : 0,
				bridgeFlagged, tilesetOnly);
			return false;
		}

		const int sourceIndex = reverse ? underIndex : deckIndex;
		const int targetIndex = reverse ? deckIndex : underIndex;
		sourceX = candidates[sourceIndex].X;
		sourceY = candidates[sourceIndex].Y;
		targetX = candidates[targetIndex].X;
		targetY = candidates[targetIndex].Y;
		A87::AuditLog("[A87] stagef terrain-bridge selected case=%s reverse=%d "
			"sourceCell=(%d,%d) targetCell=(%d,%d) candidates=%u\n",
			g_stageFCase.CaseId, reverse ? 1 : 0,
			sourceX, sourceY, targetX, targetY,
			static_cast<unsigned int>(candidates.size()));
		return true;
	}

	// ---- 0.8.23 A87 mining harness (min-* cases, DevBuild only) ----------------
	//
	// The plan for batch A (plans/mining-boundary-deepseekv41-flash.md section 4)
	// allows a harness to stage an explainable initial state, pick exact objects,
	// issue the engine's own enter/move/deploy orders and read state. It forbids
	// calling the conversion function directly, writing SlaveCount/SlaveNodes/
	// Occupants/Passengers, or spawning a miner and calling that a conversion.
	// Everything below obeys that: the managed miner still only appears because
	// A87::MiningFactoryTick consumes a genuinely boarded A87N on the next frame.
	//
	// The map only has to place an A87MMM (or A87MM) and one friendly A87N next to
	// it; the harness issues Mission::Enter through the real infantry order path.
	TechnoClass* StageFFindNearestFriendlyInfantry(TechnoClass* pRef, const char* pTypeId)
	{
		if (!pRef)
			return nullptr;

		const auto ref = CellClass::Coord2Cell(pRef->GetCoords());
		TechnoClass* pBest = nullptr;
		long bestDistance = 0x7fffffff;

		for (auto const pTechno : TechnoClass::Array)
		{
			if (!pTechno || !pTechno->IsAlive || pTechno->Health <= 0 || pTechno->InLimbo)
				continue;

			auto const pType = pTechno->GetTechnoType();
			if (!pType || !pType->ID || _strcmpi(pType->ID, pTypeId) != 0)
				continue;

			if (_strcmpi(StageFOwnerId(pTechno), "ZJTRCountry") != 0)
				continue;

			const auto cell = CellClass::Coord2Cell(pTechno->GetCoords());
			const long dx = cell.X - ref.X;
			const long dy = cell.Y - ref.Y;
			const long distance = dx * dx + dy * dy;
			if (distance < bestDistance)
			{
				bestDistance = distance;
				pBest = pTechno;
			}
		}

		return pBest;
	}

	// Records how this rules set reads the candidate ore overlay indices. The mod
	// names 105=TIB01 (Riparius, Image=1) while shipping YR maps store ore at 102,
	// so the fixture must not assume either: the run logs ID + the engine's own
	// OverlayTypeClass::Tiberium flag for both, and the ore field itself is built
	// from whichever index that flag proves to be ore.
	void StageFLogOreProbe()
	{
		static constexpr int OreIndices[] = { 102, 105, 106, 117 };
		for (int idx : OreIndices)
		{
			auto const pOverlay = OverlayTypeClass::Array.GetItem(idx);
			A87::AuditLog("[A87] mining oreprobe index=%d id=%s tiberium=%d\n",
				idx, pOverlay && pOverlay->ID ? pOverlay->ID : "none",
				pOverlay && pOverlay->Tiberium ? 1 : 0);
		}
	}

	// Reads managed-miner accounting straight off live objects. SlaveCount counts
	// every managed node including Dead/Respawning ones, which is exactly the cap
	// the entry rule uses; Occupants/Passengers are logged separately so a
	// conversion can be told apart from a fortress fill.
	void StageFLogMining(const char* pPhase)
	{
		A87::AuditLog("[A87] mining phase=%s frame=%d begin\n",
			pPhase, Unsorted::CurrentFrame);

		// Player money is logged every snapshot so a mining delivery can be told
		// apart from other income: HarvestedCredits only ever grows from tiberium
		// this house actually harvested, Balance is the running wallet.
		if (auto const pHouse = HouseClass::CurrentPlayer)
		{
			A87::AuditLog("[A87] mining funds phase=%s frame=%d balance=%d harvested=%d\n",
				pPhase, Unsorted::CurrentFrame, pHouse->Balance, pHouse->HarvestedCredits);
		}

		// One-time engine view of the candidate ore overlay indices. The mod
		// rules set names 105=TIB01 (Riparius) while official YR maps store ore at
		// 102, so the run itself records which index this rules set actually reads
		// as tiberium instead of assuming either mapping.
		StageFLogOreProbe();

		for (auto const pTechno : TechnoClass::Array)
		{
			if (!pTechno)
				continue;

			auto const pType = pTechno->GetTechnoType();
			if (!pType || !pType->ID)
				continue;

			const bool isFactory = _strcmpi(pType->ID, "A87MM") == 0
				|| _strcmpi(pType->ID, "A87MMM") == 0;
			// 0.8.53: graded miners share the A87MINER prefix (A87MINERB from a blue card,
			// A87MINERY from a yellow one), so the roster dump matches by prefix instead of
			// by exact ID and keeps counting every miner the factory manages.
			const bool isMiner = _strnicmp(pType->ID, "A87MINER", 8) == 0;
			if (!isFactory && !isMiner)
				continue;

			const auto cell = CellClass::Coord2Cell(pTechno->GetCoords());
			auto const pSlaveManager = pTechno->SlaveManager;

			char container[32] = "n/a";
			if (isFactory)
			{
				if (pTechno->WhatAmI() == AbstractType::Building)
					// 0.8.53: the garrison gun's live value rides along with the occupant
					// count, so a verifier can read "what the sum resolved to" in the same
					// dump phase that says who is inside. The field is the engine's own
					// per-instance multiplier that GarrisonGunTick writes.
					std::snprintf(container, sizeof(container), "occupants=%d fp=%.4f",
						static_cast<BuildingClass*>(pTechno)->Occupants.Count,
						pTechno->FirepowerMultiplier);
				else
					std::snprintf(container, sizeof(container), "passengers=%d",
						static_cast<FootClass*>(pTechno)->Passengers.NumPassengers);
			}

			A87::AuditLog("[A87] mining object phase=%s kind=%s type=%s owner=%s id=%u "
				"cell=(%d,%d) alive=%d hp=%d limbo=%d mission=%d slaveCount=%d "
				"slaveNodes=%d %s\n",
				pPhase, isFactory ? "factory" : "miner", pType->ID,
				StageFOwnerId(pTechno), pTechno->UniqueID, cell.X, cell.Y,
				pTechno->IsAlive ? 1 : 0, pTechno->Health,
				pTechno->InLimbo ? 1 : 0, static_cast<int>(pTechno->CurrentMission),
				pSlaveManager ? pSlaveManager->SlaveCount : -1,
				pSlaveManager ? pSlaveManager->SlaveNodes.Count : -1,
				container);

			// 0.8.24: the factory's manager identity and every managed node are
			// logged separately. factory UniqueID is not the manager identity, and
			// MIN-M06b/MIN-M06a need each node's own slave id + state (Dead and
			// Respawning nodes still count toward the cap), so the aggregate
			// SlaveCount alone cannot decide those cases.
			if (isFactory && pSlaveManager)
			{
				auto const pMgrOwner = pSlaveManager->Owner;
				A87::AuditLog("[A87] mining manager phase=%s factory=%u owner=%s "
					"managerOwner=%u managerOwnerType=%s slaveType=%s slaveCount=%d "
					"nodes=%d status=%d\n",
					pPhase, pTechno->UniqueID, StageFOwnerId(pTechno),
					pMgrOwner ? pMgrOwner->UniqueID : 0u,
					pMgrOwner && pMgrOwner->GetTechnoType() && pMgrOwner->GetTechnoType()->ID
						? pMgrOwner->GetTechnoType()->ID : "none",
					pSlaveManager->SlaveType && pSlaveManager->SlaveType->ID
						? pSlaveManager->SlaveType->ID : "none",
					pSlaveManager->SlaveCount,
					pSlaveManager->SlaveNodes.Count,
					static_cast<int>(pSlaveManager->State));

				for (int i = 0; i < pSlaveManager->SlaveNodes.Count; ++i)
				{
					auto const pNode = pSlaveManager->SlaveNodes[i];
					if (!pNode)
						continue;
					auto const pSlave = pNode->Slave;
					A87::AuditLog("[A87] mining node phase=%s factory=%u index=%d "
						"slave=%u slaveType=%s slaveOwner=%s slaveAlive=%d state=%d "
						"respawnTimer=%d\n",
						pPhase, pTechno->UniqueID, i,
						pSlave ? pSlave->UniqueID : 0u,
						pSlave && pSlave->GetTechnoType() && pSlave->GetTechnoType()->ID
							? pSlave->GetTechnoType()->ID : "none",
						pSlave ? StageFOwnerId(pSlave) : "none",
						pSlave && pSlave->IsAlive ? 1 : 0,
						static_cast<int>(pNode->State),
						pNode->RespawnTimer.GetTimeLeft());
				}
			}
		}

		A87::AuditLog("[A87] mining phase=%s frame=%d end\n",
			pPhase, Unsorted::CurrentFrame);
	}

	void StageFMiningOrderEnter()
	{
		const char* const id = g_stageFCase.CaseId;

		// Prefer the deployed building form; the mobile form is the fallback. The
		// map-placed A87MMM in this lab turns out to undeploy itself into an A87MM
		// within the first frames, so a fixture that only looked for A87MMM found
		// nothing by frame 90 (docs/75 batch-A finding). Both forms carry the same
		// SlaveManager design, so either is a valid factory to watch.
		auto const pBuilding = StageFFindTechno("A87MMM", "ZJTRCountry");
		auto const pVehicle = pBuilding ? nullptr : StageFFindTechno("A87MM", "ZJTRCountry");
		auto const pFactory = pBuilding ? pBuilding : pVehicle;
		const char* const form = pBuilding ? "building" : "vehicle";

		auto const pEntrant = StageFFindNearestFriendlyInfantry(pFactory, "A87N");

		StageFLogMining("pre-order");
		if (!pFactory || !pEntrant)
		{
			A87::AuditLog("[A87] mining order case=%s form=%s aborted factory=%d entrant=%d\n",
				id, form, pFactory ? 1 : 0, pEntrant ? 1 : 0);
			return;
		}

		pEntrant->SetTarget(pFactory);
		pEntrant->SetDestination(pFactory, true);
		pEntrant->QueueMission(Mission::Enter, true);
		A87::AuditLog("[A87] mining order case=%s form=%s entrant=%u factory=%u "
			"entrantCell=(%d,%d) mission=Enter\n",
			id, form,
			pEntrant->UniqueID, pFactory->UniqueID,
			CellClass::Coord2Cell(pEntrant->GetCoords()).X,
			CellClass::Coord2Cell(pEntrant->GetCoords()).Y);
	}

	// 0.8.24: kill a stated number of the factory's managed miners through the
	// engine's own damage path, never by writing a node's Dead/Respawning field.
	// MIN-M06a needs genuine miner deaths to show the node still counts toward the
	// 20 cap, so the fixture detonates a known weapon on live A87MINER objects and
	// lets the engine resolve the death.
	void StageFMiningKillMiners(int count, TechnoClass* pAttacker)
	{
		auto const pWeapon = WeaponTypeClass::Find("BlimpBomb");
		if (!pWeapon || !pAttacker)
		{
			A87::AuditLog("[A87] mining damage case=%s aborted weapon=%d attacker=%d\n",
				g_stageFCase.CaseId, pWeapon ? 1 : 0, pAttacker ? 1 : 0);
			return;
		}

		int issued = 0;
		int onMap = 0;
		int limboSkipped = 0;
		for (auto const pTechno : TechnoClass::Array)
		{
			if (issued >= count)
				break;
			// 0.8.25: the roster is now boarded in the no-ore staging area and the
			// factory is driven onto ore, so the engine deploys the A87MMM building
			// and materialises its slaves as real, non-limbo A87MINER objects on the
			// map. The kill therefore runs on the genuine on-map slaves through the
			// engine's own weapon path (DetonateAt); nothing here writes a node's
			// Dead/Respawning field, and the experimental Unlimbo+Detonate shim the
			// 0.8.24 t-014 run needed for the packed vehicle is gone.
			if (!pTechno || !pTechno->IsAlive || pTechno->Health <= 0)
				continue;
			auto const pType = pTechno->GetTechnoType();
			if (!pType || !pType->ID || _strnicmp(pType->ID, "A87MINER", 8) != 0)
				continue;
			if (_strcmpi(StageFOwnerId(pTechno), "ZJTRCountry") != 0)
				continue;

			++onMap;
			if (pTechno->InLimbo)
			{
				++limboSkipped;
				continue;
			}

			A87::AuditLog("[A87] mining damage case=%s target=%u hp=%d limbo=%d\n",
				g_stageFCase.CaseId, pTechno->UniqueID, pTechno->Health,
				pTechno->InLimbo ? 1 : 0);
			WeaponTypeExt::DetonateAt(pWeapon, pTechno, pAttacker, 5000, pAttacker->Owner);
			++issued;
		}

		A87::AuditLog("[A87] mining damage case=%s requested=%d issued=%d "
			"onMap=%d limboSkipped=%d\n",
			g_stageFCase.CaseId, count, issued, onMap, limboSkipped);
	}

	// 0.8.24: multi-entrant delivery for MIN-V04/MIN-M06a/MIN-M06b. The roster is
	// built one legal Enter at a time -- the harness issues the engine's own
	// Mission::Enter on the nearest live, not-yet-ordered friendly A87N, spaced so
	// each boards before the next is chosen, and never writes
	// SlaveCount/SlaveNodes/Occupants/Passengers. MIN-M06b alternates between the
	// two factories so each builds an independent roster; MIN-M06a (MinDamage>0)
	// pauses at MiningDamageAfter, kills that many managed miners, then delivers
	// one more to prove the dead/respawning node still counts toward the cap.
	TechnoClass* StageFPickMiningFactory(bool dual)
	{
		TechnoClass* pBest = nullptr;
		int bestCount = 0x7fffffff;
		for (auto const pTechno : TechnoClass::Array)
		{
			if (!pTechno || !pTechno->IsAlive || pTechno->Health <= 0 || pTechno->InLimbo)
				continue;
			auto const pType = pTechno->GetTechnoType();
			if (!pType || !pType->ID)
				continue;
			if (_strcmpi(pType->ID, "A87MM") != 0 && _strcmpi(pType->ID, "A87MMM") != 0)
				continue;
			if (_strcmpi(StageFOwnerId(pTechno), "ZJTRCountry") != 0)
				continue;

			if (!dual)
				return pTechno;

			// MIN-M06b: send the next entrant to whichever factory currently has
			// the smaller roster, so both fill independently and neither starves.
			auto const pMgr = pTechno->SlaveManager;
			const int count = pMgr ? pMgr->SlaveCount : 0;
			if (count < bestCount || (count == bestCount && pBest
				&& pTechno->UniqueID < pBest->UniqueID))
			{
				bestCount = count;
				pBest = pTechno;
			}
		}
		return pBest;
	}

	bool StageFMiningEntrantAlreadyOrdered(unsigned id)
	{
		for (int i = 0; i < g_stageFCase.MiningOrderedCount; ++i)
		{
			if (g_stageFCase.MiningOrderedIds[i] == id)
				return true;
		}
		return false;
	}

	// 0.8.25: the two factories of MIN-M06b, sorted by UniqueID (A = lower). Only
	// live, friendly, mining factories are candidates; a deployed A87MMM is the
	// same factory as the A87MM it came from, so either form is accepted here.
	void StageFMiningCollectFactories(TechnoClass*(&picks)[2])
	{
		picks[0] = picks[1] = nullptr;
		for (auto const pTechno : TechnoClass::Array)
		{
			if (!pTechno || !pTechno->IsAlive || pTechno->Health <= 0 || pTechno->InLimbo)
				continue;
			auto const pType = pTechno->GetTechnoType();
			if (!pType || !pType->ID)
				continue;
			if (_strcmpi(pType->ID, "A87MM") != 0 && _strcmpi(pType->ID, "A87MMM") != 0)
				continue;
			if (_strcmpi(StageFOwnerId(pTechno), "ZJTRCountry") != 0)
				continue;

			if (!picks[0] || pTechno->UniqueID < picks[0]->UniqueID)
			{
				picks[1] = picks[0];
				picks[0] = pTechno;
			}
			else if (!picks[1] || pTechno->UniqueID < picks[1]->UniqueID)
			{
				picks[1] = pTechno;
			}
		}
	}

	// 0.8.25: which factory the next entrant is ordered into. MIN-M06b fills
	// factory A to MiningBatchTarget and factory B to MiningBatchTargetB, so the
	// two rosters really differ (the task asks for different counts, not two equal
	// halves); a single-factory case just gets its one factory.
	TechnoClass* StageFPickMiningFactoryForNext(bool dual, int* pSlot)
	{
		if (pSlot)
			*pSlot = 0;
		// A single-factory case still honours its own target: once factory A has
		// been ordered MiningBatchTarget entrants it stops, so the harness never
		// drains the map's other (far away) A87N recruits and the delivery really
		// completes.
		if (!dual)
		{
			return g_stageFCase.MiningSentA < g_stageFCase.MiningBatchTarget
				? StageFPickMiningFactory(false)
				: nullptr;
		}

		TechnoClass* picks[2] = { nullptr, nullptr };
		StageFMiningCollectFactories(picks);
		if (picks[0] && g_stageFCase.MiningSentA < g_stageFCase.MiningBatchTarget)
			return picks[0];
		if (picks[1] && g_stageFCase.MiningSentB < g_stageFCase.MiningBatchTargetB)
		{
			if (pSlot)
				*pSlot = 1;
			return picks[1];
		}
		return nullptr;
	}

	void StageFMiningOrderOne(TechnoClass* pFactory, int slot)
	{
		if (!pFactory)
			return;

		// Nearest live A87N that has not already been given its one Enter order.
		// 0.8.53: the pick now reads the engine-side A87.MiningFactory.Convertible key
		// instead of hardcoding A87N, so a fixture that boards blue or yellow cards drives
		// the graded conversion through the same batch path as the recruit one.
		const auto ref = CellClass::Coord2Cell(pFactory->GetCoords());
		TechnoClass* pBest = nullptr;
		long bestDistance = 0x7fffffff;
		for (auto const pTechno : TechnoClass::Array)
		{
			if (!pTechno || !pTechno->IsAlive || pTechno->Health <= 0 || pTechno->InLimbo)
				continue;
			auto const pType = pTechno->GetTechnoType();
			if (!pType || !pType->ID)
				continue;
			auto const pTypeExt = TechnoTypeExt::ExtMap.Find(pType);
			if (!pTypeExt || !pTypeExt->A87_MiningFactoryConvertible.Get())
				continue;
			if (_strcmpi(StageFOwnerId(pTechno), "ZJTRCountry") != 0)
				continue;
			if (StageFMiningEntrantAlreadyOrdered(pTechno->UniqueID))
				continue;

			const auto cell = CellClass::Coord2Cell(pTechno->GetCoords());
			const long dx = cell.X - ref.X;
			const long dy = cell.Y - ref.Y;
			const long distance = dx * dx + dy * dy;
			if (distance < bestDistance)
			{
				bestDistance = distance;
				pBest = pTechno;
			}
		}

		if (!pBest)
			return;

		if (g_stageFCase.MiningOrderedCount < 64)
			g_stageFCase.MiningOrderedIds[g_stageFCase.MiningOrderedCount++] = pBest->UniqueID;

		pBest->SetTarget(pFactory);
		pBest->SetDestination(pFactory, true);
		pBest->QueueMission(Mission::Enter, true);
		++g_stageFCase.MiningBatchSent;
		if (slot == 1)
			++g_stageFCase.MiningSentB;
		else
			++g_stageFCase.MiningSentA;
		g_stageFCase.MiningBatchFrame = Unsorted::CurrentFrame;
		A87::AuditLog("[A87] mining batch order case=%s idx=%d slot=%d entrant=%u "
			"entrantType=%s factory=%u "
			"entrantCell=(%d,%d) mission=Enter\n",
			g_stageFCase.CaseId, g_stageFCase.MiningBatchSent, slot, pBest->UniqueID,
			pBest->GetTechnoType() && pBest->GetTechnoType()->ID
				? pBest->GetTechnoType()->ID : "none",
			pFactory->UniqueID,
			CellClass::Coord2Cell(pBest->GetCoords()).X,
			CellClass::Coord2Cell(pBest->GetCoords()).Y);
	}

	// 0.8.25: carry the packed A87MM (with its full mined roster still in limbo)
	// onto ore with an ordinary player-level move order. The engine's own
	// ResourceGatherer then deploys the A87MMM building and lets the SlaveManager
	// materialise the slaves to mine. This is a real order (SetDestination +
	// Mission::Move), not a state write, and it replaces the 0.8.24 shim that had
	// to Unlimbo frozen slaves inside the packed vehicle.
	void StageFMiningIssueMove(TechnoClass* pFactory, int destX, int destY)
	{
		auto const pUnit = abstract_cast<UnitClass*>(pFactory);
		if (!pUnit)
		{
			A87::AuditLog("[A87] mining move case=%s factory=%u skipped=not-packed-vehicle\n",
				g_stageFCase.CaseId, pFactory->UniqueID);
			return;
		}

		auto const pCell = MapClass::Instance.TryGetCellAt(
			CellStruct { static_cast<short>(destX), static_cast<short>(destY) });
		if (!pCell)
		{
			A87::AuditLog("[A87] mining move case=%s factory=%u skipped=no-cell dest=(%d,%d)\n",
				g_stageFCase.CaseId, pFactory->UniqueID, destX, destY);
			return;
		}

		const auto from = CellClass::Coord2Cell(pFactory->GetCoords());
		pUnit->SetDestination(pCell, true);
		pUnit->QueueMission(Mission::Move, true);
		A87::AuditLog("[A87] mining move case=%s factory=%u from=(%d,%d) dest=(%d,%d) "
			"mission=Move\n",
			g_stageFCase.CaseId, pUnit->UniqueID, from.X, from.Y, destX, destY);
	}

	// Live friendly A87MINER slaves that are actually out on the map (not limbo),
	// i.e. the materialised harvesters the kill may damage.
	int StageFMiningOnMapMiners()
	{
		int count = 0;
		for (auto const pTechno : TechnoClass::Array)
		{
			if (!pTechno || !pTechno->IsAlive || pTechno->Health <= 0 || pTechno->InLimbo)
				continue;
			auto const pType = pTechno->GetTechnoType();
			if (!pType || !pType->ID || _strnicmp(pType->ID, "A87MINER", 8) != 0)
				continue;
			if (_strcmpi(StageFOwnerId(pTechno), "ZJTRCountry") != 0)
				continue;
			++count;
		}
		return count;
	}

	// 0.8.53 (player's report: "blue and yellow cards still cannot enter the A87 mining
	// truck"): the click-path legality read. When the player clicks a transport the engine
	// settles what the click means by asking the pair the radio query QueryCanEnter - that
	// is the same gate Phobos' own mouse-action hook consults
	// (src/Ext/Building/Hooks.Grinding.cpp) - and the answer is what decides whether the
	// unit may become a passenger. The harness' QueueMission(Mission::Enter) does not pass
	// through that gate, which is exactly how min-m07 could convert cards the player cannot
	// board. Two passes: phase=pre runs before the A8 admin's on-build sweep can hand any
	// Neutral card over, phase=post after it, so a card that is ours in both passes and a
	// card that became ours by conversion can be told apart by UniqueID. This only asks;
	// it writes no mission and no container.
	void StageFMiningEnterProbe()
	{
		const int frame = Unsorted::CurrentFrame;
		const bool pre = !g_stageFCase.MiningEnterProbePre && frame >= 20;
		const bool post = !g_stageFCase.MiningEnterProbePost && frame >= 300;
		if (!pre && !post)
			return;

		if (pre)
			g_stageFCase.MiningEnterProbePre = true;
		if (post)
			g_stageFCase.MiningEnterProbePost = true;

		const char* const pPhase = pre ? "pre" : "post";

		// The comparators matter as much as the cards: the engineer, the sniper and the
		// dog carry no Occupier either, so if the answer tracks that flag instead of
		// card-hood, the fix is one data line rather than a conversion defect.
		static const char* const probes[] = {
			"A87N", "A87BLUE", "A87YELLOW", "A87ENGINEER", "A87SNIPE", "A87DOG",
		};

		for (auto const pTechno : TechnoClass::Array)
		{
			if (!pTechno || !pTechno->IsAlive || pTechno->Health <= 0 || pTechno->InLimbo)
				continue;
			if (pTechno->WhatAmI() != AbstractType::Infantry)
				continue;

			auto const pInf = static_cast<InfantryClass*>(pTechno);
			if (pInf->Transporter)
				continue;

			auto const pType = pInf->GetTechnoType();
			if (!pType || !pType->ID)
				continue;

			bool wanted = false;
			for (auto const candidate : probes)
			{
				if (_strcmpi(pType->ID, candidate) == 0)
				{
					wanted = true;
					break;
				}
			}
			if (!wanted)
				continue;

			auto const pOwner = pInf->Owner;
			const auto cell = CellClass::Coord2Cell(pInf->GetCoords());
			const char* const ownerId = StageFOwnerId(pInf);

			// Nearest own mining factory, whichever form it is in right now.
			TechnoClass* pFactory = nullptr;
			long bestDistance = 0x7fffffff;
			for (auto const pOther : TechnoClass::Array)
			{
				if (!pOther || !pOther->IsAlive || pOther->Health <= 0 || pOther->InLimbo)
					continue;
				auto const pOtherType = pOther->GetTechnoType();
				if (!pOtherType || !pOtherType->ID)
					continue;
				if (_strcmpi(pOtherType->ID, "A87MM") != 0
					&& _strcmpi(pOtherType->ID, "A87MMM") != 0)
					continue;
				if (!pOther->Owner || pOther->Owner != pOwner)
					continue;

				const auto factoryCell = CellClass::Coord2Cell(pOther->GetCoords());
				const long dx = factoryCell.X - cell.X;
				const long dy = factoryCell.Y - cell.Y;
				const long distance = dx * dx + dy * dy;
				if (distance < bestDistance)
				{
					bestDistance = distance;
					pFactory = pOther;
				}
			}

			if (!pFactory)
			{
				A87::AuditLog("[A87] mining enterprobe case=%s phase=%s entrant=%u type=%s "
					"owner=%s cell=(%d,%d) factory=none\n",
					g_stageFCase.CaseId, pPhase, pInf->UniqueID, pType->ID, ownerId,
					cell.X, cell.Y);
				continue;
			}

			const auto factoryCell = CellClass::Coord2Cell(pFactory->GetCoords());
			const int answer = static_cast<int>(
				pInf->SendCommand(RadioCommand::QueryCanEnter, pFactory));

			A87::AuditLog("[A87] mining enterprobe case=%s phase=%s entrant=%u type=%s "
				"owner=%s cell=(%d,%d) factory=%u factoryType=%s factoryCell=(%d,%d) answer=%d\n",
				g_stageFCase.CaseId, pPhase, pInf->UniqueID, pType->ID, ownerId,
				cell.X, cell.Y, pFactory->UniqueID, pFactory->GetTechnoType()->ID,
				factoryCell.X, factoryCell.Y, answer);
		}
	}

	void StageFMiningV05Order()
	{
		struct V05Target
		{
			const char* pType;
			const char* pOwner;
		};

		// One A87N control plus two same-owner non-A87 occupiers. The control must
		// convert; the occupiers must be kept as ordinary garrison passengers and
		// never converted. Deliberately no enemy samples: an open-topped A87MM's
		// armed garrison fires out and would shoot any nearby enemy dead, which is
		// combat, not the conversion gate. Ownership/garrison rule branches are
		// covered by the pure-rule truth table in scripts/verify_a87_mining.py.
		static constexpr V05Target Targets[] = {
			{ "A87N", "ZJTRCountry" },
			{ "E1",   "ZJTRCountry" },
			{ "E2",   "ZJTRCountry" },
		};

		auto const pFactory = StageFPickMiningFactory(false);
		if (!pFactory)
		{
			A87::AuditLog("[A87] mining v05 order case=%s aborted factory=0\n",
				g_stageFCase.CaseId);
			return;
		}

		const auto ref = CellClass::Coord2Cell(pFactory->GetCoords());
		for (auto const& target : Targets)
		{
			TechnoClass* pBest = nullptr;
			long bestDistance = 0x7fffffff;
			for (auto const pTechno : TechnoClass::Array)
			{
				if (!pTechno || !pTechno->IsAlive || pTechno->Health <= 0 || pTechno->InLimbo)
					continue;
				auto const pType = pTechno->GetTechnoType();
				if (!pType || !pType->ID || _strcmpi(pType->ID, target.pType) != 0)
					continue;
				if (_strcmpi(StageFOwnerId(pTechno), target.pOwner) != 0)
					continue;

				bool already = false;
				for (int i = 0; i < g_stageFCase.MiningV05Count; ++i)
				{
					if (g_stageFCase.MiningV05Ids[i] == pTechno->UniqueID)
					{
						already = true;
						break;
					}
				}
				if (already)
					continue;

				const auto cell = CellClass::Coord2Cell(pTechno->GetCoords());
				const long dx = cell.X - ref.X;
				const long dy = cell.Y - ref.Y;
				const long distance = dx * dx + dy * dy;
				if (distance < bestDistance)
				{
					bestDistance = distance;
					pBest = pTechno;
				}
			}

			if (!pBest)
			{
				A87::AuditLog("[A87] mining v05 order case=%s type=%s owner=%s "
					"missing=1\n", g_stageFCase.CaseId, target.pType, target.pOwner);
				continue;
			}

			if (g_stageFCase.MiningV05Count < 16)
				g_stageFCase.MiningV05Ids[g_stageFCase.MiningV05Count++] = pBest->UniqueID;

			const auto cell = CellClass::Coord2Cell(pBest->GetCoords());
			pBest->SetTarget(pFactory);
			pBest->SetDestination(pFactory, true);
			pBest->QueueMission(Mission::Enter, true);
			A87::AuditLog("[A87] mining v05 order case=%s entrant=%u type=%s owner=%s "
				"factory=%u entrantCell=(%d,%d) factoryCell=(%d,%d) mission=Enter\n",
				g_stageFCase.CaseId, pBest->UniqueID, target.pType, target.pOwner,
				pFactory->UniqueID, cell.X, cell.Y, ref.X, ref.Y);
		}
	}

	// Reads back the ordered entrants so the verifier can prove the non-A87 samples
	// were neither converted nor destroyed. This deliberately does NOT use
	// StageFFindTechnoById: that helper treats an in-limbo object (any boarded
	// passenger lives in limbo) as "gone", which cannot tell "boarded the transport"
	// apart from "was destroyed". Here the object is looked up regardless of state
	// so limbo=1 proves survival-inside-a-container and a true miss proves death.
	void StageFMiningV05Dump()
	{
		for (int i = 0; i < g_stageFCase.MiningV05Count; ++i)
		{
			const auto id = g_stageFCase.MiningV05Ids[i];
			TechnoClass* pEntrant = nullptr;
			for (auto const pTechno : TechnoClass::Array)
			{
				if (pTechno && pTechno->UniqueID == id)
				{
					pEntrant = pTechno;
					break;
				}
			}

			if (!pEntrant)
			{
				A87::AuditLog("[A87] mining v05 entrant-state case=%s id=%u found=0\n",
					g_stageFCase.CaseId, id);
				continue;
			}

			const auto cell = CellClass::Coord2Cell(pEntrant->GetCoords());
			A87::AuditLog("[A87] mining v05 entrant-state case=%s id=%u found=1 "
				"type=%s owner=%s alive=%d hp=%d limbo=%d cell=(%d,%d)\n",
				g_stageFCase.CaseId, pEntrant->UniqueID,
				pEntrant->GetTechnoType() && pEntrant->GetTechnoType()->ID
					? pEntrant->GetTechnoType()->ID : "none",
				StageFOwnerId(pEntrant), pEntrant->IsAlive ? 1 : 0, pEntrant->Health,
				pEntrant->InLimbo ? 1 : 0, cell.X, cell.Y);
		}

		// Dump the factory's own garrison so the verifier can see exactly who boarded
		// and with which owner, instead of inferring it from a bare passenger count.
		auto const pFactory = StageFPickMiningFactory(false);
		if (!pFactory)
			return;

		if (pFactory->WhatAmI() == AbstractType::Building)
		{
			auto const pBuilding = static_cast<BuildingClass*>(pFactory);
			for (auto const pOcc : pBuilding->Occupants)
			{
				if (!pOcc)
					continue;
				A87::AuditLog("[A87] mining v05 roster case=%s factory=%u kind=occupant "
					"entrant=%u type=%s owner=%s\n", g_stageFCase.CaseId,
					pFactory->UniqueID, pOcc->UniqueID,
					pOcc->GetTechnoType() && pOcc->GetTechnoType()->ID
						? pOcc->GetTechnoType()->ID : "none",
					StageFOwnerId(pOcc));
			}
		}
		else
		{
			// Passenger chain is NextObject, not NextTeamMember (team list) -- see
			// the matching fix in A87Ext.cpp MiningFactoryTick.
			for (FootClass* p = static_cast<FootClass*>(pFactory)->Passengers.GetFirstPassenger();
				p; p = abstract_cast<FootClass*>(p->NextObject))
			{
				A87::AuditLog("[A87] mining v05 roster case=%s factory=%u kind=passenger "
					"entrant=%u type=%s owner=%s\n", g_stageFCase.CaseId,
					pFactory->UniqueID, p->UniqueID,
					p->GetTechnoType() && p->GetTechnoType()->ID
						? p->GetTechnoType()->ID : "none",
					StageFOwnerId(p));
			}
		}
	}

	// 0.8.27 MIN-V06: order one A87N's Enter and, in the same tick, a real Move on
	// the packed A87MM. Both are engine commands (same entry the UI uses). The
	// infantry chases the moving transport, boards when it settles, and the
	// conversion then completes on its own; the verifier checks nothing was
	// duplicated, swallowed or crashed by the mid-enter disturbance.
	void StageFMiningV06Order()
	{
		auto const pFactory = StageFPickMiningFactory(false);
		if (!pFactory)
		{
			A87::AuditLog("[A87] mining v06 order case=%s aborted factory=0\n",
				g_stageFCase.CaseId);
			return;
		}

		const auto ref = CellClass::Coord2Cell(pFactory->GetCoords());
		TechnoClass* pBest = nullptr;
		long bestDistance = 0x7fffffff;
		for (auto const pTechno : TechnoClass::Array)
		{
			if (!pTechno || !pTechno->IsAlive || pTechno->Health <= 0 || pTechno->InLimbo)
				continue;
			auto const pType = pTechno->GetTechnoType();
			if (!pType || !pType->ID || _strcmpi(pType->ID, "A87N") != 0)
				continue;
			if (_strcmpi(StageFOwnerId(pTechno), "ZJTRCountry") != 0)
				continue;

			const auto cell = CellClass::Coord2Cell(pTechno->GetCoords());
			const long dx = cell.X - ref.X;
			const long dy = cell.Y - ref.Y;
			const long distance = dx * dx + dy * dy;
			if (distance < bestDistance)
			{
				bestDistance = distance;
				pBest = pTechno;
			}
		}

		if (!pBest)
		{
			A87::AuditLog("[A87] mining v06 order case=%s type=A87N owner=ZJTRCountry "
				"missing=1\n", g_stageFCase.CaseId);
			return;
		}

		const auto cell = CellClass::Coord2Cell(pBest->GetCoords());
		pBest->SetTarget(pFactory);
		pBest->SetDestination(pFactory, true);
		pBest->QueueMission(Mission::Enter, true);
		A87::AuditLog("[A87] mining v06 order case=%s entrant=%u type=A87N "
			"owner=ZJTRCountry factory=%u entrantCell=(%d,%d) factoryCell=(%d,%d) "
			"mission=Enter\n",
			g_stageFCase.CaseId, pBest->UniqueID, pFactory->UniqueID,
			cell.X, cell.Y, ref.X, ref.Y);

		// The disturbance itself: a legal Move along the proven clear strip at
		// y=112 (the same row the fixture stages on), issued while the entrant is
		// still walking, i.e. strictly before any conversion can happen.
		StageFMiningIssueMove(pFactory, 24, 112);
	}

	// 0.8.27 MIN-P01: wait for the roster to complete, deploy via the engine's own
	// UnitClass::TryToDeploy, then passively log every vehicle<->building form
	// transition with the live slaveCount. The engine transplants the
	// SlaveManager itself on each conversion; this fixture only observes, so the
	// verifier's count checks are evidence of the real hand-off, not of a write.
	void StageFMiningP01Tick()
	{
		auto const pFactory = StageFPickMiningFactory(false);
		if (!pFactory)
			return;

		auto const pMgr = pFactory->SlaveManager;
		const bool isBuilding = pFactory->WhatAmI() == AbstractType::Building;

		if (g_stageFCase.MiningP01FormSeen && isBuilding != g_stageFCase.MiningP01WasBuilding)
		{
			A87::AuditLog("[A87] mining p01 form case=%s factory=%u form=%s "
				"slaveCount=%d nodes=%d\n",
				g_stageFCase.CaseId, pFactory->UniqueID,
				isBuilding ? "building" : "vehicle",
				pMgr ? pMgr->SlaveCount : -1,
				pMgr ? pMgr->SlaveNodes.Count : -1);
		}
		g_stageFCase.MiningP01FormSeen = true;
		g_stageFCase.MiningP01WasBuilding = isBuilding;

		if (g_stageFCase.MiningP01Deployed || isBuilding)
			return;

		const int target = g_stageFCase.MiningBatchTarget;
		if (target <= 0 || !pMgr || pMgr->SlaveCount < target)
			return;

		g_stageFCase.MiningP01Deployed = true;
		StageFLogMining("pre-deploy");
		auto const pUnit = abstract_cast<UnitClass*>(pFactory);
		const bool accepted = pUnit ? pUnit->TryToDeploy() : false;
		A87::AuditLog("[A87] mining p01 deploy case=%s id=%u slaveCount=%d accepted=%d\n",
			g_stageFCase.CaseId, pFactory->UniqueID, pMgr->SlaveCount, accepted ? 1 : 0);
		StageFLogMining("post-deploy");
	}

	// 0.8.27 MIN-V03: the surplus garrison -- the A87N that could not become a
	// miner because the 20-miner cap was already full -- rides A87MM's open top
	// and fires its own Crash weapon out of it. This fixture never writes health
	// and never fires anything itself: after the roster completes it only locks
	// the enemy sample parked beside the factory and samples its health, which is
	// the evidence the user accepted for "the garrison really fires" (docs/81
	// section 3.4 Q4).
	void StageFMiningV03Tick()
	{
		const int frame = Unsorted::CurrentFrame;
		auto const pFactory = StageFPickMiningFactory(false);
		if (!pFactory || pFactory->WhatAmI() == AbstractType::Building)
			return;

		// The surplus garrison only exists once the miner cap is full: every A87N
		// that boards before that is consumed as a miner (A87.MiningFactory.
		// MaxMiners=20), so "20 managed miners AND at least one passenger" is
		// exactly the state MIN-V03 is about. Waiting for the whole batch to be
		// delivered instead would only delay the arm -- the last recruits of a
		// 30-strong batch are still walking long after the garrison exists.
		auto const pMgr = pFactory->SlaveManager;
		if (!pMgr || pMgr->SlaveCount < 20)
			return;
		if (static_cast<FootClass*>(pFactory)->Passengers.NumPassengers < 1)
			return;

		// Lock the sample once, at the moment the roster completes: the nearest
		// live non-ZJTR techno within 3 cells of the factory. Locking it (rather
		// than re-scanning each sample) keeps every later line about the same
		// object, so a health drop can never be a different unit's.
		if (!g_stageFCase.MiningV03TargetId)
		{
			const auto ref = CellClass::Coord2Cell(pFactory->GetCoords());
			TechnoClass* pBest = nullptr;
			long bestDistance = 0x7fffffff;
			for (auto const pTechno : TechnoClass::Array)
			{
				if (!pTechno || !pTechno->IsAlive || pTechno->Health <= 0 || pTechno->InLimbo)
					continue;
				if (_strcmpi(StageFOwnerId(pTechno), "ZJTRCountry") == 0)
					continue;
				const auto cell = CellClass::Coord2Cell(pTechno->GetCoords());
				const long dx = cell.X - ref.X;
				const long dy = cell.Y - ref.Y;
				const long distance = dx * dx + dy * dy;
				if (distance > 9 || distance >= bestDistance)
					continue;
				bestDistance = distance;
				pBest = pTechno;
			}

			if (!pBest)
			{
				A87::AuditLog("[A87] mining v03 lock case=%s missing=1 frame=%d\n",
					g_stageFCase.CaseId, frame);
				return;
			}

			g_stageFCase.MiningV03TargetId = pBest->UniqueID;
			g_stageFCase.MiningV03BaseHp = pBest->Health;
			g_stageFCase.MiningV03ArmFrame = frame + 300;
			A87::AuditLog("[A87] mining v03 lock case=%s target=%u type=%s owner=%s "
				"hp=%d frame=%d\n", g_stageFCase.CaseId, pBest->UniqueID,
				pBest->GetTechnoType() && pBest->GetTechnoType()->ID
					? pBest->GetTechnoType()->ID : "none",
				StageFOwnerId(pBest), pBest->Health, frame);
		}

		if (frame - g_stageFCase.MiningV03LastFrame < 30)
			return;
		g_stageFCase.MiningV03LastFrame = frame;

		TechnoClass* pTarget = nullptr;
		for (auto const pTechno : TechnoClass::Array)
		{
			if (pTechno && pTechno->UniqueID == g_stageFCase.MiningV03TargetId)
			{
				pTarget = pTechno;
				break;
			}
		}

		// The open-topped passenger count is read, never written: it is the
		// surplus garrison that is supposed to be doing the firing.
		int passengers = 0;
		if (pFactory->WhatAmI() != AbstractType::Building)
			passengers = static_cast<FootClass*>(pFactory)->Passengers.NumPassengers;

		if (!pTarget)
		{
			A87::AuditLog("[A87] mining v03 target case=%s target=%u found=0 hp=0 "
				"alive=0 passengers=%d frame=%d\n", g_stageFCase.CaseId,
				g_stageFCase.MiningV03TargetId, passengers, frame);
			return;
		}

		A87::AuditLog("[A87] mining v03 target case=%s target=%u found=1 type=%s "
			"hp=%d alive=%d passengers=%d frame=%d\n", g_stageFCase.CaseId,
			pTarget->UniqueID,
			pTarget->GetTechnoType() && pTarget->GetTechnoType()->ID
				? pTarget->GetTechnoType()->ID : "none",
			pTarget->Health, pTarget->IsAlive ? 1 : 0, passengers, frame);

		// Fallback only: if the garrison has not opened fire by the arm frame,
		// give the factory the player's own attack command (SetTarget +
		// Mission::Attack is the entry the right-click attack uses). It is logged
		// so the evidence always says which path produced the damage.
		if (!g_stageFCase.MiningV03Ordered && frame >= g_stageFCase.MiningV03ArmFrame
			&& pTarget->Health >= g_stageFCase.MiningV03BaseHp && pTarget->IsAlive)
		{
			g_stageFCase.MiningV03Ordered = true;
			pFactory->SetTarget(pTarget);
			pFactory->QueueMission(Mission::Attack, true);
			A87::AuditLog("[A87] mining v03 order case=%s target=%u mission=Attack "
				"frame=%d\n", g_stageFCase.CaseId, pTarget->UniqueID, frame);
		}
	}

	// The damage half of MIN-B05 has to be a real hit, so it goes through the
	// engine's own weapon detonation (the same WeaponTypeExt::DetonateAt the
	// pressure fixture uses) instead of writing Health. 1200 of the building's
	// 3000 HP leaves it clearly damaged but alive.
	void StageFMiningB05Damage(TechnoClass* pBuilding)
	{
		auto const pKiller = StageFFindTechno("A87WX", "ZJTRCountry");
		auto const pWeapon = WeaponTypeClass::Find("120mmx");
		if (!pKiller || !pWeapon)
		{
			A87::AuditLog("[A87] mining b05 damage case=%s aborted killer=%d weapon=%d\n",
				g_stageFCase.CaseId, pKiller ? 1 : 0, pWeapon ? 1 : 0);
			return;
		}

		WeaponTypeExt::DetonateAt(pWeapon, pBuilding, pKiller, 1200, pKiller->Owner);
		A87::AuditLog("[A87] mining b05 damage case=%s weapon=120mmx target=%u damage=1200\n",
			g_stageFCase.CaseId, pBuilding->UniqueID);
	}

	// 0.8.27 MIN-B05: damage the deployed A87MMM, have a real engineer repair it,
	// and prove the manager and the mining behaviour survive both while the house
	// is running at a power deficit. Every value here is read; the only writes are
	// the two engine commands (a real weapon detonation and the engineer's own
	// Mission::Capture).
	void StageFMiningB05Tick()
	{
		const int frame = Unsorted::CurrentFrame;

		TechnoClass* pBuilding = nullptr;
		for (auto const pTechno : TechnoClass::Array)
		{
			if (!pTechno || !pTechno->IsAlive || pTechno->Health <= 0 || pTechno->InLimbo)
				continue;
			auto const pType = pTechno->GetTechnoType();
			if (!pType || !pType->ID || _strcmpi(pType->ID, "A87MMM") != 0)
				continue;
			if (_strcmpi(StageFOwnerId(pTechno), "ZJTRCountry") != 0)
				continue;
			pBuilding = pTechno;
			break;
		}
		if (!pBuilding)
			return;

		auto const pMgr = pBuilding->SlaveManager;
		const int slaves = pMgr ? pMgr->SlaveCount : -1;
		auto const pHouse = HouseClass::CurrentPlayer;
		const int powerOut = pHouse ? pHouse->PowerOutput : -1;
		const int powerDrain = pHouse ? pHouse->PowerDrain : -1;

		if (frame - g_stageFCase.MiningB05LastLog >= 300)
		{
			g_stageFCase.MiningB05LastLog = frame;
			A87::AuditLog("[A87] mining b05 state case=%s id=%u hp=%d slaveCount=%d "
				"occupants=%d onMapMiners=%d powerOut=%d powerDrain=%d frame=%d\n",
				g_stageFCase.CaseId, pBuilding->UniqueID, pBuilding->Health, slaves,
				static_cast<BuildingClass*>(pBuilding)->Occupants.Count,
				StageFMiningOnMapMiners(), powerOut, powerDrain, frame);
		}

	// ---- 1. blackout: knock out every friendly power plant ------------------
	// The case map keeps its three A87POWER (the static map gate requires them),
	// so the blackout is created the same way everything else in this fixture is:
	// a real weapon detonation through the engine's own WeaponTypeExt::DetonateAt.
	// 120mmx is a single-target weapon, so the blast cannot reach the factory on
	// the ore field several cells away.
	if (!g_stageFCase.MiningB05BlackoutDone)
	{
		if (slaves <= 0)
			return;
		if (!g_stageFCase.MiningB05Seen)
		{
			g_stageFCase.MiningB05Seen = true;
			g_stageFCase.MiningB05BlackoutFrame = frame + 240;
		}
		if (frame < g_stageFCase.MiningB05BlackoutFrame)
			return;

		g_stageFCase.MiningB05HpBlackout = pBuilding->Health;
		A87::AuditLog("[A87] mining b05 pre-blackout case=%s id=%u hp=%d "
			"slaveCount=%d powerOut=%d powerDrain=%d frame=%d\n",
			g_stageFCase.CaseId, pBuilding->UniqueID, pBuilding->Health, slaves,
			powerOut, powerDrain, frame);

		auto const pKiller = StageFFindTechno("A87WX", "ZJTRCountry");
		auto const pWeapon = WeaponTypeClass::Find("120mmx");
		int destroyed = 0;
		if (pKiller && pWeapon)
		{
			for (auto const pTechno : TechnoClass::Array)
			{
				if (!pTechno || !pTechno->IsAlive || pTechno->Health <= 0 || pTechno->InLimbo)
					continue;
				auto const pType = pTechno->GetTechnoType();
				if (!pType || !pType->ID || _strcmpi(pType->ID, "A87POWER") != 0)
					continue;
				if (_strcmpi(StageFOwnerId(pTechno), "ZJTRCountry") != 0)
					continue;
				WeaponTypeExt::DetonateAt(pWeapon, pTechno, pKiller, 5000, pKiller->Owner);
				++destroyed;
			}
		}

		g_stageFCase.MiningB05BlackoutDone = true;
		g_stageFCase.MiningB05ArmFrame = frame + 180;
		A87::AuditLog("[A87] mining b05 blackout case=%s destroyed=%d frame=%d\n",
			g_stageFCase.CaseId, destroyed, frame);
		return;
	}

	// The house only notices the lost plants on its next power recalculation, so
	// the post-blackout reading is taken a little later than the hits themselves.
	if (!g_stageFCase.MiningB05BlackoutLogged && frame >= g_stageFCase.MiningB05ArmFrame)
	{
		g_stageFCase.MiningB05BlackoutLogged = true;
		A87::AuditLog("[A87] mining b05 post-blackout case=%s id=%u hp=%d "
			"slaveCount=%d powerOut=%d powerDrain=%d frame=%d\n",
			g_stageFCase.CaseId, pBuilding->UniqueID, pBuilding->Health, slaves,
			powerOut, powerDrain, frame);
	}

	// ---- 2. wait for the deployed roster, then hit it --------------------
	if (!g_stageFCase.MiningB05Damaged)
	{
		if (frame < g_stageFCase.MiningB05ArmFrame + 120)
			return;

		g_stageFCase.MiningB05Damaged = true;
			g_stageFCase.MiningB05HpBefore = pBuilding->Health;
			A87::AuditLog("[A87] mining b05 pre-damage case=%s id=%u hp=%d "
				"slaveCount=%d frame=%d\n", g_stageFCase.CaseId, pBuilding->UniqueID,
				pBuilding->Health, slaves, frame);
			StageFMiningB05Damage(pBuilding);
			g_stageFCase.MiningB05PostAt = frame + 90;
			return;
		}

		// ---- 2. read the damaged state --------------------------------------
		if (!g_stageFCase.MiningB05PostLogged && frame >= g_stageFCase.MiningB05PostAt)
		{
			g_stageFCase.MiningB05PostLogged = true;
			g_stageFCase.MiningB05HpDamaged = pBuilding->Health;
			A87::AuditLog("[A87] mining b05 post-damage case=%s id=%u hp=%d "
				"slaveCount=%d alive=%d frame=%d\n", g_stageFCase.CaseId,
				pBuilding->UniqueID, pBuilding->Health, slaves,
				pBuilding->IsAlive ? 1 : 0, frame);
		}

		// ---- 3. a real engineer repairs it ----------------------------------
		// Mission::Capture is the entry the proven e-repair / e-capture fixtures
		// use, and for a friendly damaged building the engine turns it into a
		// repair. The fixture only issues the order; the repair is the engine's.
		if (!g_stageFCase.MiningB05RepairOrdered && g_stageFCase.MiningB05PostLogged)
		{
			auto const pEngineer = abstract_cast<FootClass*>(
				StageFFindTechno("A87ENGINEER", "ZJTRCountry"));
			if (!pEngineer)
			{
				A87::AuditLog("[A87] mining b05 repair-order case=%s aborted engineer=0\n",
					g_stageFCase.CaseId);
				return;
			}

			g_stageFCase.MiningB05RepairOrdered = true;
			pEngineer->SetTarget(pBuilding);
			pEngineer->SetDestination(pBuilding, true);
			pEngineer->QueueMission(Mission::Capture, true);
			A87::AuditLog("[A87] mining b05 repair-order case=%s engineer=%u target=%u "
				"targetHp=%d mission=Capture frame=%d\n", g_stageFCase.CaseId,
				pEngineer->UniqueID, pBuilding->UniqueID, pBuilding->Health, frame);
			return;
		}

		// ---- 4. the repair has to show up as a health increase ---------------
		if (g_stageFCase.MiningB05RepairOrdered && !g_stageFCase.MiningB05RepairLogged)
		{
			if (pBuilding->Health > g_stageFCase.MiningB05HpDamaged)
			{
				g_stageFCase.MiningB05RepairLogged = true;
				A87::AuditLog("[A87] mining b05 repaired case=%s id=%u hp=%d "
					"damagedHp=%d slaveCount=%d frame=%d\n", g_stageFCase.CaseId,
					pBuilding->UniqueID, pBuilding->Health,
					g_stageFCase.MiningB05HpDamaged, slaves, frame);
			}
		}
	}

	void StageFMiningBatchTick()
	{
		const int frame = Unsorted::CurrentFrame;
		const int totalTarget = g_stageFCase.MiningBatchTarget + g_stageFCase.MiningBatchTargetB;
		if (totalTarget <= 0)
			return;

		const bool dual = _strcmpi(g_stageFCase.CaseId, "min-m06b") == 0;
		const bool hasMove = g_stageFCase.MiningMoveX >= 0 && g_stageFCase.MiningMoveY >= 0;

		// ---- 1. delivery: one legal Enter at a time, at most 4 in flight ----
		if (!g_stageFCase.MiningDeliveryDone)
		{
			int inFlight = 0;
			for (int i = 0; i < g_stageFCase.MiningOrderedCount; ++i)
			{
				auto const pEntrant = StageFFindTechnoById(g_stageFCase.MiningOrderedIds[i]);
				if (pEntrant && pEntrant->IsAlive && !pEntrant->InLimbo)
					++inFlight;
			}

			if (g_stageFCase.MiningBatchSent >= totalTarget && inFlight == 0)
			{
				g_stageFCase.MiningDeliveryDone = true;
				g_stageFCase.MiningBatchDone = true;
				A87::AuditLog("[A87] mining delivery-done case=%s sent=%d total=%d "
					"a=%d b=%d frame=%d\n",
					g_stageFCase.CaseId, g_stageFCase.MiningBatchSent, totalTarget,
					g_stageFCase.MiningSentA, g_stageFCase.MiningSentB, frame);
				StageFLogMining("batch-done");
			}
			else if (frame >= 400 && inFlight < 4
				&& frame - g_stageFCase.MiningBatchFrame >= 15)
			{
				int slot = 0;
				auto const pFactory = StageFPickMiningFactoryForNext(dual, &slot);
				if (pFactory)
					StageFMiningOrderOne(pFactory, slot);
			}
			return;
		}

		// ---- 2. drive the packed vehicle onto ore (legal move order) ----
		if (hasMove && !g_stageFCase.MiningMoveLogged)
		{
			g_stageFCase.MiningMoveLogged = true;
			TechnoClass* picks[2] = { nullptr, nullptr };
			StageFMiningCollectFactories(picks);
			if (picks[0])
				StageFMiningIssueMove(picks[0], g_stageFCase.MiningMoveX, g_stageFCase.MiningMoveY);
			if (picks[1])
			{
				const int bx = g_stageFCase.MiningMoveBX >= 0
					? g_stageFCase.MiningMoveBX : g_stageFCase.MiningMoveX;
				const int by = g_stageFCase.MiningMoveBY >= 0
					? g_stageFCase.MiningMoveBY : g_stageFCase.MiningMoveY;
				StageFMiningIssueMove(picks[1], bx, by);
			}
			StageFLogMining("move-issued");
			return;
		}

		// ---- 3. wait for the engine to deploy the building and materialise slaves ----
		if (hasMove && !g_stageFCase.MiningExpandLogged)
		{
			TechnoClass* deployedList[4] = { nullptr, nullptr, nullptr, nullptr };
			int deployed = 0;
			for (auto const pTechno : TechnoClass::Array)
			{
				if (!pTechno || !pTechno->IsAlive || pTechno->Health <= 0 || pTechno->InLimbo)
					continue;
				auto const pType = pTechno->GetTechnoType();
				if (!pType || !pType->ID || _strcmpi(pType->ID, "A87MMM") != 0)
					continue;
				if (_strcmpi(StageFOwnerId(pTechno), "ZJTRCountry") != 0)
					continue;
				auto const pMgr = pTechno->SlaveManager;
				if (!pMgr || pMgr->SlaveCount <= 0)
					continue;
				if (deployed < 4)
					deployedList[deployed] = pTechno;
				++deployed;
			}

			// A single-factory case (M06a) wants one deploy; the two-factory case
			// (M06b) must see both factories become buildings before the plan moves
			// on, so a half-deployed run is not accepted.
			const int want = dual ? 2 : 1;
			if (deployed >= want)
			{
				for (int i = 0; i < deployed && i < 4; ++i)
				{
					auto const pDeployed = deployedList[i];
					auto const pMgr = pDeployed->SlaveManager;
					const auto cell = CellClass::Coord2Cell(pDeployed->GetCoords());
					A87::AuditLog("[A87] mining handoff case=%s factory=%u form=building "
						"cell=(%d,%d) slaveCount=%d onMapMiners=%d frame=%d\n",
						g_stageFCase.CaseId, pDeployed->UniqueID, cell.X, cell.Y,
						pMgr ? pMgr->SlaveCount : -1, StageFMiningOnMapMiners(), frame);
				}

				// Let the slaves leave the factory, reach ore and start the harvest
				// cycle before any of them is killed.
				g_stageFCase.MiningKillAtFrame = frame + 1200;
				g_stageFCase.MiningExpandLogged = true;
				StageFLogMining("expanded");
			}
			return;
		}

		// ---- 4. genuine miner deaths on the deployed, materialised roster ----
		if (g_stageFCase.MiningDamageCount > 0 && !g_stageFCase.MiningDamageDone
			&& frame >= g_stageFCase.MiningKillAtFrame)
		{
			g_stageFCase.MiningDamageDone = true;
			auto const pFactory = StageFPickMiningFactory(dual);
			StageFLogMining("pre-damage");
			StageFMiningKillMiners(g_stageFCase.MiningDamageCount, pFactory);
			g_stageFCase.MiningPostDamageAt = frame + 30;
		}

		if (g_stageFCase.MiningPostDamageAt >= 0 && !g_stageFCase.MiningPostDamageLogged
			&& frame >= g_stageFCase.MiningPostDamageAt)
		{
			g_stageFCase.MiningPostDamageLogged = true;
			StageFLogMining("post-damage");
		}
	}

	// 0.8.26: MIN-M05 player-build watcher. The player really produces and places a
	// mining factory; the harness never orders it. A factory of either form
	// (A87MMM building, or the A87MM vehicle the engine may pack it into) with an
	// empty roster is the player's new factory. Its first sighting is logged with
	// the roster size, and the 0-roster fact is asserted explicitly. From then on
	// the harness only reads the engine's own conversion (mining convert, emitted
	// by A87Ext.cpp's MiningFactoryTick), the miner cycling and the house income,
	// and marks the chain complete once the roster is no longer empty AND the
	// player's balance has grown.
	void StageFM05Tick()
	{
		const int frame = Unsorted::CurrentFrame;
		const char* const id = g_stageFCase.CaseId;

		// Newest live ZJTR mining factory on the map. Prefer the one carrying the
		// largest roster so a form handoff (vehicle -> building) keeps pointing at
		// the factory the roster actually lives in.
		TechnoClass* pFactory = nullptr;
		for (auto const pTechno : TechnoClass::Array)
		{
			if (!pTechno || !pTechno->IsAlive || pTechno->Health <= 0 || pTechno->InLimbo)
				continue;
			auto const pType = pTechno->GetTechnoType();
			if (!pType || !pType->ID)
				continue;
			if (_strcmpi(pType->ID, "A87MM") != 0 && _strcmpi(pType->ID, "A87MMM") != 0)
				continue;
			if (_strcmpi(StageFOwnerId(pTechno), "ZJTRCountry") != 0)
				continue;
			if (!pFactory)
			{
				pFactory = pTechno;
				continue;
			}
			const int bestCount = pFactory->SlaveManager ? pFactory->SlaveManager->SlaveCount : 0;
			const int thisCount = pTechno->SlaveManager ? pTechno->SlaveManager->SlaveCount : 0;
			if (thisCount > bestCount)
				pFactory = pTechno;
		}

		// Phase 1: wait for the player's factory to appear, then assert the roster
		// is empty at birth (MIN-M05's "new factory starts with 0 miners").
		if (!g_stageFCase.MiningM05Appeared)
		{
			if (!pFactory)
				return;

			g_stageFCase.MiningM05Appeared = true;
			g_stageFCase.MiningM05FactoryId = pFactory->UniqueID;
			auto const pMgr = pFactory->SlaveManager;
			const int slaves = pMgr ? pMgr->SlaveCount : -1;
			const auto cell = CellClass::Coord2Cell(pFactory->GetCoords());
			const bool building = pFactory->WhatAmI() == AbstractType::Building;
			A87::AuditLog("[A87] mining m05 factory-appeared case=%s type=%s id=%u "
				"form=%s cell=(%d,%d) slaveCount=%d slaveNodes=%d frame=%d\n",
				id, pFactory->GetTechnoType()->ID, pFactory->UniqueID,
				building ? "building" : "vehicle", cell.X, cell.Y,
				slaves, pMgr ? pMgr->SlaveNodes.Count : -1, frame);
			if (slaves == 0)
				A87::AuditLog("[A87] mining m05 initial-roster case=%s factory=%u "
					"slaveCount=0 ok\n", id, pFactory->UniqueID);
			else
				A87::AuditLog("[A87] mining m05 initial-roster case=%s factory=%u "
					"slaveCount=%d violation=not-zero\n",
					id, pFactory->UniqueID, slaves);
			if (auto const pHouse = HouseClass::CurrentPlayer)
				g_stageFCase.MiningM05BaseFunds = pHouse->Balance;
			StageFLogMining("m05-appeared");
			return;
		}

		// Phase 2: read-only observation. a form/ID handoff is expected if the
		// player's A87MM deploys itself into an A87MMM building.
		if (pFactory)
			g_stageFCase.MiningM05FactoryId = pFactory->UniqueID;

		const int slaves = (pFactory && pFactory->SlaveManager)
			? pFactory->SlaveManager->SlaveCount : 0;

		if (!g_stageFCase.MiningM05ConvertLogged && slaves >= 1)
		{
			g_stageFCase.MiningM05ConvertLogged = true;
			A87::AuditLog("[A87] mining m05 converted case=%s factory=%u "
				"slaveCount=%d slaveNodes=%d frame=%d\n",
				id, g_stageFCase.MiningM05FactoryId, slaves,
				pFactory->SlaveManager ? pFactory->SlaveManager->SlaveNodes.Count : -1,
				frame);
		}

		if (!g_stageFCase.MiningM05IncomeLogged)
		{
			if (auto const pHouse = HouseClass::CurrentPlayer)
			{
				if (pHouse->Balance > g_stageFCase.MiningM05BaseFunds)
				{
					g_stageFCase.MiningM05IncomeLogged = true;
					A87::AuditLog("[A87] mining m05 income case=%s base=%d now=%d "
						"delta=%d frame=%d\n",
						id, g_stageFCase.MiningM05BaseFunds, pHouse->Balance,
						pHouse->Balance - g_stageFCase.MiningM05BaseFunds, frame);
				}
			}
		}

		if (!g_stageFCase.MiningM05Done
			&& g_stageFCase.MiningM05ConvertLogged && g_stageFCase.MiningM05IncomeLogged)
		{
			g_stageFCase.MiningM05Done = true;
			A87::AuditLog("[A87] mining m05 chain-complete case=%s factory=%u frame=%d\n",
				id, g_stageFCase.MiningM05FactoryId, frame);
		}
	}

	void StageFMiningTickInternal()
	{
		const int frame = Unsorted::CurrentFrame;
		const char* const id = g_stageFCase.CaseId;

		// 0.8.53 (player): the click-path enter-legality probe runs per frame so it can
		// take its two passes (before and after a form change / ownership sweep). It is
		// a read: it never queues a mission and never touches a container.
		if (g_stageFCase.MiningEnterProbe)
			StageFMiningEnterProbe();

		// 0.8.26: MIN-M05 watches a factory the player really built and placed. The
		// harness issues no order here -- the harness only records the player's new
		// factory (0 miners at birth), then the engine's own conversion/harvest/
		// income evidence. The placement and, on the strict path, the boarding are
		// the player's actions (see docs/77 section 8.7).
		if (g_stageFCase.MiningM05)
			StageFM05Tick();

		// 0.8.24: multi-entrant cases drive their own delivery/damage schedule.
		if (g_stageFCase.MiningBatchTarget > 0)
			StageFMiningBatchTick();

		// 0.8.27: MIN-P01 drives its own deploy + form-watch schedule.
		if (g_stageFCase.MiningP01)
			StageFMiningP01Tick();

		// 0.8.27: MIN-V03 drives its own enemy-health watch schedule.
		if (g_stageFCase.MiningV03)
			StageFMiningV03Tick();

		// 0.8.27: MIN-B05 drives its own damage/repair watch schedule.
		if (g_stageFCase.MiningB05)
			StageFMiningB05Tick();

		if (!g_stageFCase.MiningMidLogged && frame >= 300)
		{
			g_stageFCase.MiningMidLogged = true;
			StageFLogMining("mid");
			if (g_stageFCase.MiningV05)
				StageFMiningV05Dump();
		}

		// min-m03 additionally drives the mobile form into its deployed building so
		// the same manager/node can be followed across the deploy handoff. The
		// deploy itself is the engine's own UnitClass::TryToDeploy (the command the
		// UI issues), not A87 code. It waits for a real conversion (>=1 managed
		// node) so the deploy handoff is proven to carry a live roster, and the
		// requested/accepted result is logged instead of assuming the deploy stuck.
		if (_strcmpi(id, "min-m03") == 0
			&& !g_stageFCase.MiningDeployDone && frame >= 600)
		{
			auto const pUnit = abstract_cast<UnitClass*>(
				StageFFindTechno("A87MM", "ZJTRCountry"));
			if (pUnit)
			{
				auto const pMgr = pUnit->SlaveManager;
				const int nodes = pMgr ? pMgr->SlaveCount : 0;
				if (nodes >= 1)
				{
					g_stageFCase.MiningDeployDone = true;
					StageFLogMining("pre-deploy");
					const bool accepted = pUnit->TryToDeploy();
					A87::AuditLog("[A87] mining deploy case=%s id=%u nodes=%d accepted=%d\n",
						id, pUnit->UniqueID, nodes, accepted ? 1 : 0);
					StageFLogMining("post-deploy");
				}
			}
		}

		// Periodic snapshots across the long window: a slave miner builds, leaves
		// the factory, finds ore, harvests and returns over thousands of frames, so
		// a fixed mid/late pair would miss the whole cycle. HarvestRate=150 and
		// SlaveRegenRate=500 mean a real delivery needs a wide window. Batch cases
		// sample twice as often so the damage/regeneration window is caught.
		const int tickPeriod = g_stageFCase.MiningBatchTarget > 0 ? 300 : 600;
		if (frame >= 1200 && frame % tickPeriod == 0
			&& g_stageFCase.MiningLastTickLogged != frame)
		{
			g_stageFCase.MiningLastTickLogged = frame;
			StageFLogMining("tick");
		}

		if (!g_stageFCase.MiningLateLogged && frame >= 1200)
		{
			g_stageFCase.MiningLateLogged = true;
			StageFLogMining("late");
			if (g_stageFCase.MiningV05)
				StageFMiningV05Dump();
		}
	}

	void StageFRunSwapFixture()
	{
		const char* const id = g_stageFCase.CaseId;
		FootClass* pSource = nullptr;
		FootClass* pTarget = nullptr;
		const char* mode = "unknown";
		short sourceX = -1;
		short sourceY = -1;
		short targetX = -1;
		short targetY = -1;
		bool sourceOnBridge = false;
		bool targetOnBridge = false;
		int synthetic = 0;

		if (_strcmpi(id, "fc-bridge-top-to-under") == 0
			|| _strcmpi(id, "fc-bridge-under-to-top") == 0)
		{
			const bool reverse = _strcmpi(id, "fc-bridge-under-to-top") == 0;
			pSource = abstract_cast<FootClass*>(
				StageFFindTechno("A87FC", "ZJTRCountry", 100, 150));
			pTarget = abstract_cast<FootClass*>(
				StageFFindTechno("INIT", "Russians", 104, 150));
			// top->under starts from natural play: A87FC legally on the bridge deck
			// and INIT under it, so synthetic=0 and the production TooBig rule must
			// refuse the descent. under->top is only reachable because the harness
			// teleports A87FC under the deck, which normal pathfinding never does,
			// so that branch is explicitly synthetic=1 (docs/58 section 4.2).
			// 0.8.18 (docs/67 section 1.1): the user closed that direction, so the
			// reverse branch is now expected to be refused as well and its mode says
			// so. The old synthetic success stays on record as 0.8.17 evidence and
			// must not be re-read as the current contract.
			mode = reverse ? "synthetic-reverse-reject" : "natural-too-big-reject";
			sourceOnBridge = !reverse;
			targetOnBridge = reverse;
			synthetic = reverse ? 1 : 0;

			if (!StageFFindTerrainBridgeFixture(pSource, pTarget, reverse,
				sourceX, sourceY, targetX, targetY))
				return;
		}
		else
		{
			pSource = abstract_cast<FootClass*>(
				StageFFindTechno("A87FC", "ZJTRCountry", 86, 162));
			pTarget = abstract_cast<FootClass*>(
				StageFFindTechno("A87KUANG", "ZJTRCountry", 82, 160));
			sourceX = 86; sourceY = 162;
			targetX = _strcmpi(id, "fc-ramp-invalid") == 0 ? 84 : 82;
			targetY = _strcmpi(id, "fc-ramp-invalid") == 0 ? 164 : 160;
			mode = _strcmpi(id, "fc-ramp-invalid") == 0
				? "synthetic-cliff-reject" : "natural-ramp-success";
		}

		if (!StageFPlaceSwapFixture(pSource, pTarget,
			sourceX, sourceY, sourceOnBridge,
			targetX, targetY, targetOnBridge, synthetic, mode))
			return;

		const auto sourceBefore = CellClass::Coord2Cell(pSource->GetCoords());
		const auto targetBefore = CellClass::Coord2Cell(pTarget->GetCoords());
		for (int i = 0; i < 3; ++i)
			A87::TrySwapPositions(pSource, pTarget);
		const auto sourceAfter = CellClass::Coord2Cell(pSource->GetCoords());
		const auto targetAfter = CellClass::Coord2Cell(pTarget->GetCoords());
		A87::AuditLog("[A87] stagef swap-fixture-done case=%s mode=%s calls=3 "
			"sourceCell=(%d,%d)->(%d,%d) sourceBridge=%d "
			"targetCell=(%d,%d)->(%d,%d) targetBridge=%d\n",
			id, mode,
			sourceBefore.X, sourceBefore.Y, sourceAfter.X, sourceAfter.Y,
			pSource->OnBridge ? 1 : 0,
			targetBefore.X, targetBefore.Y, targetAfter.X, targetAfter.Y,
			pTarget->OnBridge ? 1 : 0);
	}

	// ---- 0.8.28 new-unit fixtures (docs/update_a87_1010 rows 5-9) --------------
	//
	// Five mechanics shipped with the nine new units (A87DESO/A87SNIPE/A87SPY/
	// A87IVAN/A87TANY). Each fixture below only *stages* a starting state, issues
	// the engine's own command, and then reads state; the heal, the conversion, the
	// production unlock and the spawned cards all come from A87Mechanics.cpp /
	// A87Ext.cpp through the paths a real game uses.
	//
	// Which engine entry each fixture treats as "the player's order":
	//   * deploy the broadcaster   -> Mission::Unload. This is the mission the
	//     engine's own deploy path runs (Phobos hooks UnitClass_Mission_Unload_*
	//     for DeployFire and the depleted-ammo auto-deploy queues the same
	//     mission), so the fixture never sets InfantryClass::ShouldDeploy or any
	//     other deployed flag itself -- it only orders the mission and reads
	//     InfantryClass::IsDeployed() afterwards.
	//   * attack with the sniper    -> SetTarget + Mission::Attack on the victim.
	//   * infiltrate with the spy   -> SetTarget + Mission::Capture on the enemy
	//     barracks, the same mission the proven e-capture fixture uses for an
	//     engineer and the same one the UI produces for a spy entering a building.
	//   * the Tanya kills           -> one engine weapon detonation per victim with
	//     the Tanya as the killer (the wx-multi/yzj-multi precedent): the death,
	//     the kill attribution and the spawn all stay inside the engine.
	//   * neutral immunity          -> no order at all: the fixture only samples the
	//     neutral card's own current target and asks the engine's own cursor
	//     question (MouseOverObject) for both the immune unit and a non-immune
	//     control, which is exactly the entry the A87 manual-fire denial hooks.

	// Raw id lookup that ignores limbo/alive state, so "boarded/limbo" can be told
	// apart from "destroyed" (the V05 dump makes the same distinction).
	TechnoClass* StageFFindTechnoRaw(unsigned id)
	{
		if (id == 0)
			return nullptr;

		for (auto const pTechno : TechnoClass::Array)
		{
			if (pTechno && pTechno->UniqueID == id)
				return pTechno;
		}

		return nullptr;
	}

	const char* StageFTypeIdOf(TechnoClass* pTechno)
	{
		if (!pTechno)
			return "none";

		auto const pType = pTechno->GetTechnoType();
		return pType && pType->ID ? pType->ID : "none";
	}

	// Exercise the damage receiver on isolated map infantry. Only the blue card
	// takes actual FireAt shots, so only that path can prove rank progression.
	void StageFSnipeDamageMatrix(TechnoClass* pSniper)
	{
		auto const pSlot = pSniper->GetWeapon(0);
		auto const pWeapon = pSlot ? pSlot->WeaponType : nullptr;
		if (!pWeapon || !pWeapon->Warhead)
			return;

		const auto hit = [pSniper, pWeapon](const char* test, const char* type, const char* owner, int hp)
		{
			auto const pVictim = StageFFindTechno(type, owner);
			if (!pVictim)
			{
				A87::AuditLog("[A87] snipe matrix aborted test=%s victim=%s\n", test, type);
				return;
			}
			const auto id = pVictim->UniqueID;
			const auto cell = CellClass::Coord2Cell(pVictim->GetCoords());
			if (hp > 0)
				pVictim->Health = hp; // Fixture input only, before engine damage.
			const int before = pVictim->Health;
			int damage = pWeapon->Damage;
			pVictim->ReceiveDamage(&damage, 0, pWeapon->Warhead, pSniper, false, false, pSniper->Owner);
			auto const pAfter = StageFFindTechnoById(id);
			A87::AuditLog("[A87] snipe matrix test=%s sourceId=%u victim=%s victimId=%u "
				"owner=%s cell=(%d,%d) weapon=%s raw=%d before=%d damage=%d after=%d alive=%d\n",
				test, pSniper->UniqueID, type, id, owner, cell.X, cell.Y, pWeapon->ID,
				pWeapon->Damage, before, damage, pAfter ? pAfter->Health : 0, pAfter ? 1 : 0);
		};

		hit("full", "A87N", "Russians", 0);
		hit("two", "A87N", "Russians", 2);
		hit("one", "A87N", "Russians", 1);
		hit("plate", "A87PROTO", "Russians", 0);
		hit("same", "A87YELLOW", "ZJTRCountry", 10);
		hit("other", "E1", "Russians", 10);
	}

	void StageFNewUnitsOrder()
	{
		const char* const id = g_stageFCase.CaseId;
		g_stageFCase.NewUnitsIdCount = 0;

		if (_strcmpi(id, "a87-kuang") == 0)
		{
			auto const pKuang = StageFFindTechno("A87KUANG", "ZJTRCountry", 26, 98);
			if (!pKuang)
			{
				A87::AuditLog("[A87] kuang matrix aborted missing source\n");
				return;
			}
			const auto hit = [pKuang](int rank, const char* type, const char* owner,
				int x, int y, const char* mode)
			{
				auto const pVictim = StageFFindTechno(type, owner,
					static_cast<short>(x), static_cast<short>(y));
				if (!pVictim)
				{
					A87::AuditLog("[A87] kuang matrix aborted missing victim=%s cell=(%d,%d)\n", type, x, y);
					return;
				}
				pKuang->Veterancy = VeterancyStruct(static_cast<double>(rank));
				if (_strcmpi(mode, "death") == 0)
					pVictim->Veterancy = VeterancyStruct(static_cast<double>(rank));
				const auto victimId = pVictim->UniqueID;
				const auto origin = CellClass::Coord2Cell(pVictim->GetCenterCoords());
				const bool allied = pKuang->Owner->IsAlliedWith(pVictim);
				auto const pWeapon = pKuang->GetWeapon(0)->WeaponType;
				WeaponTypeExt::DetonateAt(pWeapon, pVictim, pKuang, 5000, pKuang->Owner);
				auto const pAfter = StageFFindTechnoById(victimId);
				A87::AuditLog("[A87] kuang matrix mode=%s rank=%d sourceId=%u victim=%s victimId=%u "
					"origin=(%d,%d) killed=%d allied=%d weapon=%s\n", mode, rank, pKuang->UniqueID,
					type, victimId, origin.X, origin.Y, pAfter ? 0 : 1, allied ? 1 : 0, pWeapon->ID);
			};
			for (int rank = 0; rank < 3; ++rank)
			{
				hit(rank, "E1", "Russians", 18 + rank * 8, 112 + rank * 8, "kill");
				hit(rank, "MTNK", "Russians", 24 + rank * 8, 112 + rank * 8, "kill");
				// Building lookup uses its centre cell, not its map anchor.
				hit(rank, "NAPOWR", "Russians", 31 + rank * 8, 113 + rank * 8, "kill");
				hit(rank, "A87KUANG", "ZJTRCountry", 52 + rank * 8, 112, "death");
			}
			hit(0, "E1", "ZJTRCountry", 74, 112, "same-owner");
			auto const pAllyVictim = StageFFindTechno("E1", "Russians", 80, 112);
			if (!pAllyVictim || !pAllyVictim->Owner)
			{
				A87::AuditLog("[A87] kuang matrix aborted missing ally control\n");
				return;
			}
			// Campaign MakeAlly can refuse a runtime alliance. Fixture the actual
			// victim house's diplomacy bits and read IsAlliedWith before the hit;
			// then restore both houses' original diplomacy exactly.
			auto const pAlly = pAllyVictim->Owner;
			const auto sourceAllies = pKuang->Owner->Allies;
			const auto victimAllies = pAlly->Allies;
			pKuang->Owner->Allies.Add(pAlly->ArrayIndex);
			pAlly->Allies.Add(pKuang->Owner->ArrayIndex);
			hit(0, "E1", "Russians", 80, 112, "allied");
			pKuang->Owner->Allies = sourceAllies;
			pAlly->Allies = victimAllies;
			A87::AuditLog("[A87] kuang matrix complete\n");
			return;
		}

		if (_strcmpi(id, "a87-neutral-building") == 0)
		{
			// Only invoke the real weapon detonation path and read before/after HP.
			// No immunity predicate, health assignment or damage-result fabrication.
			const auto hit = [](const char* source, const char* owner, const char* target,
				bool protectedTarget, bool minimumDamage)
			{
				auto const pSource = StageFFindTechno(source, owner);
				auto const pTarget = StageFFindTechno(target, "ZJTRCountry");
				auto const pWeapon = pSource ? pSource->GetWeapon(0) : nullptr;
				if (!pSource || !pTarget || !pWeapon || !pWeapon->WeaponType)
				{
					A87::AuditLog("[A87] neutral-building hit aborted source=%s owner=%s target=%s\n",
						source, owner, target);
					return;
				}
				const int before = pTarget->Health;
				const int damage = minimumDamage ? 1 : pWeapon->WeaponType->Damage;
				WeaponTypeExt::DetonateAt(pWeapon->WeaponType, pTarget, pSource, damage, pSource->Owner);
				const auto cell = CellClass::Coord2Cell(pTarget->GetCoords());
				A87::AuditLog("[A87] neutral-building hit source=%s owner=%s target=%s targetId=%u "
					"cell=(%d,%d) protected=%d minimum=%d damage=%d before=%d after=%d alive=%d\n",
					source, owner, target, pTarget->UniqueID, cell.X, cell.Y,
					protectedTarget ? 1 : 0, minimumDamage ? 1 : 0, damage,
					before, pTarget->Health, pTarget->IsAlive ? 1 : 0);
			};
			for (auto const source : { "A87N", "A87BLUE", "A87YELLOW" })
			{
				for (auto const target : { "A87BASE", "A87POWER", "A87BARR", "A87GARA", "A87SHIP",
					"A87REPA", "A87RADAR", "A87LIBR", "A87BELIEF", "A87MMM" })
				{
					hit(source, "Neutral", target, true, false);
					hit(source, "Neutral", target, true, true);
				}
				// One-variable controls: wrong source house, wrong target type,
				// and the same factory's unprotected mobile form.
				hit(source, "Russians", "A87POWER", false, false);
				hit(source, "Neutral", "NAPOWR", false, false);
				hit(source, "Neutral", "A87MM", false, false);
			}
			hit("E1", "Neutral", "A87POWER", false, false);
			A87::AuditLog("[A87] neutral-building matrix complete case=%s\n", id);
			return;
		}

		if (_strcmpi(id, "a87-deso-heal") == 0)
		{
			auto const pDeso = abstract_cast<InfantryClass*>(
				StageFFindTechno("A87DESO", "ZJTRCountry"));
			if (!pDeso)
			{
				A87::AuditLog("[A87] newunit deso-heal order case=%s aborted deso=0\n", id);
				return;
			}

			g_stageFCase.NewUnitsIds[g_stageFCase.NewUnitsIdCount++] = pDeso->UniqueID;
			const bool deployedBefore = pDeso->IsDeployed();
			pDeso->QueueMission(Mission::Unload, true);
			A87::AuditLog("[A87] newunit deso-heal order case=%s deso=%u cell=(%d,%d) "
				"deployedBefore=%d mission=Unload\n",
				id, pDeso->UniqueID,
				CellClass::Coord2Cell(pDeso->GetCoords()).X,
				CellClass::Coord2Cell(pDeso->GetCoords()).Y,
				deployedBefore ? 1 : 0);
			return;
		}

		if (_strcmpi(id, "a87-snipe-convert") == 0)
		{
			auto const pSniper = StageFFindTechnoById(g_stageFCase.NewUnitsIds[0]);
			auto const pVictim = StageFFindTechnoById(g_stageFCase.NewUnitsIds[1]);
			if (!pSniper || !pVictim)
			{
				A87::AuditLog("[A87] newunit snipe-convert order case=%s aborted "
					"sniper=%d victim=%d\n", id, pSniper ? 1 : 0, pVictim ? 1 : 0);
				return;
			}

			StageFSnipeDamageMatrix(pSniper);
			pSniper->SetTarget(pVictim);
			pSniper->SetDestination(pVictim, true);
			pSniper->QueueMission(Mission::Attack, true);
			A87::AuditLog("[A87] newunit snipe-convert order case=%s sniper=%u sniperHp=%d "
				"victim=%u victimType=%s victimHp=%d mission=Attack\n",
				id, pSniper->UniqueID, pSniper->Health,
				pVictim->UniqueID, StageFTypeIdOf(pVictim), pVictim->Health);
			return;
		}

		if (_strcmpi(id, "a87-spy-unlock") == 0)
		{
			auto const pSpy = StageFFindTechno("A87SPY", "ZJTRCountry");
			auto const pBarracks = StageFFindTechno("NAHAND", "Russians");
			if (!pSpy || !pBarracks)
			{
				A87::AuditLog("[A87] newunit spy-unlock order case=%s aborted "
					"spy=%d barracks=%d\n", id, pSpy ? 1 : 0, pBarracks ? 1 : 0);
				return;
			}

			// The pre-infiltration answer is part of the evidence: the same map must
			// report the type unbuildable before and buildable after.
			StageFLogBuildability("before");
			g_stageFCase.NewUnitsIds[g_stageFCase.NewUnitsIdCount++] = pSpy->UniqueID;
			g_stageFCase.NewUnitsIds[g_stageFCase.NewUnitsIdCount++] = pBarracks->UniqueID;
			pSpy->SetTarget(pBarracks);
			pSpy->SetDestination(pBarracks, true);
			pSpy->QueueMission(Mission::Capture, true);
			A87::AuditLog("[A87] newunit spy-unlock order case=%s spy=%u barracks=%u "
				"barracksCell=(%d,%d) mission=Capture\n",
				id, pSpy->UniqueID, pBarracks->UniqueID,
				CellClass::Coord2Cell(pBarracks->GetCoords()).X,
				CellClass::Coord2Cell(pBarracks->GetCoords()).Y);
			return;
		}

		if (_strcmpi(id, "a87-ivan-immune") == 0)
		{
			auto const pIvan = StageFFindTechno("A87IVAN", "ZJTRCountry");
			auto const pNeutral = StageFFindTechno("A87BLUE", "Neutral");
			auto const pControl = StageFFindTechno("A87YELLOW", "ZJTRCountry");
			auto const pFar = StageFFindTechno("A87YELLOW", "ZJTRCountry", 34, 112);
			if (!pIvan || !pNeutral || !pControl || !pFar)
			{
				A87::AuditLog("[A87] newunit ivan-immune order case=%s aborted "
					"ivan=%d neutral=%d control=%d far=%d\n",
					id, pIvan ? 1 : 0, pNeutral ? 1 : 0, pControl ? 1 : 0, pFar ? 1 : 0);
				return;
			}

			// No order is issued for this case: the neutral card's own acquisition is
			// what has to avoid the immune unit, so the fixture must not push it. The
			// far control at (34,112) is outside the card's Range=7 and is never
			// acquired; it stays alive so the card's fire entry can be read for a
			// non-immune target once the near control is gone and the timer is idle.
			g_stageFCase.NewUnitsIds[g_stageFCase.NewUnitsIdCount++] = pNeutral->UniqueID;
			g_stageFCase.NewUnitsIds[g_stageFCase.NewUnitsIdCount++] = pIvan->UniqueID;
			g_stageFCase.NewUnitsIds[g_stageFCase.NewUnitsIdCount++] = pControl->UniqueID;
			g_stageFCase.NewUnitsIds[g_stageFCase.NewUnitsIdCount++] = pFar->UniqueID;
			A87::AuditLog("[A87] newunit ivan-immune order case=%s neutral=%u neutralCell=(%d,%d) "
				"ivan=%u ivanCell=(%d,%d) ivanHp=%d control=%u controlCell=(%d,%d) controlHp=%d "
				"far=%u farCell=(%d,%d) farHp=%d orders=none\n",
				id, pNeutral->UniqueID,
				CellClass::Coord2Cell(pNeutral->GetCoords()).X,
				CellClass::Coord2Cell(pNeutral->GetCoords()).Y,
				pIvan->UniqueID,
				CellClass::Coord2Cell(pIvan->GetCoords()).X,
				CellClass::Coord2Cell(pIvan->GetCoords()).Y,
				pIvan->Health,
				pControl->UniqueID,
				CellClass::Coord2Cell(pControl->GetCoords()).X,
				CellClass::Coord2Cell(pControl->GetCoords()).Y,
				pControl->Health,
				pFar->UniqueID,
				CellClass::Coord2Cell(pFar->GetCoords()).X,
				CellClass::Coord2Cell(pFar->GetCoords()).Y,
				pFar->Health);
			return;
		}

		if (_strcmpi(id, "a87-tany-convert") == 0)
		{
			// One kill per victim kind, both credited to the same (rookie) Tanya: the
			// vehicle table and the infantry table have to be told apart.
			//
			// Both kills are staged as engine weapon detonations with the Tanya as the
			// killer. Her own acquisition is switched off in the derived map: when it was
			// left on, the previous a87-tany-convert run showed her shooting the infantry
			// victim herself before the fixture acted, leaving the staged detonation with
			// nothing to hit (aborted, victim=0). Silencing her removes that race, so both
			// detonations land and the two killspawn lines differ only by victim kind --
			// which is the whole point of the case. The vehicle victim also stays where a
			// sapper cannot reach it (her own weapon range is 1.5, the victim sits two
			// cells away), so nothing in the scenario can produce a second, unaccounted
			// kill.
			auto const pTany = StageFFindTechno("A87TANY", "ZJTRCountry");
			g_stageFCase.NewUnitsIds[g_stageFCase.NewUnitsIdCount++] = pTany ? pTany->UniqueID : 0;
			StageFDetonateArea("A87Sapper", "A87TANY", "ZJTRCountry",
				"MTNK", "Russians", 16, 112, 5000);
			StageFDetonateArea("A87DoublePistols", "A87TANY", "ZJTRCountry",
				"E1", "Russians", 18, 112, 5000);
			A87::AuditLog("[A87] newunit tany-convert order case=%s tany=%u tanyCell=(%d,%d) "
				"tanyHp=%d orders=detonate\n",
				id, pTany ? pTany->UniqueID : 0u,
				pTany ? CellClass::Coord2Cell(pTany->GetCoords()).X : -1,
				pTany ? CellClass::Coord2Cell(pTany->GetCoords()).Y : -1,
				pTany ? pTany->Health : -1);
			return;
		}
	}

	void StageFNewUnitsSample(int frame)
	{
		const char* const id = g_stageFCase.CaseId;

		if (_strcmpi(id, "a87-deso-heal") == 0)
		{
			auto const pDeso = abstract_cast<InfantryClass*>(
				StageFFindTechno("A87DESO", "ZJTRCountry"));
			A87::AuditLog("[A87] newunit sample case=%s frame=%d deso=%u found=%d deployed=%d\n",
				id, frame, g_stageFCase.NewUnitsIds[0], pDeso ? 1 : 0,
				pDeso && pDeso->IsDeployed() ? 1 : 0);
			return;
		}

		if (_strcmpi(id, "a87-snipe-convert") == 0)
		{
			auto const pSniper = StageFFindTechnoById(g_stageFCase.NewUnitsIds[0]);
			auto const pVictim = StageFFindTechnoRaw(g_stageFCase.NewUnitsIds[1]);

			// Read-only probe of the same engine entry the weapon uses before it fires,
			// aimed at the staged victim (0 = OK). It separates "the sniper never picked
			// the target" from "the engine refused the shot", which is the difference
			// between a fixture defect and a behaviour defect.
			const int fireVictim = pSniper && pVictim
				? static_cast<int>(pSniper->GetFireError(pVictim, 0, true))
				: -1;

			A87::AuditLog("[A87] newunit sample case=%s frame=%d sniper=%u sniperHp=%d "
				"sniperMission=%d sniperTarget=%s sniperFireError=%d victim=%u victimFound=%d "
				"victimType=%s victimHp=%d\n",
				id, frame, g_stageFCase.NewUnitsIds[0],
				pSniper ? pSniper->Health : -1,
				pSniper ? static_cast<int>(pSniper->CurrentMission) : -1,
				pSniper ? StageFTypeIdOf(abstract_cast<TechnoClass*>(pSniper->Target)) : "none",
				fireVictim,
				g_stageFCase.NewUnitsIds[1], pVictim ? 1 : 0,
				StageFTypeIdOf(pVictim), pVictim ? pVictim->Health : -1);
			return;
		}

		if (_strcmpi(id, "a87-ivan-immune") == 0)
		{
			auto const pNeutral = StageFFindTechnoById(g_stageFCase.NewUnitsIds[0]);
			auto const pIvan = StageFFindTechnoById(g_stageFCase.NewUnitsIds[1]);
			auto const pControl = StageFFindTechnoById(g_stageFCase.NewUnitsIds[2]);
			auto const pFar = StageFFindTechnoById(g_stageFCase.NewUnitsIds[3]);

			// GetFireError is the entry the A87 manual-fire denial is installed on
			// (Hooks.TargetEvaluation.cpp patches both the UnitClass and the
			// InfantryClass vtable), so asking it about the immune unit and about an
			// equally distant non-immune control is the direct, read-only version of a
			// player right-clicking each of them. MouseOverObject is deliberately not
			// used: it is not patched, and it answered Select for both objects, so it
			// cannot tell the two apart. ignoreRange is set because both targets sit
			// at the same distance; only the refusal itself may differ.
			//
			// The near control is what the card acquires and kills, so while it lives
			// the card is reloading and the entry answers REARM for every target --
			// true but undiscriminating. The far control (16 cells, outside Range=7)
			// is never acquired and never fired at, so once the near control is gone
			// the timer is idle and this pair reads OK against ILLEGAL on the merits.
			const int fireIvan = pNeutral && pIvan
				? static_cast<int>(pNeutral->GetFireError(pIvan, 0, true))
				: -1;
			const int fireControl = pNeutral && pControl
				? static_cast<int>(pNeutral->GetFireError(pControl, 0, true))
				: -1;
			const int fireFar = pNeutral && pFar
				? static_cast<int>(pNeutral->GetFireError(pFar, 0, true))
				: -1;
			auto const pTarget = pNeutral
				? abstract_cast<TechnoClass*>(pNeutral->Target)
				: nullptr;

			A87::AuditLog("[A87] newunit sample case=%s frame=%d neutral=%u neutralFound=%d "
				"neutralHp=%d neutralTarget=%s neutralTargetId=%u fireIvan=%d "
				"fireControl=%d fireFar=%d ivan=%u ivanFound=%d ivanHp=%d ivanMax=%d "
				"control=%u controlFound=%d controlHp=%d "
				"far=%u farFound=%d farHp=%d\n",
				id, frame, g_stageFCase.NewUnitsIds[0], pNeutral ? 1 : 0,
				pNeutral ? pNeutral->Health : -1,
				StageFTypeIdOf(pTarget), pTarget ? pTarget->UniqueID : 0u,
				fireIvan, fireControl, fireFar,
				g_stageFCase.NewUnitsIds[1], pIvan ? 1 : 0,
				pIvan ? pIvan->Health : -1,
				pIvan && pIvan->GetTechnoType() ? pIvan->GetTechnoType()->Strength : -1,
				g_stageFCase.NewUnitsIds[2], pControl ? 1 : 0,
				pControl ? pControl->Health : -1,
				g_stageFCase.NewUnitsIds[3], pFar ? 1 : 0,
				pFar ? pFar->Health : -1);
			return;
		}
	}

	void StageFNewUnitsTick()
	{
		const int frame = Unsorted::CurrentFrame;
		const char* const id = g_stageFCase.CaseId;

		if (_strcmpi(id, "a87-studio") == 0)
		{
			auto const studio = StageFFindTechno("A87CARTOON", "ZJTRCountry");
			auto const data = studio ? TechnoExt::ExtMap.Find(studio) : nullptr;
			if (frame % 100 == 0 || (frame >= 1498 && frame <= 1504))
				A87::AuditLog("[A87] studio test frame=%d alive=%d left=%d\n", frame,
					studio ? 1 : 0, data ? data->AutoDeathTimer.GetTimeLeft() : -1);
			auto const collector = abstract_cast<FootClass*>(StageFFindTechno("A87ENGINEER", "ZJTRCountry"));
			if (data && collector && frame % 10 == 0)
			{
				for (const auto pos : data->A87_State.LiveCrates)
				{
					auto const cell = MapClass::Instance.TryGetCellAt(pos);
					if (!cell || cell->OverlayData != 0xA8 || cell->OverlayTypeIndex < 0)
						continue;
					const int cash = collector->Owner->Available_Money();
					const bool taken = cell->CollectCrate(collector);
					A87::AuditLog("[A87] studio test cell=(%d,%d) taken=%d delta=%d overlay=%d\n",
						pos.X, pos.Y, taken, collector->Owner->Available_Money() - cash, cell->OverlayTypeIndex);
					break;
				}
			}
			return;
		}

		// The victim can scatter after the first autonomous shot, before frame 90.
		// Bind the two live IDs at the first tick and keep them for the entire case.
		if (_strcmpi(id, "a87-snipe-convert") == 0 && !g_stageFCase.NewUnitsIds[1])
		{
			auto const pSniper = StageFFindTechno("A87SNIPE", "ZJTRCountry");
			auto const pVictim = StageFFindTechno("A87BLUE", "Russians");
			if (!pSniper || !pVictim)
				return;
			g_stageFCase.NewUnitsIds[0] = pSniper->UniqueID;
			g_stageFCase.NewUnitsIds[1] = pVictim->UniqueID;
			const auto cell = CellClass::Coord2Cell(pVictim->GetCoords());
			A87::AuditLog("[A87] snipe watch frame=%d sourceId=%u victimId=%u "
				"victim=%s owner=%s cell=(%d,%d) hp=%d\n",
				frame, pSniper->UniqueID, pVictim->UniqueID, StageFTypeIdOf(pVictim),
				StageFOwnerId(pVictim), cell.X, cell.Y, pVictim->Health);
		}

		// a87-deso-heal: keep asking for the deploy until the engine reports the
		// deployed state, so one dropped order cannot silently turn the case into
		// "the aura was never armed". The retries are the same engine command.
		if (_strcmpi(id, "a87-deso-heal") == 0)
		{
			auto const pDeso = abstract_cast<InfantryClass*>(
				StageFFindTechno("A87DESO", "ZJTRCountry"));

			if (pDeso && !pDeso->IsDeployed() && frame >= 300 && frame % 240 == 0)
			{
				pDeso->QueueMission(Mission::Unload, true);
				A87::AuditLog("[A87] newunit deso-heal retry case=%s deso=%u frame=%d "
					"mission=Unload\n", id, pDeso->UniqueID, frame);
			}
		}

		// a87-spy-unlock: the unlock is proven by the engine's own buildability
		// answer, never by A87's bookkeeping, so the post reading is taken on the
		// first frame the player house can really build the type.
		if (_strcmpi(id, "a87-spy-unlock") == 0 && !g_stageFCase.NewUnitsSpyUnlocked)
		{
			auto const pType = TechnoTypeClass::Find("A87BLUE");
			auto const pHouse = HouseClass::CurrentPlayer;

			if (pType && pHouse
				&& pHouse->CanBuild(pType, false, false) == CanBuildResult::Buildable)
			{
				g_stageFCase.NewUnitsSpyUnlocked = true;
				StageFLogBuildability("after");
				A87::AuditLog("[A87] newunit spy-unlock unlocked case=%s frame=%d type=A87BLUE\n",
					id, frame);
			}
		}

		if (frame - g_stageFCase.NewUnitsLastSample < g_stageFCase.NewUnitsSamplePeriod)
			return;

		g_stageFCase.NewUnitsLastSample = frame;
		StageFNewUnitsSample(frame);
	}

	void StageFPerformAction()
	{
		const char* const id = g_stageFCase.CaseId;
		if (_strcmpi(id, "p-no-libr") == 0 || _strcmpi(id, "p-with-libr") == 0)
			StageFLogBuildability();
		else if (_strcmpi(id, "e-capture") == 0)
			StageFQueueEngineerMission("Russians", "NAPOWR", 117, 39);
		else if (_strcmpi(id, "e-repair") == 0)
			StageFQueueEngineerMission("ZJTRCountry", "A87POWER", 20, 90);
		else if (_strcmpi(id, "e-bridge-repair") == 0)
			StageFSetupBridgeRepair();
		else if (_strcmpi(id, "e-disarm") == 0)
			StageFSetupDisarm();
		else if (_strcmpi(id, "e-group") == 0 || _strcmpi(id, "kc-group") == 0
			|| _strcmpi(id, "card-group") == 0 || _strcmpi(id, "x-coexist") == 0)
			StageFTriggerGrouping();
		else if (_strcmpi(id, "card-neutral") == 0)
			StageFCheckNeutralSelection();
		else if (_strcmpi(id, "wx-same-owner") == 0)
		{
			auto const pKiller = StageFFindTechno("A87WX", "ZJTRCountry");
			auto const pVictim = StageFFindTechno("MTNK", "ZJTRCountry", 74, 102);
			if (pKiller && pVictim)
			{
				pVictim->Health = 0;
				A87::OnTechnoDestroyed(pVictim, pKiller);
			}
			A87::AuditLog("[A87] stagef same-owner case=%s killer=%d victim=%d\n",
				id, pKiller ? 1 : 0, pVictim ? 1 : 0);
		}
		else if (_strcmpi(id, "wx-infantry") == 0)
			StageFDetonateArea("120mmx", "A87WX", "ZJTRCountry", "INIT", "Russians", 74, 102, 500);
		// 0.8.37: wx-rookie / wx-veteran / wx-elite share the wx-multi layout and only
		// differ in the attacker's rank, so they reuse this area detonation and the rank
		// comes from the source unit the case placed.
		else if (_strcmpi(id, "wx-multi") == 0 || _strcmpi(id, "wx-rookie") == 0)
			StageFDetonateArea("BlimpBomb", "A87WX", "ZJTRCountry", "MTNK", "Russians", 83, 93, 500, 0);
		else if (_strcmpi(id, "wx-veteran") == 0)
			StageFDetonateArea("BlimpBomb", "A87WX", "ZJTRCountry", "MTNK", "Russians", 83, 93, 500, 1);
		else if (_strcmpi(id, "wx-elite") == 0)
			StageFDetonateArea("BlimpBomb", "A87WX", "ZJTRCountry", "MTNK", "Russians", 83, 93, 500, 2);
		else if (_strcmpi(id, "yzj-infantry") == 0)
			StageFDetonateArea("BlimpBomb", "A87YZJ", "ZJTRCountry", "INIT", "Russians", 74, 102, 500);
		else if (_strcmpi(id, "yzj-multi") == 0)
			StageFDetonateArea("BlimpBomb", "A87YZJ", "ZJTRCountry", "MTNK", "Russians", 83, 93, 500);
		else if (_strcmpi(id, "x-wx-kuang") == 0)
			StageFDetonateArea("120mmx", "A87WX", "ZJTRCountry", "A87KUANG", "Russians", 58, 118, 5000);
		else if (_strcmpi(id, "x-yzj-ty") == 0)
			StageFDetonateArea("BlimpBomb", "A87YZJ", "ZJTRCountry", "A87TY", "Russians", 58, 118, 5000);
		else if (_strcmpi(id, "x-pressure") == 0)
			StageFRunPressure();
		else if (std::strncmp(id, "min-", 4) == 0)
		{
			// min-m03 stages one entrant at frame 90; the batch cases drive their
			// own delivery schedule from StageFMiningBatchTick. MIN-M05 issues no
			// order at all: the player builds and places the factory (and, on the
			// strict path, boards the entrant), so there is nothing for the harness
			// to stage here. MIN-V05 issues one Enter per staged non-A87 entrant.
			if (g_stageFCase.MiningEnterProbe)
			{
				// Read-only case: it asks the engine's own enter query and never
				// orders anything, so there is nothing to stage here. The probe itself
				// runs per-frame from StageFMiningTickInternal (its two passes live at
				// frames 20 and 300, which one-shot staging cannot cover).
			}
			else if (g_stageFCase.MiningV05)
				StageFMiningV05Order();
			else if (g_stageFCase.MiningV06)
				StageFMiningV06Order();
			else if (!g_stageFCase.MiningM05 && g_stageFCase.MiningBatchTarget == 0)
				StageFMiningOrderEnter();
		}
		else if (std::strncmp(id, "a87-", 4) == 0)
		{
			// 0.8.28: the five new-unit fixtures stage their own starting state and
			// then issue exactly one engine command each (see StageFNewUnitsOrder).
			if (g_stageFCase.NewUnits)
				StageFNewUnitsOrder();
		}
		else if (std::strncmp(id, "fc-bridge-", 10) == 0
			|| _strcmpi(id, "fc-ramp-valid") == 0
			|| _strcmpi(id, "fc-ramp-invalid") == 0)
			StageFRunSwapFixture();
	}

	void StageFReadConfig(CCINIClass* pINI)
	{
		g_stageFCase = {};
		if (!pINI)
			return;

		pINI->ReadString("A87.TestCase", "Id", "", g_stageFCase.CaseId, 64);
		// 0.8.19: Mode selects which disarm hypothesis this run tests. The default
		// is "attack" -- the order the engine's own dispatch tables actually
		// produce -- so an existing generated map keeps working unchanged.
		pINI->ReadString("A87.TestCase", "Mode", "attack", DisarmMode, 32);
		// 0.8.24: multi-entrant mining cases read their delivery/damage schedule
		// from the map. MinBatch=0 keeps every previously generated map on the
		// single-order path.
		g_stageFCase.MiningBatchTarget = pINI->ReadInteger("A87.TestCase", "MinBatch", 0);
		g_stageFCase.MiningDamageCount = pINI->ReadInteger("A87.TestCase", "MinDamage", 0);
		g_stageFCase.MiningDamageAfter = pINI->ReadInteger("A87.TestCase", "MinDamageAfter", 0);
		// 0.8.25: the miner/move plan only exists on the maps that opt in. A map
		// without MinMoveX/Y keeps the pre-0.8.25 no-move path unchanged.
		g_stageFCase.MiningBatchTargetB = pINI->ReadInteger("A87.TestCase", "MinBatchB", 0);
		g_stageFCase.MiningMoveX = pINI->ReadInteger("A87.TestCase", "MinMoveX", -1);
		g_stageFCase.MiningMoveY = pINI->ReadInteger("A87.TestCase", "MinMoveY", -1);
		g_stageFCase.MiningMoveBX = pINI->ReadInteger("A87.TestCase", "MinMoveBX", -1);
		g_stageFCase.MiningMoveBY = pINI->ReadInteger("A87.TestCase", "MinMoveBY", -1);
		// 0.8.26: MIN-M05 watches a factory the player really builds and places; the
		// map opts in here so no other case (and no plain map) ever arms it.
		g_stageFCase.MiningM05 = pINI->ReadBool("A87.TestCase", "MinM05", false);
		// 0.8.27: MIN-V05 arms the permission fixture; MinFinal lets the shorter new
		// fixtures cap their own final frame instead of waiting out 4800 frames.
		g_stageFCase.MiningV05 = pINI->ReadBool("A87.TestCase", "MinV05", false);
		g_stageFCase.MiningV06 = pINI->ReadBool("A87.TestCase", "MinV06", false);
		g_stageFCase.MiningEnterProbe = pINI->ReadBool("A87.TestCase", "MinEnterProbe", false);
		g_stageFCase.MiningP01 = pINI->ReadBool("A87.TestCase", "MinP01", false);
		g_stageFCase.MiningV03 = pINI->ReadBool("A87.TestCase", "MinV03", false);
		g_stageFCase.MiningB05 = pINI->ReadBool("A87.TestCase", "MinB05", false);
		g_stageFCase.MiningFinalFrame = pINI->ReadInteger("A87.TestCase", "MinFinal", 0);
		// 0.8.28: the new-unit fixtures arm one shared watcher; which sub-fixture runs
		// is decided by the case id, so a map only has to say NewUnits=1.
		g_stageFCase.NewUnits = pINI->ReadBool("A87.TestCase", "NewUnits", false);
		g_stageFCase.NewUnitsSamplePeriod =
			pINI->ReadInteger("A87.TestCase", "NewUnitsSample", 120);
		// 0.8.40 (docs/sync-update 7.5 item 26): opt in to the per-phase buildability table.
		g_stageFCase.BuildabilityTrack =
			pINI->ReadBool("A87.TestCase", "BuildabilityTrack", false);
		g_stageFCase.SuperWeaponTrack =
			pINI->ReadBool("A87.TestCase", "SuperWeaponTrack", false);
		// 0.8.42: opt in to the role-list reading. Only the crash fixture arms it.
		g_stageFCase.RoleListTrack =
			pINI->ReadBool("A87.TestCase", "RoleListTrack", false);
		g_stageFCase.Enabled = g_stageFCase.CaseId[0] != '\0';
		if (g_stageFCase.Enabled)
			A87::AuditLog("[A87] stagef harness armed case=%s mode=%s\n",
				g_stageFCase.CaseId, DisarmMode);
	}

	void StageFCaseHarnessTickInternal()
	{
		if (!g_stageFCase.Enabled)
			return;

		const int frame = Unsorted::CurrentFrame;
		if (!g_stageFCase.BaselineLogged && frame >= 30)
		{
			g_stageFCase.BaselineLogged = true;
			StageFLogObjects("baseline");

			if (g_stageFCase.BuildabilityTrack)
				StageFLogBuildability("baseline");

			if (g_stageFCase.SuperWeaponTrack)
				StageFLogSuperWeapons("baseline");

			if (g_stageFCase.RoleListTrack)
				StageFLogRoleLists("baseline");
		}

		if (!g_stageFCase.ActionDone && frame >= 90)
		{
			g_stageFCase.ActionDone = true;
			StageFPerformAction();
		}

		if (!g_stageFCase.MidLogged && frame >= 300)
		{
			g_stageFCase.MidLogged = true;
			StageFLogEngineerCase("mid");
			StageFLogObjects("mid");

			if (g_stageFCase.BuildabilityTrack)
				StageFLogBuildability("mid");

			if (g_stageFCase.SuperWeaponTrack)
				StageFLogSuperWeapons("mid");

			if (g_stageFCase.RoleListTrack)
				StageFLogRoleLists("mid");
		}

		// Mining cases need thousands of frames, not the 1200 the swap/engineer
		// cases use: a slave miner only respawns after SlaveRegenRate and then has
		// to travel to ore, harvest at HarvestRate and drive back. The final
		// snapshot (and the runner's stop marker) is therefore pushed out for the
		// long-running min-* cases. The legacy min-convert-building case keeps 1200
		// so its archived evidence stays comparable.
		const bool longMining = std::strncmp(g_stageFCase.CaseId, "min-", 4) == 0
			&& _strcmpi(g_stageFCase.CaseId, "min-convert-building") != 0;
		// Batch delivery builds a 20+ roster one walking entrant at a time, so it
		// needs a much wider window than a single harvest cycle (but still fits the
		// runner's timeout: 6600 frames ~= 440 s at the engine's 15 logic fps).
		// 0.8.26 MIN-M05 waits on the player, so it has no fixed completion frame:
		// its final snapshot is written as soon as the chain completes (roster
		// converted AND income seen), with a very wide cap only as a safety net so
		// a game left idle by the user still flushes one final snapshot.
		const int finalFrame = g_stageFCase.MiningM05 ? 180000
			: (g_stageFCase.MiningFinalFrame > 0 ? g_stageFCase.MiningFinalFrame
				: (g_stageFCase.MiningBatchTarget > 0 ? 6600
					: (longMining ? 4800 : 1200)));
		const bool finalDue = g_stageFCase.MiningM05
			? (g_stageFCase.MiningM05Done || frame >= finalFrame)
			: (frame >= finalFrame);
		if (!g_stageFCase.FinalLogged && finalDue)
		{
			g_stageFCase.FinalLogged = true;
			StageFLogEngineerCase("final");
			StageFLogObjects("final");

			if (g_stageFCase.BuildabilityTrack)
				StageFLogBuildability("final");

			if (g_stageFCase.SuperWeaponTrack)
				StageFLogSuperWeapons("final");

			if (g_stageFCase.RoleListTrack)
				StageFLogRoleLists("final");

			if (longMining)
				StageFLogMining("final");
			if (g_stageFCase.MiningV05)
				StageFMiningV05Dump();
		}

		// 0.8.21: the disarm case runs on the engine's own clock, not on frame 90.
		// A real Crazy Ivan has to walk to the carrier first, so the plant lands
		// on whatever frame it lands on and only then may the branch run. This
		// tick is what turns the case from "order at a fixed frame" into a state
		// machine; every other case is unaffected because Setup stays false.
		StageFDisarmTick();

		// 0.8.23: A87 mining cases (min-*) keep reading managed-miner state and,
		// for the mobile form, deploy it through the engine's own entry. Non-min
		// cases never enter this path.
		if (std::strncmp(g_stageFCase.CaseId, "min-", 4) == 0)
			StageFMiningTickInternal();

		// 0.8.28: the new-unit fixtures (a87-*) sample their own watched objects and
		// take the spy's post-infiltration buildability reading.
		if (g_stageFCase.NewUnits)
			StageFNewUnitsTick();
	}
}

namespace A87
{
	void SnipeDamageProbe(TechnoClass* pVictim, TechnoClass* pAttacker, int damage)
	{
		if (!g_stageFCase.NewUnits || _strcmpi(g_stageFCase.CaseId, "a87-snipe-convert") != 0
			|| !pVictim || !pAttacker || pVictim->UniqueID != g_stageFCase.NewUnitsIds[1]
			|| pAttacker->UniqueID != g_stageFCase.NewUnitsIds[0])
			return;

		const auto cell = CellClass::Coord2Cell(pVictim->GetCoords());
		const int rank = pVictim->Veterancy.IsElite() ? 2 : (pVictim->Veterancy.IsVeteran() ? 1 : 0);
		AuditLog("[A87] snipe settled frame=%d sourceId=%u victimId=%u victim=%s owner=%s "
			"cell=(%d,%d) damage=%d hp=%d rank=%d alive=%d\n",
			Unsorted::CurrentFrame, pAttacker->UniqueID, pVictim->UniqueID,
			StageFTypeIdOf(pVictim), StageFOwnerId(pVictim), cell.X, cell.Y,
			damage, pVictim->Health, rank, pVictim->IsAlive ? 1 : 0);
	}

	void Fc06HarnessTick()
	{
		if (g_fc06.Enabled && !g_fc06.Done
			&& Unsorted::CurrentFrame >= g_fc06.DelayFrames)
		{
			g_fc06.Done = true;
			Fc06Execute();
		}

		AdminFilterTickInternal();
		HostilityTickInternal();
		StageFCaseHarnessTickInternal();
	}
}
#endif

// Map-local TechnoType overrides for the Stage-F runtime cases.
//
// Why this exists: a case map cannot change a shipped TechnoType. The engine reads the
// map INI for its own scenario sections only and never merges arbitrary sections into the
// TechnoType definitions, so the earlier "append [A87FC] CanPassiveAquire=yes to the .map"
// approach silently did nothing -- which is why the Fanchuan never acquired a target in
// the FC cases while the WX/YELLOW types did (they already ship CanPassiveAquire=yes).
//
// The scenario's own CCINIClass is still readable while the map loads, so this file claims
// one reserved section there and applies a small whitelist of target-acquisition switches
// to the named types. Shipped rules are never touched: a map without the section behaves
// exactly as before, and unsupported keys are reported and skipped instead of applied.
//
// Only runtime-read switches are whitelisted. Fields the engine caches while parsing rules
// (Sight, GuardRange) were whitelisted in 0.8.3 and deliberately removed in 0.8.6: this
// hook runs after those values are already cached, so an override changed the type field
// without ever reaching a spawned unit (docs/36, docs/41 P2). Do not re-add cached fields;
// move the hook earlier instead, and prove the effect with a case before shipping it.
//
// Format (one line per override):
//
//   [A87.TechnoOverrides]
//   A87FC.CanPassiveAquire=yes
//   A87FC.CanRetaliate=no
//   A87FC.OpportunityFire=yes
//
namespace A87
{
	namespace
	{
		constexpr const char* MapOverridesSection = "A87.TechnoOverrides";

#ifndef IS_RELEASE_VER
		template <typename... Args>
		void LogOverride(const char* pFormat, Args... args)
		{
			AuditLog(pFormat, args...);
		}
#else
		template <typename... Args>
		void LogOverride(const char* /*pFormat*/, Args... /*args*/) {}
#endif

		// Applies one whitelisted switch and writes the value that was actually stored, so
		// the audit log proves what the engine will use rather than echoing the raw text.
		bool ApplyTechnoOverride(TechnoTypeClass* pType, const char* pFlag, INIClass* pINI,
			const char* pKey, char(&outValue)[32])
		{
			if (_strcmpi(pFlag, "CanPassiveAquire") == 0)
			{
				pType->CanPassiveAquire = pINI->ReadBool(MapOverridesSection, pKey, pType->CanPassiveAquire);
				std::snprintf(outValue, sizeof(outValue), "%s", pType->CanPassiveAquire ? "yes" : "no");
				return true;
			}

			if (_strcmpi(pFlag, "CanRetaliate") == 0)
			{
				pType->CanRetaliate = pINI->ReadBool(MapOverridesSection, pKey, pType->CanRetaliate);
				std::snprintf(outValue, sizeof(outValue), "%s", pType->CanRetaliate ? "yes" : "no");
				return true;
			}

			if (_strcmpi(pFlag, "OpportunityFire") == 0)
			{
				pType->OpportunityFire = pINI->ReadBool(MapOverridesSection, pKey, pType->OpportunityFire);
				std::snprintf(outValue, sizeof(outValue), "%s", pType->OpportunityFire ? "yes" : "no");
				return true;
			}

			return false;
		}
	}

	void ApplyMapTechnoOverrides(CCINIClass* pINI)
	{
		if (!pINI)
			return;

		const int keyCount = pINI->GetKeyCount(MapOverridesSection);

		for (int i = 0; i < keyCount; ++i)
		{
			const char* const pKey = pINI->GetKeyName(MapOverridesSection, i);
			if (!pKey)
				continue;

			const char* const pSeparator = std::strchr(pKey, '.');
			if (!pSeparator || pSeparator == pKey || pSeparator[1] == '\0')
			{
				LogOverride("[A87] map override skipped key=%s reason=expected TypeID.Flag\n", pKey);
				continue;
			}

			const size_t idLength = static_cast<size_t>(pSeparator - pKey);
			char typeId[64] {};
			if (idLength >= sizeof(typeId))
			{
				LogOverride("[A87] map override skipped key=%s reason=type id is too long\n", pKey);
				continue;
			}

			std::memcpy(typeId, pKey, idLength);
			const char* const pFlag = pSeparator + 1;

			TechnoTypeClass* const pType = TechnoTypeClass::Find(typeId);
			if (!pType)
			{
				LogOverride("[A87] map override skipped key=%s reason=unknown type %s\n", pKey, typeId);
				continue;
			}

			char appliedValue[32] {};
			if (!ApplyTechnoOverride(pType, pFlag, pINI, pKey, appliedValue))
			{
				LogOverride("[A87] map override skipped key=%s reason=flag %s is not allowed\n", pKey, pFlag);
				continue;
			}

			LogOverride("[A87] map override %s.%s=%s\n", typeId, pFlag, appliedValue);
		}
	}
}

// ScenarioClass::LoadFromINI is where the scenario's own CCINIClass becomes available --
// Phobos reads [Basic] from the same instruction. Units are created after the scenario has
// been read, so a TechnoType changed here still reaches every object the map spawns.
// Phobos chains its own hook onto this same address (0x68AD2F), so sharing it is expected
// and both hooks run.
DEFINE_HOOK(0x68AD2F, ScenarioClass_LoadFromINI_A87MapTechnoOverrides, 0x5)
{
	GET(CCINIClass*, pINI, EDI);

	A87::ApplyMapTechnoOverrides(pINI);

#ifndef IS_RELEASE_VER
	// Re-evaluate on every scenario load: any live diagnostic timer is killed first, then
	// a new one is registered only if this map carries [A87.Debug] InputDiag=yes. This is
	// also what stops a plain map switch from stacking timers (docs/44 stage A R3).
	A87RegisterInputDiagTimer(pINI);

	// Re-arm the FC06 harness for the incoming scenario; a map without the section
	// leaves it disarmed (docs/44 stage C).
	Fc06ReadConfig(pINI);
	AdminFilterReadConfig(pINI);
	HostilityReadConfig(pINI);
	StageFReadConfig(pINI);
#endif

	return 0;
}
