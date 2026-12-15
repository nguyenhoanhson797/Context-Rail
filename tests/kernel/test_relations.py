"""Typed relation endpoints and reachability."""

from __future__ import annotations

import pytest

from context_rail.kernel.relations import endpoint_problem, reachable


@pytest.mark.parametrize(
    ("relation", "source", "target"),
    [
        ("part_of", "item", "item"),
        ("depends_on", "item", "item"),
        ("verifies", "check", "item"),
        ("owned_by", "item", "actor"),
        ("owned_by", "loop", "actor"),
        ("runs_in", "item", "loop"),
        ("references", "item", "item"),
        ("references", "loop", "item"),
    ],
)
def test_valid_typed_edges(relation: str, source: str, target: str) -> None:
    assert endpoint_problem(relation, source, target) is None


@pytest.mark.parametrize(
    ("relation", "source", "target"),
    [
        ("part_of", "note", "item"),
        ("part_of", "item", "note"),
        ("depends_on", "item", "check"),
        ("verifies", "item", "item"),
        ("verifies", "check", "note"),
        ("owned_by", "item", "item"),
        ("owned_by", "note", "actor"),
        ("owned_by", "loop", "item"),
        ("runs_in", "loop", "loop"),
        ("runs_in", "item", "item"),
        ("runs_in", "note", "loop"),
        ("runs_in", "loop", "actor"),
        ("references", "note", "item"),
        ("references", "item", "note"),
        ("references", "item", "loop"),
        ("references", "loop", "loop"),
    ],
)
def test_wrong_endpoints_are_refused(relation: str, source: str, target: str) -> None:
    assert endpoint_problem(relation, source, target)


def test_runs_in_refuses_a_container_source() -> None:
    problem = endpoint_problem(
        "runs_in", "item", "loop", source_container=True
    )

    assert problem is not None and "container" in problem


@pytest.mark.parametrize("relation", ["about", "because_of", "supersedes", "resolves"])
def test_permissive_relations_accept_any_pair(relation: str) -> None:
    assert endpoint_problem(relation, "note", "actor") is None


def test_a_self_edge_is_refused_for_a_typed_relation() -> None:
    assert endpoint_problem(
        "part_of", "item", "item", source_slug="a", target_slug="a"
    )


def test_reachable_walks_only_the_given_edges() -> None:
    edges = {"a": ["b"], "b": ["c"], "c": []}

    assert reachable(edges, "a", "c")
    assert not reachable(edges, "c", "a")
    assert reachable({"a": ["a"]}, "a", "a")
