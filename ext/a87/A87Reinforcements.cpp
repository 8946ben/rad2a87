#include "A87Reinforcements.h"

#include <algorithm>

namespace A87::Reinforcements
{
	std::vector<int> CountsForRank(const RankedCounts& counts, RankTier rank, std::size_t typeCount)
	{
		auto const* selected = &counts.Rookie;
		if (rank == RankTier::Veteran)
			selected = &counts.Veteran;
		else if (rank == RankTier::Elite)
			selected = &counts.Elite;

		std::vector<int> result(typeCount, 0);
		const auto copyCount = std::min(typeCount, selected->size());
		for (std::size_t i = 0; i < copyCount; ++i)
			result[i] = std::max(0, selected->at(i));

		return result;
	}

	bool ShouldSpawnOnKill(const KillSpawnQuery& query)
	{
		if (!query.Enabled || !query.KillerValid || !query.VictimValid)
			return false;

		if (query.RequireDifferentOwner && query.SameOwner)
			return false;

		if (query.Kind == VictimKind::Unit)
			return query.AffectUnits;

		if (query.Kind == VictimKind::Building)
			return query.AffectBuildings;

		// 0.8.28 (docs/update_a87_1010 row 9): infantry is its own victim class so
		// the A87 tanya can convert foot victims with a different count table
		// without turning every other killer's VictimUnits switch on for infantry.
		if (query.Kind == VictimKind::Infantry)
			return query.AffectInfantry;

		return false;
	}

	bool ShouldSwapPositions(const PositionSwapQuery& query)
	{
		// Allied targets are NOT rejected (user decision 2026-10-04, docs/43 section 11):
		// force-attacking a friendly now trades places like any other attack. Friendlies
		// can never be auto-acquired, so this path only ever runs on explicit orders.
		return query.Enabled
			&& query.SourceValid
			&& query.TargetValid
			&& query.SourceGroundFoot
			&& query.TargetGroundFoot
			&& !query.SameObject;
	}

	SwapRejection ExplainSwapRejection(const SwapStateQuery& query)
	{
		if (!query.Enabled)
			return SwapRejection::Disabled;

		if (!query.SourceValid)
			return SwapRejection::SourceInvalid;
		if (!query.SourceAlive)
			return SwapRejection::SourceDead;
		if (query.SourceLimbo)
			return SwapRejection::SourceLimbo;
		if (query.SourceTransported)
			return SwapRejection::SourceTransported;
		if (!query.SourceGroundKind)
			return SwapRejection::SourceNotGroundFoot;
		if (query.SourceAirborne)
			return SwapRejection::SourceAirborne;

		if (!query.TargetValid)
			return SwapRejection::TargetInvalid;
		if (!query.TargetAlive)
			return SwapRejection::TargetDead;
		if (query.TargetLimbo)
			return SwapRejection::TargetLimbo;
		if (query.TargetTransported)
			return SwapRejection::TargetTransported;
		if (!query.TargetGroundKind)
			return SwapRejection::TargetNotGroundFoot;
		if (query.TargetAirborne)
			return SwapRejection::TargetAirborne;

		if (query.SameObject)
			return SwapRejection::SameObject;

		return SwapRejection::None;
	}

	const char* SwapRejectionReason(SwapRejection rejection)
	{
		switch (rejection)
		{
		case SwapRejection::None:                return "none";
		case SwapRejection::Disabled:            return "disabled";
		case SwapRejection::SourceInvalid:       return "source invalid";
		case SwapRejection::SourceDead:          return "source dead";
		case SwapRejection::SourceLimbo:         return "source limbo";
		case SwapRejection::SourceTransported:   return "source transported";
		case SwapRejection::SourceNotGroundFoot: return "source not ground foot";
		case SwapRejection::SourceAirborne:      return "source airborne";
		case SwapRejection::TargetInvalid:       return "target invalid";
		case SwapRejection::TargetDead:          return "target dead";
		case SwapRejection::TargetLimbo:         return "target limbo";
		case SwapRejection::TargetTransported:   return "target transported";
		case SwapRejection::TargetNotGroundFoot: return "target not ground foot";
		case SwapRejection::TargetAirborne:      return "target airborne";
		case SwapRejection::SameObject:          return "same object";
		}
		return "unknown";
	}

	BridgeRejection ExplainBridgeRejection(const BridgeLayerQuery& query)
	{
		// The source lands on the target's layer. If the target stays on the ground
		// (not on a bridge) and the source's landing cell really carries a bridge,
		// the source would end up under a bridge it cannot fit beneath.
		if (!query.TargetOnBridge && query.SourceLandingIsBridge
			&& query.SourceIsUnit && query.SourceTooBig)
		{
			return BridgeRejection::SourceTooBigForUnderBridge;
		}

		if (!query.SourceOnBridge && query.TargetLandingIsBridge
			&& query.TargetIsUnit && query.TargetTooBig)
		{
			return BridgeRejection::TargetTooBigForUnderBridge;
		}

		// 0.8.18 (docs/67 section 1.1): the under->deck direction is closed. Both
		// landing cells must really carry a bridge, which is the only evidence that
		// this is a genuine bridge and not a bare boolean combination: an ordinary
		// ground swap with a unit on a deck and a unit on plain ground next to it
		// leaves one of the two flags false and must stay allowed.
		if (!query.SourceOnBridge && query.TargetOnBridge
			&& query.TargetLandingIsBridge && query.SourceLandingIsBridge)
		{
			return BridgeRejection::SourceUnderBridgeToDeck;
		}

		return BridgeRejection::None;
	}

	const char* BridgeRejectionReason(BridgeRejection rejection)
	{
		switch (rejection)
		{
		case BridgeRejection::None:                       return "none";
		case BridgeRejection::SourceTooBigForUnderBridge: return "source too big for under bridge";
		case BridgeRejection::TargetTooBigForUnderBridge: return "target too big for under bridge";
		case BridgeRejection::SourceUnderBridgeToDeck:    return "source under bridge cannot swap up to deck";
		}
		return "unknown";
	}
}
