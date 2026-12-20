#pragma once

// A87 mining-factory entry rule. This file has no game-engine dependency and is
// compiled by both Phobos.dll and scripts/verify_a87_mining.ps1, so the exact
// decision order can be cross-checked against an independent Python reference.
//
// The engine-facing wrapper (A87::ResolveMiningEntryQuery, called once per tick from
// A87::MiningFactoryTick) resolves every field below from live objects, then defers to
// DecideMiningEntry. Keeping the rule pure is what lets the entry decision be tested
// without launching the game.
namespace A87::Mining
{
	// Everything the entry rule needs, already resolved from the engine so the rule
	// itself stays a pure function. Mirrors A87::Grouping::CrossGroupQuery in shape.
	struct MiningEntryQuery
	{
		bool FactoryEnabled;      // target type carries A87.MiningFactory.Enabled=yes
		bool FactoryAlive;        // target exists, is alive, not in limbo
		bool SameOwner;           // entrant and factory share the same house
		bool EntrantMayGarrison;  // entrant is infantry allowed to garrison/ride
		bool EntrantConvertible;  // entrant type carries A87.MiningFactory.Convertible=yes
		bool HasSlaveManager;     // factory has a SlaveManager hosting A87MINER nodes
		int FortressCount;        // current effective fortress occupants (0..FortressCapacity)
		int FortressCapacity;     // design capacity, fixed at 15 for both forms
		int MinerCount;           // SlaveManager::SlaveCount, incl. dead/respawning nodes
		int MaxMiners;            // design cap, fixed at 20
	};

	enum class MiningEntryDecision
	{
		NotHandled,     // not an A87 factory: caller must run the vanilla enter path
		NormalEnter,    // below capacity: caller must run the vanilla enter path
		ConvertToMiner, // at capacity: consume the entrant as one new managed miner
		Reject          // refuse entry and never consume the entrant
	};

	// Fixed decision order (docs/28 section 5.2). The sequence is contractual:
	//  1. not an A87 factory                        -> NotHandled
	//  2. dead / off-owner / non-garrisoner         -> Reject
	//  3. convertible && manager && under the cap   -> ConvertToMiner
	//  4. FortressCount < FortressCapacity          -> NormalEnter
	//  5. both the miner cap and the fortress full  -> Reject
	//
	// Conversion comes FIRST: this is the inverse of the original design, where the
	// fortress filled up before anyone became a miner (docs/28 section 5.2).
	MiningEntryDecision DecideMiningEntry(const MiningEntryQuery& query);

	// Pure model of the managed-miner roster, mirroring SlaveManagerClass node
	// accounting so docs/28 section 7.3 (the cap, the 0->20 ramp, dead/respawning
	// nodes) can be exercised without the engine. MinerCount is SlaveManager::SlaveCount:
	// it counts every managed node including Dead/Respawning ones, so killing miners
	// cannot be used to slip past MaxMiners.
	struct MinerRoster
	{
		int MinerCount; // managed nodes, alive or awaiting respawn
		int MaxMiners;  // design cap, fixed at 20
	};

	// Adds exactly one managed miner node when the roster is under the cap: returns
	// true and increments MinerCount on success, or changes nothing and returns false
	// once the cap is reached. This is the accounting half of the overflow conversion.
	// The fortress count is deliberately not modelled here because the engine hook
	// consumes the entrant before it is ever added to Passengers/Occupants, so the
	// fortress capacity of 15 is never exceeded by a conversion.
	bool TryAddMinerNode(MinerRoster& roster);
}
