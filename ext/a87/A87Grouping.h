#pragma once

#include <cstdint>
#include <vector>

class TechnoClass;

namespace A87::Grouping
{
	struct Member
	{
		uint32_t ObjectId;
		int CellX;
		int CellY;
		int Value;
		TechnoClass* Object;
	};

	struct Centroid
	{
		int64_t SumX;
		int64_t SumY;
		int64_t Total;
		uint32_t AnchorId;
	};

	struct Group
	{
		std::vector<Member> Members;
		Centroid Center;

		int64_t TotalValue() const;
	};

	struct HealthSample
	{
		uint32_t ObjectId;
		int Strength;
		int Health;
	};

	// Mirrors A87::NoGroupId from A87Ext.h. Repeated here so this file keeps its
	// engine-free compilation unit (see scripts/verify_a87_cpp_model.ps1).
	constexpr uint32_t NoGroupId = 0;

	// Everything the cross-group rule needs, already resolved from the engine so
	// the rule itself stays a pure function.
	struct CrossGroupQuery
	{
		uint32_t AttackerGroupId;
		uint32_t TargetGroupId;
		bool AttackerAllied;
		bool AttackerInSafeZone;
		bool TargetInSafeZone;
		bool SafeZoneEnabled;
	};

	// True when a unit may attack an *allied* target because both were assigned to
	// different A87 small groups and neither remains under a statue's protection.
	// Real enemies never consult this: the engine already lets them fight.
	bool IsCrossGroupAttackAllowed(const CrossGroupQuery& query);

	// Deterministic member-value weighted K-Means with recursive splitting.
	// This file has no game-engine dependency and is compiled by both Phobos.dll
	// and scripts/verify_a87_cpp_model.ps1.
	std::vector<Group> ClusterMembers(std::vector<Member> members, int capacity);

	// Largest-remainder proportional allocation. Every live input remains at
	// least 1 HP and the output sum equals min(sum(Health), sum(Strength)).
	std::vector<int> EqualizeHealth(const std::vector<HealthSample>& members);
}
