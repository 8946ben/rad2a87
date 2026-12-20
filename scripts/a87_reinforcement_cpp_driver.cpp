#include "../ext/a87/A87Reinforcements.h"

#include <iostream>
#include <vector>

// Feeds reinforcement / position-swap queries into the pure rule so the truth
// table can be compared against an independent Python reference
// (scripts/a87_reinforcement_model.py). No engine headers: scripts/
// verify_a87_reinforcements.ps1 compiles this together with A87Reinforcements.cpp
// under /W4 /WX.
//
// stdin protocol, three sections back to back:
//   1) <countCases>
//      per case: rank typeCount lenRookie v.. lenVeteran v.. lenElite v..
//   2) <killCases>
//      per case: enabled killerValid victimValid kind affectUnits
//                affectBuildings requireDifferentOwner sameOwner
//   3) <swapCases>
//      per case: enabled sourceValid targetValid sourceGroundFoot
//                targetGroundFoot allied sameObject
//   4) <swapStateCases>
//      per case: the 14 SwapStateQuery bits in declaration order; each yields one
//      integer, the SwapRejection enum value of ExplainSwapRejection
//   5) <bridgeCases>
//      per case: the 8 BridgeLayerQuery bits in declaration order; each yields one
//      integer, the BridgeRejection enum value of ExplainBridgeRejection
// stdout is a flat token stream: typeCount integers per counts case, then one
// 0/1 per kill case, then one 0/1 per swap case, then one rejection id per swap
// state case, then one rejection id per bridge case. The Python side knows every
// expected width, so zero-length type cases stay unambiguous.
namespace
{
	bool ReadVector(std::vector<int>& out)
	{
		int size = 0;

		if (!(std::cin >> size))
			return false;

		out.resize(static_cast<std::size_t>(size));

		for (int index = 0; index < size; ++index)
			if (!(std::cin >> out[static_cast<std::size_t>(index)]))
				return false;

		return true;
	}

	A87::Reinforcements::RankTier TierOf(int rank)
	{
		if (rank == 2)
			return A87::Reinforcements::RankTier::Elite;

		if (rank == 1)
			return A87::Reinforcements::RankTier::Veteran;

		return A87::Reinforcements::RankTier::Rookie;
	}
}

int main()
{
	std::ios::sync_with_stdio(false);
	std::cin.tie(nullptr);

	int countCases = 0;
	if (!(std::cin >> countCases))
		return 2;

	for (int test = 0; test < countCases; ++test)
	{
		int rank = 0;
		int typeCount = 0;
		if (!(std::cin >> rank >> typeCount))
			return 2;

		A87::Reinforcements::RankedCounts counts;
		if (!ReadVector(counts.Rookie) || !ReadVector(counts.Veteran) || !ReadVector(counts.Elite))
			return 2;

		const auto result = A87::Reinforcements::CountsForRank(
			counts, TierOf(rank), static_cast<std::size_t>(typeCount));

		for (int index = 0; index < typeCount; ++index)
			std::cout << result[static_cast<std::size_t>(index)] << '\n';
	}

	int killCases = 0;
	if (!(std::cin >> killCases))
		return 2;

	for (int test = 0; test < killCases; ++test)
	{
		int enabled = 0;
		int killerValid = 0;
		int victimValid = 0;
		int kind = 0;
		int affectUnits = 0;
		int affectBuildings = 0;
		int affectInfantry = 0;
		int requireDifferentOwner = 0;
		int sameOwner = 0;

		if (!(std::cin >> enabled >> killerValid >> victimValid >> kind
			>> affectUnits >> affectBuildings >> affectInfantry
			>> requireDifferentOwner >> sameOwner))
			return 2;

		const A87::Reinforcements::KillSpawnQuery query {
			enabled != 0,
			killerValid != 0,
			victimValid != 0,
			kind == 3 ? A87::Reinforcements::VictimKind::Infantry
				: kind == 2 ? A87::Reinforcements::VictimKind::Building
				: kind == 1 ? A87::Reinforcements::VictimKind::Unit
				: A87::Reinforcements::VictimKind::Other,
			affectUnits != 0,
			affectBuildings != 0,
			affectInfantry != 0,
			requireDifferentOwner != 0,
			sameOwner != 0,
		};

		std::cout << (A87::Reinforcements::ShouldSpawnOnKill(query) ? 1 : 0) << '\n';
	}

	int swapCases = 0;
	if (!(std::cin >> swapCases))
		return 2;

	for (int test = 0; test < swapCases; ++test)
	{
		int enabled = 0;
		int sourceValid = 0;
		int targetValid = 0;
		int sourceGroundFoot = 0;
		int targetGroundFoot = 0;
		int allied = 0;
		int sameObject = 0;

		if (!(std::cin >> enabled >> sourceValid >> targetValid >> sourceGroundFoot
			>> targetGroundFoot >> allied >> sameObject))
			return 2;

		const A87::Reinforcements::PositionSwapQuery query {
			enabled != 0,
			sourceValid != 0,
			targetValid != 0,
			sourceGroundFoot != 0,
			targetGroundFoot != 0,
			allied != 0,
			sameObject != 0,
		};

		std::cout << (A87::Reinforcements::ShouldSwapPositions(query) ? 1 : 0) << '\n';
	}

	int swapStateCases = 0;
	if (!(std::cin >> swapStateCases))
		return 2;

	for (int test = 0; test < swapStateCases; ++test)
	{
		int bits[14] = {};
		for (int& bit : bits)
		{
			if (!(std::cin >> bit))
				return 2;
		}

		const A87::Reinforcements::SwapStateQuery state {
			bits[0] != 0,  bits[1] != 0,  bits[2] != 0,  bits[3] != 0,
			bits[4] != 0,  bits[5] != 0,  bits[6] != 0,  bits[7] != 0,
			bits[8] != 0,  bits[9] != 0,  bits[10] != 0, bits[11] != 0,
			bits[12] != 0, bits[13] != 0,
		};

		std::cout << static_cast<int>(A87::Reinforcements::ExplainSwapRejection(state)) << '\n';
	}

	int bridgeCases = 0;
	if (!(std::cin >> bridgeCases))
		return 2;

	for (int test = 0; test < bridgeCases; ++test)
	{
		int bits[8] = {};
		for (int& bit : bits)
		{
			if (!(std::cin >> bit))
				return 2;
		}

		const A87::Reinforcements::BridgeLayerQuery query {
			bits[0] != 0, bits[1] != 0, bits[2] != 0, bits[3] != 0,
			bits[4] != 0, bits[5] != 0, bits[6] != 0, bits[7] != 0,
		};

		std::cout << static_cast<int>(A87::Reinforcements::ExplainBridgeRejection(query)) << '\n';
	}

	return 0;
}