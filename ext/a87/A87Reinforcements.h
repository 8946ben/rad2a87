#pragma once

#include <cstddef>
#include <vector>

// Engine-independent rules for A87 death/kill reinforcements and the Fanchuan
// position-swap weapon. The live engine wrapper resolves these facts from game
// objects; this unit stays pure so its boundary behaviour can be cross-checked.
namespace A87::Reinforcements
{
	enum class RankTier
	{
		Rookie,
		Veteran,
		Elite
	};

	enum class VictimKind
	{
		Other = 0,
		Unit = 1,
		Building = 2,
		// 0.8.28 (docs/update_a87_1010 row 9): the A87 tanya converts infantry
		// victims as well, with its own count table. Appended so the driver's
		// numeric kind ids stay stable.
		Infantry = 3
	};

	struct RankedCounts
	{
		std::vector<int> Rookie;
		std::vector<int> Veteran;
		std::vector<int> Elite;
	};

	// Returns one non-negative count per configured spawn type. Missing entries
	// are zero and negative INI values are clamped to zero.
	std::vector<int> CountsForRank(const RankedCounts& counts, RankTier rank, std::size_t typeCount);

	struct KillSpawnQuery
	{
		bool Enabled;
		bool KillerValid;
		bool VictimValid;
		VictimKind Kind;
		bool AffectUnits;
		bool AffectBuildings;
		// 0.8.28: infantry victims get their own switch (docs/update_a87_1010 row 9).
		bool AffectInfantry;
		bool RequireDifferentOwner;
		bool SameOwner;
	};

	bool ShouldSpawnOnKill(const KillSpawnQuery& query);

	struct PositionSwapQuery
	{
		bool Enabled;
		bool SourceValid;
		bool TargetValid;
		bool SourceGroundFoot;
		bool TargetGroundFoot;
		// Observation only. Since 0.8.8 ShouldSwapPositions deliberately ignores it
		// (allied force-attacks swap like any other attack, docs/43 section 11), so a
		// reader must not mistake this field for a still-active gate.
		bool Allied;
		bool SameObject;
	};

	bool ShouldSwapPositions(const PositionSwapQuery& query);

	// Raw engine-side state of the two objects at the moment the swap gate runs.
	// This is what the runtime samples and what the FC06 harness logs; the detailed
	// rejection report may read nothing else.
	struct SwapStateQuery
	{
		bool Enabled;
		bool SourceValid;        // live object pointer with an owner
		bool SourceAlive;        // IsAlive && Health > 0
		bool SourceLimbo;        // InLimbo
		bool SourceTransported;  // Transporter != nullptr
		bool SourceGroundKind;   // WhatAmI is Infantry or Unit
		bool SourceAirborne;     // IsInAir()
		bool TargetValid;
		bool TargetAlive;
		bool TargetLimbo;
		bool TargetTransported;
		bool TargetGroundKind;
		bool TargetAirborne;
		bool SameObject;
	};

	// Log-facing rejection categories, in evaluation order (docs/44 stage C): the
	// source side is explained before the target side, and within one side invalid
	// -> dead -> limbo -> transported -> not ground foot -> airborne.
	enum class SwapRejection : int
	{
		None = 0,
		Disabled,
		SourceInvalid,
		SourceDead,
		SourceLimbo,
		SourceTransported,
		SourceNotGroundFoot,
		SourceAirborne,
		TargetInvalid,
		TargetDead,
		TargetLimbo,
		TargetTransported,
		TargetNotGroundFoot,
		TargetAirborne,
		SameObject,
	};

	// Detailed form of ShouldSwapPositions for the runtime and the FC06 logs. Must
	// stay consistent with ShouldSwapPositions under the fold rule (GroundFoot =
	// Alive && !Limbo && !Transported && GroundKind && !Airborne), which
	// verify_a87_reinforcements.py checks exhaustively over all 2^14 states.
	SwapRejection ExplainSwapRejection(const SwapStateQuery& query);

	// Stable log token for a rejection, e.g. "target transported". Never nullptr.
	const char* SwapRejectionReason(SwapRejection rejection);

	// Bridge-layer guard (FC07). IsClearToMove receives only speed/movement-zone
	// data, so it cannot enforce the UnitType-specific TooBigToFitUnderBridge rule;
	// the swap path evaluates this between the structural gates and the generic
	// terrain check. A mover's landing cell is the *other* object's current cell and
	// the layer it lands on is the other object's OnBridge state, which is exactly
	// what the runtime samples (docs/57 section 3, docs/58 section 4.3). Kept pure
	// so the whole 2^8 state space can be cross-checked against the Python model.
	struct BridgeLayerQuery
	{
		bool SourceOnBridge;         // source object's own OnBridge
		bool TargetOnBridge;         // target object's own OnBridge
		bool SourceLandingIsBridge;  // ContainsBridge() of the source's landing cell
		bool TargetLandingIsBridge;  // ContainsBridge() of the target's landing cell
		bool SourceIsUnit;           // TooBigToFitUnderBridge only applies to Unit types
		bool TargetIsUnit;
		bool SourceTooBig;           // source UnitType->TooBigToFitUnderBridge
		bool TargetTooBig;
	};

	enum class BridgeRejection : int
	{
		None = 0,
		SourceTooBigForUnderBridge,
		TargetTooBigForUnderBridge,
		// 0.8.18 (docs/67 section 1.1): the user closed the under->deck direction.
		// A source that really stands beneath a deck cannot be swapped up onto it,
		// not even when a fixture forced that unreachable start state.
		SourceUnderBridgeToDeck,
	};

	// Source side is explained before the target side, matching the runtime order.
	BridgeRejection ExplainBridgeRejection(const BridgeLayerQuery& query);

	// Stable log token, e.g. "source too big for under bridge". Never nullptr.
	const char* BridgeRejectionReason(BridgeRejection rejection);
}
