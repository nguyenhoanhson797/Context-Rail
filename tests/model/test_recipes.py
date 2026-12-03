"""The version 3 recipe catalog: fixed step kinds, ordered, fail closed."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
from helpers import write_pack

from context_rail.model.errors import ModelError
from context_rail.model.pack import Pack, load_pack

_DELETE = object()

_RECIPE: dict[str, Any] = {
    "name": "recipes",
    "version": 3,
    "statuses": {
        "todo": "not_started",
        "doing": "active",
        "blocked": "blocked",
        "done": "done",
        "dropped": "dropped",
    },
    "initial": "todo",
    "transitions": {
        "todo": ["doing", "dropped"],
        "doing": ["blocked", "done", "dropped"],
        "blocked": ["doing", "dropped"],
        "done": [],
        "dropped": [],
    },
    "workflows": {
        "loop": {
            "initial": "todo",
            "transitions": {
                "todo": ["doing", "dropped"],
                "doing": ["blocked", "done", "dropped"],
                "blocked": ["doing", "dropped"],
                "done": [],
                "dropped": [],
            },
        }
    },
    "presets": {
        "goal": {"primitive": "item", "container": True},
        "task": {"primitive": "item", "container": False},
        "batch": {
            "primitive": "loop",
            "workflow": "loop",
            "template": "templates/item.md",
        },
        "plan-note": {"primitive": "note"},
        "note": {"primitive": "note"},
        "charter": {"primitive": "policy"},
        "vision": {"primitive": "note"},
        "wont": {"primitive": "note"},
        "skill": {"primitive": "note"},
        "scope": {"primitive": "item", "container": True},
        "decision": {"primitive": "record"},
        "cto": {"primitive": "actor"},
        "profile": {"primitive": "actor"},
    },
    "policy": {"stuck_hours": 24},
    "operating": {
        "version": 3,
        "unit": "task",
        "hierarchy": [{"preset": "goal"}],
        "queue": {"presets": ["task"]},
        "progress": {
            "group": "goal",
            "of": ["task"],
            "complete": {"category": "done"},
        },
        "recipes": {
            "simple": [
                {"kind": "plan", "preset": "plan-note"},
                {"kind": "work"},
                {"kind": "review"},
            ]
        },
    },
}


def _load(tmp_path: Path, *mutations: tuple[str, object]) -> Pack:
    document = copy.deepcopy(_RECIPE)
    for path, value in mutations:
        keys = path.split(".")
        target: Any = document
        for key in keys[:-1]:
            target = target[int(key)] if isinstance(target, list) else target[key]
        if value is _DELETE:
            del target[keys[-1]]
        else:
            target[keys[-1]] = value
    write_pack(tmp_path, "recipes", document)
    return load_pack("recipes", tmp_path)


def _refused(
    tmp_path: Path, mutations: tuple[tuple[str, object], ...], needle: str
) -> None:
    with pytest.raises(ModelError) as caught:
        _load(tmp_path, *mutations)
    assert caught.value.code == "VALIDATION_FAILED"
    assert needle in caught.value.message


def test_a_version_three_catalog_compiles(tmp_path: Path) -> None:
    pack = _load(
        tmp_path,
        (
            "operating.recipes",
            {
                "simple": [
                    {"kind": "plan", "preset": "plan-note"},
                    {"kind": "work"},
                    {"kind": "review"},
                ],
                "test-strict": [
                    {"kind": "plan", "preset": "plan-note"},
                    {"kind": "test_plan", "select": "code_touch"},
                    {"kind": "work"},
                    {"kind": "review"},
                ],
                "ui": [
                    {"kind": "human", "name": "wireframe"},
                    {"kind": "work"},
                    {"kind": "gate", "gate": "item_done"},
                    {"kind": "human", "name": "final review"},
                ],
            },
        ),
    )

    assert pack.operating is not None
    simple = pack.operating.recipes["simple"]
    assert [step.kind for step in simple.steps] == ["plan", "work", "review"]
    assert [step.target for step in simple.steps] == ["loop", "task", "task"]
    assert simple.work_index == 1
    assert simple.steps[0].preset == "plan-note"
    strict = pack.operating.recipes["test-strict"]
    assert strict.steps[1].select == "code_touch"
    assert pack.operating.recipes["ui"].steps[0].name == "wireframe"
    assert pack.operating.recipes["ui"].steps[2].gate == "item_done"


@pytest.mark.parametrize(
    ("steps", "needle"),
    [
        ([], "empty"),
        ([{"kind": "plan"}], "missing preset"),
        ([{"kind": "plan", "preset": "ghost"}, {"kind": "work"}], "unknown preset"),
        ([{"kind": "plan", "preset": "cto"}, {"kind": "work"}], "note preset"),
        (
            [{"kind": "test_plan", "select": "code_touch"}],
            "exactly one work",
        ),
        ([{"kind": "work"}, {"kind": "work"}], "exactly one work"),
        (
            [
                {"kind": "plan", "preset": "plan-note"},
                {"kind": "plan", "preset": "plan-note"},
                {"kind": "work"},
            ],
            "more than one plan",
        ),
        (
            [
                {"kind": "test_plan", "select": "all"},
                {"kind": "test_plan", "select": "all"},
                {"kind": "work"},
            ],
            "more than one test_plan",
        ),
        (
            [{"kind": "work"}, {"kind": "plan", "preset": "plan-note"}],
            "before work",
        ),
        (
            [{"kind": "work"}, {"kind": "test_plan", "select": "all"}],
            "before work",
        ),
        ([{"kind": "review"}, {"kind": "work"}], "after work"),
        ([{"kind": "wish"}, {"kind": "work"}], "unknown step kind"),
        ([{"kind": "work", "preset": "plan-note"}], "not valid for a work step"),
        (
            [{"kind": "test_plan", "select": "named"}],
            "missing checks",
        ),
        (
            [{"kind": "test_plan", "select": "all", "checks": ["a"]}],
            "only valid",
        ),
        (
            [{"kind": "test_plan", "select": "wish"}, {"kind": "work"}],
            "select must be",
        ),
        ([{"kind": "human"}, {"kind": "work"}], "missing name"),
        ([{"kind": "gate"}, {"kind": "work"}], "missing gate"),
        ([{"kind": "gate", "gate": "Not A Gate"}, {"kind": "work"}], "unknown gate"),
    ],
)
def test_a_bad_recipe_is_refused(
    tmp_path: Path, steps: list[dict[str, Any]], needle: str
) -> None:
    _refused(tmp_path, (("operating.recipes", {"bad": steps}),), needle)


def test_a_named_test_plan_lists_its_checks(tmp_path: Path) -> None:
    pack = _load(
        tmp_path,
        (
            "operating.recipes",
            {
                "named": [
                    {"kind": "test_plan", "select": "named", "checks": ["unit", "smoke"]},
                    {"kind": "work"},
                ]
            },
        ),
    )

    assert pack.operating is not None
    assert pack.operating.recipes["named"].steps[0].checks == ("unit", "smoke")


def test_a_version_two_pack_may_not_declare_recipes(tmp_path: Path) -> None:
    _refused(
        tmp_path,
        (("version", 2),),
        "pack version 3",
    )


def test_operating_version_two_may_not_declare_recipes(tmp_path: Path) -> None:
    _refused(
        tmp_path,
        (("operating.version", 2),),
        "operating version 3",
    )


def test_a_version_three_unit_may_not_be_a_container(tmp_path: Path) -> None:
    _refused(tmp_path, (("operating.unit", "goal"),), "container")


def test_an_executable_leaf_may_not_start_in_an_active_state(
    tmp_path: Path,
) -> None:
    _refused(
        tmp_path,
        (("initial", "doing"),),
        "starts in active",
    )
