"""Gates: item done, scope done, merge and release never pass on weak proof."""

from __future__ import annotations

from dataclasses import replace

import pytest

from context_rail.kernel.gates import (
    CheckState,
    GateDecision,
    ReferenceRequirement,
    ReferenceState,
    ResultState,
    ReviewState,
    evaluate_gate,
    reference_reasons,
)
from context_rail.model.policy import Gate

REVIEWER_MODEL = "custom:gemini-3.8-flash-LTN-0"


def fresh(slug: str = "unit", acceptance: bool = False, candidate: str | None = "c1") -> CheckState:
    return CheckState(slug, True, "fresh", candidate, acceptance)


def approving(candidate: str = "c1") -> ReviewState:
    return ReviewState("approve", candidate, "reviewer-1", REVIEWER_MODEL)


def test_empty_required_checks_blocks(policy):
    decision = evaluate_gate(policy, "item_done", "login", [], None, False, "c1")
    assert decision.allowed is False
    assert decision.reasons


@pytest.mark.parametrize("freshness", ["stale", "unknown", "missing", "Fresh", ""])
def test_every_non_fresh_check_blocks(policy, freshness):
    checks = [CheckState("unit", True, freshness, "c1", False)]
    decision = evaluate_gate(policy, "item_done", "login", checks, approving(), False, "c1")
    assert decision.allowed is False
    assert any("unit" in reason for reason in decision.reasons)


def test_a_failed_check_blocks_even_when_fresh(policy):
    checks = [CheckState("unit", False, "fresh", "c1", False)]
    assert evaluate_gate(policy, "item_done", "login", checks, approving(), False, "c1").allowed is False


def test_item_done_allows_a_fresh_check_and_a_bound_review(policy):
    decision = evaluate_gate(policy, "item_done", "login", [fresh()], approving(), False, "c1")
    assert decision == GateDecision(allowed=True, reasons=())


@pytest.mark.parametrize(
    "review",
    [
        None,
        ReviewState("reject", "c1", "reviewer-1", REVIEWER_MODEL),
        ReviewState("Approve", "c1", "reviewer-1", REVIEWER_MODEL),
        ReviewState("approve", "", "reviewer-1", REVIEWER_MODEL),
        ReviewState("approve", "c1", "", REVIEWER_MODEL),
    ],
)
def test_review_must_be_a_named_approval(policy, review):
    decision = evaluate_gate(policy, "item_done", "login", [fresh()], review, False, "c1")
    assert decision.allowed is False and decision.reasons


def test_review_must_bind_the_candidate(policy):
    review = ReviewState("approve", "other", "reviewer-1", REVIEWER_MODEL)
    decision = evaluate_gate(
        policy, "merge", "login", [CheckState("unit", True, "fresh", "c1", False)], review, False, "c1"
    )
    assert decision.allowed is False
    assert any("other" in reason for reason in decision.reasons)


def test_a_check_bound_to_another_candidate_blocks(policy):
    checks = [CheckState("unit", True, "fresh", "old", False)]
    assert evaluate_gate(policy, "item_done", "login", checks, approving(), False, "c1").allowed is False


def test_a_check_without_a_commit_binding_does_not_block(policy):
    checks = [CheckState("human-review", True, "fresh", None, False)]
    assert evaluate_gate(policy, "item_done", "login", checks, approving(), False, "c1").allowed is True


@pytest.mark.parametrize("gate", ["not_a_gate", "", "ITEM_DONE", "scope"])
def test_unknown_gate_blocks(policy, gate):
    decision = evaluate_gate(policy, gate, "login", [fresh()], approving(), True, "c1")
    assert decision.allowed is False and decision.reasons


@pytest.mark.parametrize("candidate", [None, ""])
def test_a_missing_candidate_blocks(policy, candidate):
    decision = evaluate_gate(policy, "item_done", "login", [fresh()], approving(), False, candidate)
    assert decision.allowed is False and decision.reasons


def test_scope_gate_needs_a_fresh_passing_acceptance_check(policy):
    checks = [fresh("unit")]
    assert evaluate_gate(policy, "scope_done", "must-1", checks, approving(), False, "c1").allowed is False
    failed = [fresh("unit"), CheckState("accept", False, "fresh", "c1", True)]
    assert evaluate_gate(policy, "scope_done", "must-1", failed, approving(), False, "c1").allowed is False
    stale = [fresh("unit"), CheckState("accept", True, "stale", "c1", True)]
    assert evaluate_gate(policy, "scope_done", "must-1", stale, approving(), False, "c1").allowed is False
    passing = [fresh("unit"), fresh("accept", acceptance=True)]
    assert evaluate_gate(policy, "scope_done", "must-1", passing, approving(), False, "c1").allowed is True


def test_scope_gate_needs_a_declared_scope_target(policy):
    checks = [fresh("unit"), fresh("accept", acceptance=True)]
    decision = evaluate_gate(policy, "scope_done", "not-in-scope", checks, approving(), False, "c1")
    assert decision.allowed is False
    assert any("scope" in reason for reason in decision.reasons)


def test_release_requires_a_human(policy):
    checks = [fresh("unit"), fresh("accept", acceptance=True)]
    assert evaluate_gate(policy, "release", "login", checks, approving(), False, "c1").allowed is False
    assert evaluate_gate(policy, "release", "login", checks, approving(), True, "c1").allowed is True


def test_merge_requires_checks_and_review(policy):
    assert evaluate_gate(policy, "merge", "login", [], approving(), False, "c1").allowed is False
    assert evaluate_gate(policy, "merge", "login", [fresh()], None, False, "c1").allowed is False
    assert evaluate_gate(policy, "merge", "login", [fresh()], approving(), False, "c1").allowed is True


def test_item_done_does_not_require_acceptance(policy):
    assert evaluate_gate(policy, "item_done", "login", [fresh()], approving(), False, "c1").allowed is True


def test_a_bound_review_checks_separation_when_either_implementer_fact_is_known(policy):
    same_actor = ReviewState(
        "approve", "c1", "reviewer-1", REVIEWER_MODEL, implementer="reviewer-1"
    )
    decision = evaluate_gate(policy, "item_done", "login", [fresh()], same_actor, False, "c1")
    assert decision.allowed is False
    assert any("reviewer" in reason for reason in decision.reasons)

    model_only = ReviewState(
        "approve", "c1", "reviewer-1", REVIEWER_MODEL, implementer_model=REVIEWER_MODEL
    )
    assert (
        evaluate_gate(policy, "item_done", "login", [fresh()], model_only, False, "c1").allowed
        is False
    )


def test_separation_by_actor_holds_when_the_charter_does_not_require_another_model(policy):
    optional = replace(policy, reviewer_different_model=False)
    same_actor = ReviewState(
        "approve", "c1", "reviewer-1", REVIEWER_MODEL, implementer="reviewer-1"
    )
    assert (
        evaluate_gate(optional, "item_done", "login", [fresh()], same_actor, False, "c1").allowed
        is False
    )

    other = ReviewState("approve", "c1", "reviewer-1", REVIEWER_MODEL, implementer="implementer-1")
    assert (
        evaluate_gate(optional, "item_done", "login", [fresh()], other, False, "c1").allowed
        is True
    )


def test_blocked_decisions_always_explain_themselves(policy):
    decision = evaluate_gate(policy, "item_done", "login", [], None, False, None)
    assert decision.allowed is False
    assert len(decision.reasons) >= 3
    assert all(isinstance(reason, str) and reason for reason in decision.reasons)


def test_a_candidate_check_without_a_candidate_blocks(policy) -> None:
    unbound = CheckState("unit", True, "fresh", None, False, requires_candidate=True)
    decision = evaluate_gate(
        policy, "item_done", "login", [unbound], approving(), False, "c1"
    )
    assert decision.allowed is False
    assert any("not bound" in reason for reason in decision.reasons)


def test_a_non_candidate_check_may_omit_a_candidate(policy) -> None:
    evidence = CheckState("evidence", True, "fresh", None, False, requires_candidate=False)
    decision = evaluate_gate(
        policy, "item_done", "login", [evidence], approving(), False, "c1"
    )
    assert decision.allowed is True

def test_an_unreadable_reference_always_blocks() -> None:
    reasons = reference_reasons(
        (), (ReferenceState("ghost", readable=False, reasons=("does not exist",)),)
    )

    assert reasons == ("does not exist",)


def test_a_requirement_needs_a_matching_preset_in_an_allowed_state() -> None:
    requirement = ReferenceRequirement("requirement", ("approved",))
    missing = ReferenceState("ba", preset="ba-doc", status="approved")
    assert "no referenced" in reference_reasons((requirement,), (missing,))[0]

    wrong = ReferenceState("req", preset="requirement", status="draft")
    reasons = reference_reasons((requirement,), (wrong,))
    assert "not one of" in reasons[0]

    good = ReferenceState("req", preset="requirement", status="approved")
    assert reference_reasons((requirement,), (good,)) == ()


def test_every_matching_reference_must_satisfy_the_requirement() -> None:
    requirement = ReferenceRequirement("requirement", category="done")
    good = ReferenceState("ok", preset="requirement", status="approved", category="done")
    bad = ReferenceState("bad", preset="requirement", status="draft", category="active")

    reasons = reference_reasons((requirement,), (good, bad))

    assert len(reasons) == 1 and "'bad'" in reasons[0]
    assert reference_reasons((requirement,), (good,)) == ()


def test_categories_satisfy_requirements_independently_of_status() -> None:
    requirement = ReferenceRequirement("requirement", category="done")
    reference = ReferenceState("r", preset="requirement", status="closed", category="done")

    assert reference_reasons((requirement,), (reference,)) == ()


def human_only(policy):
    return replace(policy, gates={**policy.gates, "release": Gate(False, False, False, True)})


def test_gate_without_candidate_passes_human_only_rule(policy):
    decision = evaluate_gate(human_only(policy), "release", "login", [], None, True, None)
    assert decision == GateDecision(allowed=True, reasons=())


def test_gate_without_candidate_blocks_when_review_required(policy):
    decision = evaluate_gate(policy, "item_done", "login", [fresh()], approving(), False, None)
    assert decision.allowed is False
    assert "no candidate commit was supplied" in decision.reasons


def test_gate_without_candidate_blocks_cmd_check(policy):
    rule = Gate(True, False, False, False)
    lenient = replace(policy, gates={**policy.gates, "merge": rule})
    unbound = CheckState("unit", True, "fresh", None, False, requires_candidate=True)

    decision = evaluate_gate(lenient, "merge", "login", [unbound], None, False, None)

    assert decision.allowed is False
    assert "no candidate commit was supplied" in decision.reasons


def test_review_without_model_passes_when_rule_off(policy):
    optional = replace(policy, reviewer_different_model=False)
    review = ReviewState("approve", "c1", "reviewer-1", None, implementer="implementer-1")

    decision = evaluate_gate(optional, "item_done", "login", [fresh()], review, False, "c1")

    assert decision.allowed is True


def test_review_without_model_blocks_when_rule_on(policy):
    required = replace(policy, reviewer_different_model=True)
    review = ReviewState("approve", "c1", "reviewer-1", None, implementer="implementer-1")

    decision = evaluate_gate(required, "item_done", "login", [fresh()], review, False, "c1")

    assert decision.allowed is False
    assert any("candidate and the review" in reason for reason in decision.reasons)
    bare = ReviewState("approve", "c1", "reviewer-1", None)
    again = evaluate_gate(required, "item_done", "login", [fresh()], bare, False, "c1")
    assert again.allowed is False and again.reasons


def test_result_required_even_with_all_charter_flags_false(policy) -> None:
    disabled = replace(
        policy, gates={**policy.gates, "item_done": Gate(False, False, False, False)}
    )
    decision = evaluate_gate(
        disabled,
        "item_done",
        "login",
        [],
        None,
        True,
        None,
        result_required=True,
        result=None,
    )
    assert decision.allowed is False
    assert any("result" in reason for reason in decision.reasons)

    incomplete = ResultState(
        record="01JRES00000000000000000001",
        body_hash="a" * 64,
        current=True,
        completed=False,
        reasons=("newest result outcome is 'partial', not 'completed'",),
    )
    partial_decision = evaluate_gate(
        disabled,
        "item_done",
        "login",
        [],
        None,
        True,
        None,
        result_required=True,
        result=incomplete,
    )
    assert partial_decision.allowed is False
    assert any("partial" in reason or "completed" in reason for reason in partial_decision.reasons)

    completed = ResultState(
        record="01JRES00000000000000000001",
        body_hash="a" * 64,
        current=True,
        completed=True,
        reasons=(),
    )
    ok = evaluate_gate(
        disabled,
        "item_done",
        "login",
        [],
        None,
        True,
        None,
        result_required=True,
        result=completed,
    )
    assert ok == GateDecision(allowed=True, reasons=())


def test_completed_result_does_not_bypass_checks_acceptance_review_or_human(policy) -> None:
    completed = ResultState(
        record="01JRES00000000000000000001",
        body_hash="a" * 64,
        current=True,
        completed=True,
        reasons=(),
    )
    # Checks, review, acceptance, human all remain independent
    decision = evaluate_gate(
        policy,
        "release",
        "login",
        [],
        None,
        False,
        None,
        result_required=True,
        result=completed,
    )
    assert decision.allowed is False
    assert any("checks" in r for r in decision.reasons)
    assert any("acceptance" in r for r in decision.reasons)
    assert any("review" in r for r in decision.reasons)
    assert any("human" in r for r in decision.reasons)


def test_commitless_result_backed_review_passes_and_mismatches_block(policy) -> None:
    completed = ResultState(
        record="01JRES00000000000000000001",
        body_hash="a" * 64,
        current=True,
        completed=True,
        reasons=(),
    )
    review_only_policy = replace(
        policy,
        gates={**policy.gates, "item_done": Gate(False, False, True, False)},
        reviewer_different_model=False,
    )
    good_review = ReviewState(
        "approve",
        None,
        "reviewer-1",
        None,
        implementer="implementer-1",
        result_record="01JRES00000000000000000001",
        result_body_hash="a" * 64,
        current=True,
    )
    assert (
        evaluate_gate(
            review_only_policy,
            "item_done",
            "login",
            [],
            good_review,
            False,
            None,
            result_required=True,
            result=completed,
        ).allowed
        is True
    )

    wrong_result = replace(good_review, result_record="01JRES00000000000000000002")
    assert (
        evaluate_gate(
            review_only_policy,
            "item_done",
            "login",
            [],
            wrong_result,
            False,
            None,
            result_required=True,
            result=completed,
        ).allowed
        is False
    )

    wrong_hash = replace(good_review, result_body_hash="b" * 64)
    assert (
        evaluate_gate(
            review_only_policy,
            "item_done",
            "login",
            [],
            wrong_hash,
            False,
            None,
            result_required=True,
            result=completed,
        ).allowed
        is False
    )

    non_current = replace(good_review, current=False, reasons=("review body altered",))
    blocked = evaluate_gate(
        review_only_policy,
        "item_done",
        "login",
        [],
        non_current,
        False,
        None,
        result_required=True,
        result=completed,
    )
    assert blocked.allowed is False
    assert any("altered" in r for r in blocked.reasons)


def test_commitless_contract_review_missing_or_reject_does_not_claim_no_candidate_commit(
    policy,
) -> None:
    completed = ResultState(
        record="01JRES00000000000000000001",
        body_hash="a" * 64,
        current=True,
        completed=True,
        reasons=(),
    )
    review_only_policy = replace(
        policy,
        gates={**policy.gates, "item_done": Gate(False, False, True, False)},
        reviewer_different_model=False,
    )
    missing_review = evaluate_gate(
        review_only_policy,
        "item_done",
        "login",
        [],
        None,
        False,
        None,
        result_required=True,
        result=completed,
    )
    assert missing_review.allowed is False
    assert "no candidate commit was supplied" not in missing_review.reasons
    assert any("review" in r for r in missing_review.reasons)

    commitless_reject = ReviewState(
        "reject",
        None,
        "reviewer-1",
        None,
        implementer="implementer-1",
        result_record="01JRES00000000000000000001",
        result_body_hash="a" * 64,
        current=True,
    )
    rejected = evaluate_gate(
        review_only_policy,
        "item_done",
        "login",
        [],
        commitless_reject,
        False,
        None,
        result_required=True,
        result=completed,
    )
    assert rejected.allowed is False
    assert "no candidate commit was supplied" not in rejected.reasons

