#include "A87Grouping.h"

#include <algorithm>
#include <limits>
#include <utility>

namespace A87::Grouping
{
	namespace
	{
		struct Distance
		{
			uint64_t Num;
			uint64_t Den;
		};

		// Exact comparison of non-negative fractions without cross multiplication.
		// Continued-fraction comparison avoids overflowing uint64_t when a large
		// candidate set produces centroids with large denominators.
		int CompareFractions(uint64_t leftNum, uint64_t leftDen, uint64_t rightNum, uint64_t rightDen)
		{
			bool inverted = false;

			for (;;)
			{
				const uint64_t leftQuotient = leftNum / leftDen;
				const uint64_t rightQuotient = rightNum / rightDen;

				if (leftQuotient != rightQuotient)
				{
					const int result = leftQuotient < rightQuotient ? -1 : 1;
					return inverted ? -result : result;
				}

				const uint64_t leftRemainder = leftNum % leftDen;
				const uint64_t rightRemainder = rightNum % rightDen;

				if (leftRemainder == 0 || rightRemainder == 0)
				{
					const int result = leftRemainder == rightRemainder
						? 0
						: (leftRemainder == 0 ? -1 : 1);
					return inverted ? -result : result;
				}

				leftNum = leftDen;
				leftDen = leftRemainder;
				rightNum = rightDen;
				rightDen = rightRemainder;
				inverted = !inverted;
			}
		}

		uint64_t Abs64(int64_t value)
		{
			return value < 0 ? static_cast<uint64_t>(-(value + 1)) + 1 : static_cast<uint64_t>(value);
		}

		int CompareSignedFractions(int64_t leftNum, int64_t leftDen, int64_t rightNum, int64_t rightDen)
		{
			const bool leftNegative = leftNum < 0;
			const bool rightNegative = rightNum < 0;

			if (leftNegative != rightNegative)
				return leftNegative ? -1 : 1;

			const int result = CompareFractions(Abs64(leftNum), static_cast<uint64_t>(leftDen),
				Abs64(rightNum), static_cast<uint64_t>(rightDen));
			return leftNegative ? -result : result;
		}

		Distance DistanceTo(const Member& member, const Centroid& center)
		{
			const int64_t dx = static_cast<int64_t>(member.CellX) * center.Total - center.SumX;
			const int64_t dy = static_cast<int64_t>(member.CellY) * center.Total - center.SumY;
			const uint64_t ux = Abs64(dx);
			const uint64_t uy = Abs64(dy);
			const uint64_t total = static_cast<uint64_t>(center.Total);

			return { ux * ux + uy * uy, total * total };
		}

		int CompareDistance(const Distance& left, const Distance& right)
		{
			return CompareFractions(left.Num, left.Den, right.Num, right.Den);
		}

		int CompareCenters(const Member& member, const Centroid& left, const Centroid& right)
		{
			const int distance = CompareDistance(DistanceTo(member, left), DistanceTo(member, right));

			if (distance != 0)
				return distance;

			if (left.AnchorId != right.AnchorId)
				return left.AnchorId < right.AnchorId ? -1 : 1;

			return 0;
		}

		Centroid CentroidOf(const std::vector<Member>& members)
		{
			Centroid result { 0, 0, 0, UINT32_MAX };

			for (auto const& member : members)
			{
				result.SumX += static_cast<int64_t>(member.CellX) * member.Value;
				result.SumY += static_cast<int64_t>(member.CellY) * member.Value;
				result.Total += member.Value;
				result.AnchorId = std::min(result.AnchorId, member.ObjectId);
			}

			return result;
		}

		Centroid PointCenter(const Member& member)
		{
			return { member.CellX, member.CellY, 1, member.ObjectId };
		}

		bool ContainsMember(const std::vector<Member>& selected, const Member& member)
		{
			return std::any_of(selected.begin(), selected.end(), [&member](const Member& item)
			{
				return item.ObjectId == member.ObjectId;
			});
		}

		std::vector<Centroid> FarthestSeeds(const std::vector<Member>& members, size_t k)
		{
			std::vector<Member> selected { members.front() };

			while (selected.size() < k)
			{
				const Member* best = nullptr;
				Distance bestDistance { 0, 1 };

				for (auto const& candidate : members)
				{
					if (ContainsMember(selected, candidate))
						continue;

					Distance closest { 0, 1 };
					bool hasClosest = false;

					for (auto const& seed : selected)
					{
						const Distance distance = DistanceTo(candidate, PointCenter(seed));

						if (!hasClosest || CompareDistance(distance, closest) < 0)
						{
							closest = distance;
							hasClosest = true;
						}
					}

					if (!best || CompareDistance(closest, bestDistance) > 0
						|| (CompareDistance(closest, bestDistance) == 0 && candidate.ObjectId < best->ObjectId))
					{
						best = &candidate;
						bestDistance = closest;
					}
				}

				if (!best)
					break;

				selected.push_back(*best);
			}

			std::vector<Centroid> result;
			result.reserve(selected.size());
			for (auto const& member : selected)
				result.push_back(PointCenter(member));

			return result;
		}

		std::vector<std::vector<Member>> Assign(const std::vector<Member>& members, const std::vector<Centroid>& centers)
		{
			std::vector<std::vector<Member>> clusters(centers.size());

			for (auto const& member : members)
			{
				size_t best = 0;
				for (size_t i = 1; i < centers.size(); ++i)
				{
					if (CompareCenters(member, centers[i], centers[best]) < 0)
						best = i;
				}
				clusters[best].push_back(member);
			}

			return clusters;
		}

		bool RepairEmptyClusters(std::vector<std::vector<Member>>& clusters, const std::vector<Centroid>& centers)
		{
			for (size_t empty = 0; empty < clusters.size(); ++empty)
			{
				if (!clusters[empty].empty())
					continue;

				size_t donorIndex = clusters.size();
				size_t donorMember = 0;

				for (size_t index = 0; index < clusters.size(); ++index)
				{
					if (clusters[index].size() < 2)
						continue;

					for (size_t i = 0; i < clusters[index].size(); ++i)
					{
						if (donorIndex == clusters.size())
						{
							donorIndex = index;
							donorMember = i;
							continue;
						}

						auto const& candidate = clusters[index][i];
						auto const& current = clusters[donorIndex][donorMember];
						const int cmp = CompareDistance(DistanceTo(candidate, centers[index]),
							DistanceTo(current, centers[donorIndex]));

						if (cmp > 0 || (cmp == 0 && (candidate.ObjectId < current.ObjectId
							|| (candidate.ObjectId == current.ObjectId && index < donorIndex))))
						{
							donorIndex = index;
							donorMember = i;
						}
					}
				}

				if (donorIndex == clusters.size())
					return false;

				clusters[empty].push_back(clusters[donorIndex][donorMember]);
				clusters[donorIndex].erase(clusters[donorIndex].begin() + donorMember);
			}

			return true;
		}

		std::vector<std::vector<Member>> KMeans(const std::vector<Member>& members, size_t k,
			const std::vector<Centroid>* initial, int maxIterations = 32)
		{
			std::vector<Centroid> centers = initial ? *initial : FarthestSeeds(members, k);
			std::vector<std::vector<Member>> clusters;
			std::vector<std::vector<uint32_t>> previous;
			bool hasPrevious = false;

			for (int iteration = 0; iteration < maxIterations; ++iteration)
			{
				clusters = Assign(members, centers);
				if (!RepairEmptyClusters(clusters, centers))
					return {};
				std::vector<std::vector<uint32_t>> signature;
				signature.reserve(clusters.size());

				for (auto const& cluster : clusters)
				{
					std::vector<uint32_t> ids;
					ids.reserve(cluster.size());
					for (auto const& member : cluster)
						ids.push_back(member.ObjectId);
					signature.push_back(std::move(ids));
				}

				centers.clear();
				centers.reserve(clusters.size());
				for (auto const& cluster : clusters)
					centers.push_back(CentroidOf(cluster));

				if (hasPrevious && signature == previous)
					break;

				previous = std::move(signature);
				hasPrevious = true;
			}

			return clusters;
		}

		std::vector<Group> MakeGroups(const std::vector<std::vector<Member>>& clusters)
		{
			std::vector<Group> groups;
			groups.reserve(clusters.size());

			for (auto const& cluster : clusters)
			{
				Group group;
				group.Members = cluster;
				std::sort(group.Members.begin(), group.Members.end(),
					[](const Member& left, const Member& right) { return left.ObjectId < right.ObjectId; });
				group.Center = CentroidOf(group.Members);
				groups.push_back(std::move(group));
			}

			return groups;
		}

		std::vector<Group> SplitGroup(const Group& group)
		{
			if (group.Members.size() < 2)
				return {};

			size_t leftIndex = 0;
			size_t rightIndex = 1;
			int64_t widest = -1;

			for (size_t i = 0; i < group.Members.size(); ++i)
			{
				for (size_t j = i + 1; j < group.Members.size(); ++j)
				{
					const int64_t dx = static_cast<int64_t>(group.Members[i].CellX) - group.Members[j].CellX;
					const int64_t dy = static_cast<int64_t>(group.Members[i].CellY) - group.Members[j].CellY;
					const int64_t span = dx * dx + dy * dy;

					if (span > widest)
					{
						leftIndex = i;
						rightIndex = j;
						widest = span;
					}
				}
			}

			std::vector<Centroid> initial {
				PointCenter(group.Members[leftIndex]), PointCenter(group.Members[rightIndex])
			};
			return MakeGroups(KMeans(group.Members, 2, &initial));
		}

		int CompareGroups(const Group& left, const Group& right)
		{
			const int x = CompareSignedFractions(left.Center.SumX, left.Center.Total,
				right.Center.SumX, right.Center.Total);
			if (x != 0)
				return x;

			const int y = CompareSignedFractions(left.Center.SumY, left.Center.Total,
				right.Center.SumY, right.Center.Total);
			if (y != 0)
				return y;

			if (left.Center.AnchorId != right.Center.AnchorId)
				return left.Center.AnchorId < right.Center.AnchorId ? -1 : 1;

			return 0;
		}
	}

	int64_t Group::TotalValue() const
	{
		int64_t total = 0;
		for (auto const& member : this->Members)
			total += member.Value;
		return total;
	}

	bool IsCrossGroupAttackAllowed(const CrossGroupQuery& query)
	{
		// A real enemy is the engine's business and always outranks an inner feud.
		if (!query.AttackerAllied)
			return false;

		// Units outside the statue's grouping system never join an inner feud,
		// whether they would be the attacker or the target.
		if (query.AttackerGroupId == NoGroupId || query.TargetGroupId == NoGroupId)
			return false;

		// Members of one group never turn on each other.
		if (query.AttackerGroupId == query.TargetGroupId)
			return false;

		// While either side still stands inside a statue's range the peace holds,
		// so a statue shelters its own members and anyone attacking into it.
		if (query.SafeZoneEnabled && (query.AttackerInSafeZone || query.TargetInSafeZone))
			return false;

		return true;
	}

	std::vector<Group> ClusterMembers(std::vector<Member> members, int capacity)
	{
		if (capacity <= 0)
			return {};

		std::sort(members.begin(), members.end(),
			[](const Member& left, const Member& right) { return left.ObjectId < right.ObjectId; });
		members.erase(std::remove_if(members.begin(), members.end(),
			[capacity](const Member& member) { return member.Value < 1 || member.Value > capacity; }), members.end());

		if (members.empty())
			return {};

		int64_t total = 0;
		for (auto const& member : members)
			total += member.Value;

		const size_t k = static_cast<size_t>(std::max<int64_t>(1, (total + capacity - 1) / capacity));
		std::vector<Group> groups = MakeGroups(KMeans(members, k, nullptr));

		for (;;)
		{
			size_t target = groups.size();
			int64_t excess = 0;

			for (size_t i = 0; i < groups.size(); ++i)
			{
				const int64_t value = groups[i].TotalValue();
				if (value <= capacity)
					continue;

				const int64_t over = value - capacity;
				if (target == groups.size() || over > excess
					|| (over == excess && groups[i].Center.AnchorId < groups[target].Center.AnchorId))
				{
					target = i;
					excess = over;
				}
			}

			if (target == groups.size())
				break;

			const Group targetGroup = groups[target];
			groups.erase(groups.begin() + target);
			auto split = SplitGroup(targetGroup);
			if (split.empty())
				return {};
			groups.insert(groups.end(), split.begin(), split.end());
		}

		std::sort(groups.begin(), groups.end(),
			[](const Group& left, const Group& right) { return CompareGroups(left, right) < 0; });
		return groups;
	}

	std::vector<int> EqualizeHealth(const std::vector<HealthSample>& members)
	{
		std::vector<int> result;
		result.reserve(members.size());
		if (members.empty())
			return result;

		int64_t pool = 0;
		int64_t maxPool = 0;
		for (auto const& member : members)
		{
			if (member.Strength <= 0 || member.Health <= 0)
				return {};
			pool += member.Health;
			maxPool += member.Strength;
		}

		const int64_t target = std::min(pool, maxPool);
		std::vector<std::pair<int64_t, size_t>> remainders;
		remainders.reserve(members.size());
		int64_t assigned = 0;

		for (size_t i = 0; i < members.size(); ++i)
		{
			const int64_t numerator = static_cast<int64_t>(members[i].Strength) * target;
			const int value = static_cast<int>(numerator / maxPool);
			result.push_back(value);
			assigned += value;
			remainders.emplace_back(numerator % maxPool, i);
		}

		std::sort(remainders.begin(), remainders.end(), [&members](auto const& left, auto const& right)
		{
			if (left.first != right.first)
				return left.first > right.first;
			return members[left.second].ObjectId < members[right.second].ObjectId;
		});

		for (int64_t extra = target - assigned; extra > 0; --extra)
			++result[remainders[static_cast<size_t>(target - assigned - extra)].second];

		// Largest-remainder apportionment can assign zero to a low-strength live unit.
		// Preserve liveness by moving one point from the strongest allocated donor.
		std::vector<size_t> zeroes;
		for (size_t i = 0; i < result.size(); ++i)
		{
			if (result[i] == 0)
				zeroes.push_back(i);
		}
		std::sort(zeroes.begin(), zeroes.end(), [&members](size_t left, size_t right)
		{
			return members[left].ObjectId < members[right].ObjectId;
		});

		for (size_t zero : zeroes)
		{
			size_t donor = result.size();
			for (size_t i = 0; i < result.size(); ++i)
			{
				if (result[i] <= 1)
					continue;
				if (donor == result.size() || result[i] > result[donor]
					|| (result[i] == result[donor] && members[i].ObjectId < members[donor].ObjectId))
					donor = i;
			}

			if (donor == result.size())
				return {};

			--result[donor];
			result[zero] = 1;
		}

		return result;
	}
}
