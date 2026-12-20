from __future__ import annotations

from context_rail.kernel.packs import parse_map_entries, plan_status_map
from context_rail.model.pack import load_pack
from helpers import init_store


def _packs(tmp_path):
    store = init_store(tmp_path)
    return {
        name: load_pack(name, store)
        for name in ("scrum", "waterfall")
    }


def test_same_name_and_unique_target_map_automatically(tmp_path) -> None:
    packs = _packs(tmp_path)
    used = frozenset({"ready", "blocked", "done", "dropped"})
    result = plan_status_map(packs["scrum"], packs["waterfall"], used, {})
    assert result.problems == ()
    assert result.mapping == {
        "ready": "planned",
        "blocked": "blocked",
        "done": "done",
        "dropped": "dropped",
    }


def test_a_same_name_status_is_kept_even_when_the_category_has_others(tmp_path) -> None:
    packs = _packs(tmp_path)
    result = plan_status_map(
        packs["scrum"], packs["scrum"], frozenset({"doing", "review"}), {}
    )
    assert result.problems == ()
    assert result.mapping == {"doing": "doing", "review": "review"}


def test_ambiguous_category_needs_an_explicit_map(tmp_path) -> None:
    packs = _packs(tmp_path)
    scrum_to_waterfall = plan_status_map(
        packs["scrum"], packs["waterfall"], frozenset({"doing"}), {}
    )
    assert scrum_to_waterfall.problems == (("ambiguous", "doing"),)
    explicit = plan_status_map(
        packs["scrum"],
        packs["waterfall"],
        frozenset({"doing"}),
        {"doing": "building"},
    )
    assert explicit.problems == () and explicit.mapping == {"doing": "building"}


def test_cross_category_and_unknown_maps_refuse(tmp_path) -> None:
    packs = _packs(tmp_path)
    cross = plan_status_map(
        packs["scrum"], packs["waterfall"], frozenset({"doing"}), {"doing": "done"}
    )
    assert ("cross_category", "doing") in cross.problems
    unknown_target = plan_status_map(
        packs["scrum"], packs["waterfall"], frozenset({"doing"}), {"doing": "nosuch"}
    )
    assert ("unknown_target", "doing") in unknown_target.problems
    unknown_source = plan_status_map(
        packs["scrum"],
        packs["waterfall"],
        frozenset({"doing"}),
        {"zzz": "building"},
    )
    assert ("unknown_source", "zzz") in unknown_source.problems


def test_duplicate_map_sources_are_reported() -> None:
    mapping, duplicates = parse_map_entries(["building=doing", "building=review"])
    assert duplicates == ("building",)
    assert mapping == {"building": "doing"}
