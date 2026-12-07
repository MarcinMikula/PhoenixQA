"""
policy_only_provider.py

Sprint 8 (Gap #9) — the FailureCategory.ACTIONABILITY baseline for
reasons whose evidence is an OBSERVED TEMPORAL CHANGE (two real DOM
snapshots), not a declared CSS capability. NOT a user-facing
AI_PROVIDER option (not wired into provider_factory.py), same
reasoning as heuristic_provider.py: this is an experimental control for
RH-1, not a third healing mode.

DESIGN — this is NOT a smaller/cheaper LLM. It's the promotion of an
existing GUARDRAIL to being the decision-maker itself.
`collector_metadata["target_state_changed_during_observation"]` is
strong enough to BE the decision, not merely validate one, for every
reason that shares this evidence shape. This provider applies exactly
that rule directly:

    state changed during observation   -> WAIT_AND_RETRY
    state unchanged during observation -> NO_SAFE_RECOVERY

This is the SAME rule `validate_visible_strategy()`/
`validate_enabled_strategy()` already encode as a correction check —
deliberately reusing the identical threshold and metadata key, not a
second, possibly-drifting reimplementation of the same idea. If that
rule ever changes, all three places need updating; a future refactor
could have the two `validate_*` functions call a shared helper this
provider also calls, but that consolidation isn't done yet — tracked
as a small follow-up, not blocking this slice.

SCOPE — `VISIBLE` (Sprint 8, original) and `ENABLED` (Sprint 8, widened
here) — both share the identical evidence shape and the identical
policy rule by design (`ENABLED` was deliberately built to mirror
`VISIBLE`'s temporal model, not `RECEIVES_EVENTS`' declarative one —
see `actionability_collector.py`'s module docstring). This is why
widening this provider to `ENABLED` is a scope check change, not new
logic: the branch below sets `reason=context.actionability_reason`
instead of hardcoding `VISIBLE`, and that's the entire difference.
Explicitly NOT `RECEIVES_EVENTS`: its evidence is CSS-declaration-based
(animation/transition capability), not an observed fact — a
policy-only decision there would be testing something structurally
weaker, not a cleaner comparison. `LOCATOR_RESOLUTION` has its own,
separate baseline (`HeuristicProvider`) — a different category needs a
genuinely different baseline shape, not this class extended to cover
it.
"""
from phoenix.ai.base_provider import BaseProvider, HealingContext, ProviderResult
from phoenix.collector.failure_classifier import ActionabilityReason, FailureCategory
from phoenix.healing.actions import ActionabilityStrategy, ActionabilityStrategyKind
from config.settings import Settings

_SUPPORTED_REASONS = frozenset({ActionabilityReason.VISIBLE, ActionabilityReason.ENABLED})


class PolicyOnlyProvider(BaseProvider):
    def __init__(self, settings: Settings = None):
        # Accepted for interface parity with real providers — see
        # heuristic_provider.py's identical note. Nothing here reads it.
        self.settings = settings

    def analyze_failure(self, context: HealingContext) -> ProviderResult:
        """
        Zero-LLM baseline for FailureCategory.ACTIONABILITY /
        {VISIBLE, ENABLED} only. Raises NotImplementedError for
        anything else — same explicit-guard discipline
        OllamaProvider.analyze_failure() and HeuristicProvider.analyze_failure()
        already apply, rather than silently assuming a category/reason
        this provider was never designed for.
        """
        if (
            context.category != FailureCategory.ACTIONABILITY
            or context.actionability_reason not in _SUPPORTED_REASONS
        ):
            raise NotImplementedError(
                f"PolicyOnlyProvider has no baseline for category={context.category}, "
                f"actionability_reason={context.actionability_reason} — "
                f"ACTIONABILITY/{{VISIBLE, ENABLED}} only (see Gap #9 in docs/gaps.md). "
                f"RECEIVES_EVENTS' evidence shape doesn't fit this provider's rule; "
                f"LOCATOR_RESOLUTION's baseline is HeuristicProvider, a separate class."
            )

        metadata = context.collector_metadata or {}
        state_changed = metadata.get("target_state_changed_during_observation", False)

        if state_changed:
            return ProviderResult(
                action=ActionabilityStrategy(
                    confidence=1.0,
                    reasoning=(
                        "collector_metadata reports the target's observed state "
                        "changed during the collection window — direct evidence "
                        "waiting longer may resolve the actionability failure."
                    ),
                    raw_response="",
                    reason=context.actionability_reason,
                    strategy=ActionabilityStrategyKind.WAIT_AND_RETRY,
                    suggested_wait_ms=metadata.get("observation_window_ms"),
                )
            )

        return ProviderResult(
            action=ActionabilityStrategy(
                confidence=1.0,
                reasoning=(
                    "collector_metadata reports no change in the target's "
                    "observed state during the collection window — no evidence "
                    "waiting would help."
                ),
                raw_response="",
                reason=context.actionability_reason,
                strategy=ActionabilityStrategyKind.NO_SAFE_RECOVERY,
            )
        )

    def health_check(self) -> bool:
        """Always available — no network dependency, no model to be
        missing. Present only for BaseProvider interface parity."""
        return True