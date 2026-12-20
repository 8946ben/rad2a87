#include "A87Mining.h"

namespace A87::Mining
{
	MiningEntryDecision DecideMiningEntry(const MiningEntryQuery& query)
	{
		// 1. Anything that is not an A87 mining factory is none of our business; the
		//    caller must fall through to the vanilla enter/garrison path untouched.
		if (!query.FactoryEnabled)
			return MiningEntryDecision::NotHandled;

		// 2. A factory that is gone/off-owner, or an entrant that could never legally
		//    garrison, is refused outright. Reject (not NotHandled) so the caller stops
		//    the enter task instead of handing a bogus entrant back to vanilla code.
		if (!query.FactoryAlive || !query.SameOwner || !query.EntrantMayGarrison)
			return MiningEntryDecision::Reject;

		// 3. Conversion comes FIRST. A convertible entrant becomes a miner as long as a
		//    slave manager exists to host it and the roster is under the cap -- no matter
		//    how many fortress slots happen to be free. This is the inverse of the
		//    original design, where the fortress had to fill up before anyone converted.
		//
		//    All three conditions must hold together. If any fails the entrant falls
		//    through to a normal garrison entry (step 4) instead of being consumed, so a
		//    factory that is missing its SlaveManager degrades gracefully and can never
		//    swallow an infantry. MinerCount counts dead/respawning nodes too, so killing
		//    miners cannot be used to sneak past the cap.
		if (query.EntrantConvertible && query.HasSlaveManager && query.MinerCount < query.MaxMiners)
			return MiningEntryDecision::ConvertToMiner;

		// 4. Not converting (miner cap reached, or the entrant is not convertible):
		//    the vanilla path owns the entrant while a fortress slot is free.
		if (query.FortressCount < query.FortressCapacity)
			return MiningEntryDecision::NormalEnter;

		// 5. Miner cap and fortress capacity both reached: refuse without consuming the
		//    entrant, leaving it alive and under player control.
		return MiningEntryDecision::Reject;
	}

	bool TryAddMinerNode(MinerRoster& roster)
	{
		// MinerCount already includes dead/respawning nodes, so a full roster stays full
		// no matter how many miners are currently alive on the map. This is what stops
		// the player from bypassing MaxMiners by losing miners.
		if (roster.MinerCount >= roster.MaxMiners)
			return false;

		++roster.MinerCount;
		return true;
	}
}
