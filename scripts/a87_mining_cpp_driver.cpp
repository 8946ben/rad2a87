#include "../ext/a87/A87Mining.h"

#include <iostream>

// Feeds mining-factory entry queries into the pure rule so the truth table can be
// compared against an independent Python reference. Same shape as the cross-group
// driver: no engine headers, compiled directly by scripts/verify_a87_mining.ps1.
//
// Each case is ten integers in MiningEntryQuery declaration order: six 0/1 booleans
// followed by FortressCount, FortressCapacity, MinerCount, MaxMiners. The driver
// prints the decision as its underlying integer so the Python side can compare
// NotHandled=0 / NormalEnter=1 / ConvertToMiner=2 / Reject=3 directly.
int main()
{
	std::ios::sync_with_stdio(false);
	std::cin.tie(nullptr);

	int caseCount = 0;
	if (!(std::cin >> caseCount))
		return 2;

	for (int test = 0; test < caseCount; ++test)
	{
		int factoryEnabled = 0;
		int factoryAlive = 0;
		int sameOwner = 0;
		int entrantMayGarrison = 0;
		int entrantConvertible = 0;
		int hasSlaveManager = 0;
		int fortressCount = 0;
		int fortressCapacity = 0;
		int minerCount = 0;
		int maxMiners = 0;

		if (!(std::cin >> factoryEnabled >> factoryAlive >> sameOwner >> entrantMayGarrison
			>> entrantConvertible >> hasSlaveManager >> fortressCount >> fortressCapacity
			>> minerCount >> maxMiners))
			return 2;

		const A87::Mining::MiningEntryQuery query {
			factoryEnabled != 0,
			factoryAlive != 0,
			sameOwner != 0,
			entrantMayGarrison != 0,
			entrantConvertible != 0,
			hasSlaveManager != 0,
			fortressCount,
			fortressCapacity,
			minerCount,
			maxMiners,
		};

		std::cout << static_cast<int>(A87::Mining::DecideMiningEntry(query)) << '\n';
	}

	// Roster accounting (docs/28 7.3): each case is initialMinerCount, MaxMiners and a
	// number of overflow-conversion attempts. We replay the attempts through
	// TryAddMinerNode and print the resulting node count and how many succeeded, so
	// the Python reference can compare the 10->50 ramp and the 41st rejection.
	int rosterCount = 0;
	if (!(std::cin >> rosterCount))
		return 2;

	for (int test = 0; test < rosterCount; ++test)
	{
		int minerCount = 0;
		int maxMiners = 0;
		int attempts = 0;
		if (!(std::cin >> minerCount >> maxMiners >> attempts))
			return 2;

		A87::Mining::MinerRoster roster { minerCount, maxMiners };
		int successes = 0;
		for (int attempt = 0; attempt < attempts; ++attempt)
		{
			if (A87::Mining::TryAddMinerNode(roster))
				++successes;
		}

		std::cout << roster.MinerCount << ' ' << successes << '\n';
	}

	return 0;
}
