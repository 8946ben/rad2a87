#include "../ext/a87/A87Grouping.h"

#include <iostream>
#include <string>
#include <vector>

int main()
{
	std::ios::sync_with_stdio(false);
	std::cin.tie(nullptr);

	int caseCount = 0;
	if (!(std::cin >> caseCount))
		return 2;

	for (int test = 0; test < caseCount; ++test)
	{
		int capacity = 0;
		int count = 0;
		std::cin >> capacity >> count;
		std::vector<A87::Grouping::Member> members;
		members.reserve(static_cast<size_t>(count));

		for (int i = 0; i < count; ++i)
		{
			uint32_t id = 0;
			int x = 0;
			int y = 0;
			int value = 0;
			std::cin >> id >> x >> y >> value;
			members.push_back({ id, x, y, value, nullptr });
		}

		const auto groups = A87::Grouping::ClusterMembers(std::move(members), capacity);
		if (groups.empty())
		{
			std::cout << "-\n";
			continue;
		}

		for (size_t groupIndex = 0; groupIndex < groups.size(); ++groupIndex)
		{
			if (groupIndex)
				std::cout << '|';
			for (size_t memberIndex = 0; memberIndex < groups[groupIndex].Members.size(); ++memberIndex)
			{
				if (memberIndex)
					std::cout << ',';
				std::cout << groups[groupIndex].Members[memberIndex].ObjectId;
			}
		}
		std::cout << '\n';
	}

	std::vector<A87::Grouping::HealthSample> health {
		{ 1, 1000, 1 }, { 2, 1, 1 }, { 3, 400, 200 }
	};
	const auto equalized = A87::Grouping::EqualizeHealth(health);
	int total = 0;
	for (int value : equalized)
	{
		if (value < 1)
			return 3;
		total += value;
	}
	if (total != 202)
		return 4;

	return 0;
}
