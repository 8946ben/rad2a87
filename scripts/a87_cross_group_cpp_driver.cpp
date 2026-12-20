#include "../ext/a87/A87Grouping.h"

#include <iostream>

// Feeds cross-group queries into the pure rule so the truth table can be compared
// against an independent Python reference. Same shape as the grouping driver:
// no engine headers, compiled directly by scripts/verify_a87_cross_group.ps1.
int main()
{
	std::ios::sync_with_stdio(false);
	std::cin.tie(nullptr);

	int caseCount = 0;
	if (!(std::cin >> caseCount))
		return 2;

	for (int test = 0; test < caseCount; ++test)
	{
		uint32_t attackerGroup = 0;
		uint32_t targetGroup = 0;
		int allied = 0;
		int attackerSafe = 0;
		int targetSafe = 0;
		int safeEnabled = 0;

		if (!(std::cin >> attackerGroup >> targetGroup >> allied >> attackerSafe >> targetSafe >> safeEnabled))
			return 2;

		const A87::Grouping::CrossGroupQuery query {
			attackerGroup,
			targetGroup,
			allied != 0,
			attackerSafe != 0,
			targetSafe != 0,
			safeEnabled != 0,
		};

		std::cout << (A87::Grouping::IsCrossGroupAttackAllowed(query) ? 1 : 0) << '\n';
	}

	return 0;
}
