"""Queue resolution: presets, eligibility, focus priority and stable order."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from context_rail.context.operating import OperatingError, resolve_queue
from context_rail.core.result import is_ok
from context_rail.gateway.gateway import Context, invoke
from context_rail.model.compiler import load_project
from context_rail.model.manifest import load_manifest
from context_rail.model.operating import QueuePolicy
from context_rail.model.pack import load_pack
from helpers import approve_store, init_store


def _context(store: Path, pack: str, actor: str = "cto") -> Context:
    return Context(
        store=store,
        manifest=load_manifest(store),
        pack=load_pack(pack, store),
        actor=actor,
    )


def _slugs(view: object) -> list[str]:
    return [item.slug for item in view.items]


def test_the_scrum_queue_is_focus_first_and_stable(
    operating_scrum_store: SimpleNamespace,
) -> None:
    ctx = _context(operating_scrum_store.store, "scrum")
    model = operating_scrum_store.model

    first = resolve_queue(ctx, model, "cto")
    second = resolve_queue(ctx, model, "cto")

    assert _slugs(first) == _slugs(second)
    assert set(_slugs(first)) == {
        operating_scrum_store.story,
        operating_scrum_store.task,
        operating_scrum_store.bug,
    }
    assert first.items[0].focus is True
    assert first.scope == "focus"
    assert first.focus.focus is not None
    assert first.focus.focus.slug == operating_scrum_store.sprint


def test_focus_only_filters_to_the_focus_descendants(
    operating_scrum_store: SimpleNamespace,
) -> None:
    ctx = _context(operating_scrum_store.store, "scrum")

    view = resolve_queue(
        ctx, operating_scrum_store.model, "cto", focus_only=True
    )

    assert set(_slugs(view)) == {
        operating_scrum_store.story,
        operating_scrum_store.task,
    }


def test_all_items_bypasses_the_queue_presets(
    operating_scrum_store: SimpleNamespace,
) -> None:
    ctx = _context(operating_scrum_store.store, "scrum")

    view = resolve_queue(
        ctx, operating_scrum_store.model, "cto", all=True
    )

    assert view.scope == "all"
    assert operating_scrum_store.sprint in _slugs(view)


def test_each_pack_returns_its_own_queue(
    operating_video_store: SimpleNamespace,
    operating_waterfall_store: SimpleNamespace,
) -> None:
    scrum = resolve_queue(
        _context(operating_video_store.store, "scrum"),
        operating_video_store.model,
        "cto",
    )
    waterfall = resolve_queue(
        _context(operating_waterfall_store.store, "waterfall"),
        operating_waterfall_store.model,
        "cto",
    )

    assert set(_slugs(scrum)) == {
        operating_video_store.shot,
        operating_video_store.second_shot,
    }
    assert set(_slugs(waterfall)) == {
        operating_waterfall_store.deliverable,
        operating_waterfall_store.other_deliverable,
    }


def test_require_action_omits_an_item_with_no_actor_action(
    operating_waterfall_store: SimpleNamespace,
) -> None:
    model = operating_waterfall_store.model
    policy = replace(
        model.operating.queue,
        presets=("deliverable", "phase"),
        require="action",
    )
    model = replace(model, operating=replace(model.operating, queue=policy))
    ctx = _context(operating_waterfall_store.store, "waterfall")

    view = resolve_queue(ctx, model, "cto")

    assert operating_waterfall_store.next_phase in _slugs(view)
    assert operating_waterfall_store.deliverable not in _slugs(view)
    assert view.omitted >= 1


def test_an_empty_project_has_an_empty_queue(tmp_path: Path) -> None:
    store = init_store(tmp_path / "empty", "scrum")
    ctx = _context(store, "scrum")
    from context_rail.model.compiler import load_project

    view = resolve_queue(ctx, load_project("scrum", store), "cto")

    assert view.items == ()
    assert view.scope == "project"
    assert view.focus.state == "none"


def test_an_ambiguous_focus_refuses_the_queue(
    operating_scrum_store: SimpleNamespace,
) -> None:
    from context_rail.core.result import is_ok
    from context_rail.gateway.gateway import invoke

    store = operating_scrum_store.store
    added = invoke(
        "add", {"preset": "sprint", "title": "Sprint two"}, store=store, actor="cto"
    )
    assert is_ok(added), added
    slug = added["value"]["slug"]
    etag = invoke("show", {"slug": slug}, store=store, actor="cto")["value"]["doc"]["etag"]
    moved = invoke(
        "move", {"slug": slug, "status": "doing", "expect": etag}, store=store, actor="cto"
    )
    assert is_ok(moved), moved
    ctx = _context(store, "scrum")

    with pytest.raises(OperatingError) as caught:
        resolve_queue(ctx, operating_scrum_store.model, "cto")

    assert caught.value.code == "AMBIGUOUS_FOCUS"


def test_focus_only_without_a_focus_returns_nothing(
    operating_waterfall_store: SimpleNamespace,
) -> None:
    model = operating_waterfall_store.model
    focus = replace(model.operating.focus, resolve="none")
    model = replace(model, operating=replace(model.operating, focus=focus))
    ctx = _context(operating_waterfall_store.store, "waterfall")

    view = resolve_queue(ctx, model, "cto", focus_only=True)

    assert view.items == ()
    assert view.focus.state == "none"


def test_queue_order_is_total_across_mapping_order(
    operating_video_store: SimpleNamespace,
) -> None:
    ctx = _context(operating_video_store.store, "scrum")

    first = resolve_queue(ctx, operating_video_store.model, "cto")
    reordered = replace(
        operating_video_store.model.operating,
        queue=QueuePolicy(
            presets=tuple(reversed(operating_video_store.model.operating.queue.presets))
        ),
    )
    second = resolve_queue(
        ctx,
        replace(operating_video_store.model, operating=reordered),
        "cto",
    )

    assert _slugs(first) == _slugs(second)


def _sprint_focus(store: Path) -> str:
    approve_store(store)
    added = invoke(
        "add", {"preset": "sprint", "title": "Sprint 1"}, store=store, actor="cto"
    )
    assert is_ok(added), added
    sprint = added["value"]["slug"]
    shown = invoke("show", {"slug": sprint}, store=store, actor="cto")
    moved = invoke(
        "move",
        {"slug": sprint, "status": "doing", "expect": shown["value"]["doc"]["etag"]},
        store=store,
        actor="cto",
    )
    assert is_ok(moved), moved
    return sprint


def _task(store: Path, title: str, sprint: str) -> str:
    added = invoke(
        "add",
        {"preset": "task", "title": title, "rel": [f"part_of={sprint}"]},
        store=store,
        actor="cto",
    )
    assert is_ok(added), added
    return added["value"]["slug"]


def _depends(store: Path, source: str, target: str) -> None:
    shown = invoke("show", {"slug": source}, store=store, actor="cto")
    linked = invoke(
        "link",
        {
            "src": source,
            "rel": "depends_on",
            "dst": target,
            "expect": shown["value"]["doc"]["etag"],
        },
        store=store,
        actor="cto",
    )
    assert is_ok(linked), linked


def test_queue_excludes_open_dependencies_and_reports_them(tmp_path: Path) -> None:
    store = init_store(tmp_path)
    sprint = _sprint_focus(store)
    _task(store, "Blocker task", sprint)
    _task(store, "Blocked task", sprint)
    _depends(store, "blocked-task", "blocker-task")
    ctx = _context(store, "scrum")

    view = resolve_queue(ctx, load_project("scrum", store), "cto")

    assert _slugs(view) == ["blocker-task"]
    assert view.blocked == {"blocked-task": "depends_on:blocker-task"}


def test_queue_excludes_dependency_cycles_and_reports_them(tmp_path: Path) -> None:
    store = init_store(tmp_path)
    sprint = _sprint_focus(store)
    _task(store, "One task", sprint)
    _task(store, "Two task", sprint)
    _depends(store, "one-task", "two-task")
    _depends(store, "two-task", "one-task")
    ctx = _context(store, "scrum")

    view = resolve_queue(ctx, load_project("scrum", store), "cto")

    assert _slugs(view) == []
    assert view.blocked == {"one-task": "cycle", "two-task": "cycle"}


def test_a_finished_dependency_does_not_block_the_queue(tmp_path: Path) -> None:
    store = init_store(tmp_path)
    sprint = _sprint_focus(store)
    _task(store, "Blocker task", sprint)
    _task(store, "Blocked task", sprint)
    _depends(store, "blocked-task", "blocker-task")
    path = store / "items" / "task" / "blocker-task.md"
    path.write_text(
        path.read_text(encoding="utf-8").replace("status: todo", "status: done"),
        encoding="utf-8",
        newline="\n",
    )
    ctx = _context(store, "scrum")

    view = resolve_queue(ctx, load_project("scrum", store), "cto")

    assert _slugs(view) == ["blocked-task"]
    assert view.blocked == {}


def test_a_dependency_outside_the_queue_presets_still_blocks(tmp_path: Path) -> None:
    store = init_store(tmp_path)
    sprint = _sprint_focus(store)
    _task(store, "Blocked task", sprint)
    risk = invoke(
        "add", {"preset": "risk", "title": "Risk item"}, store=store, actor="cto"
    )
    assert is_ok(risk), risk
    _depends(store, "blocked-task", risk["value"]["slug"])
    ctx = _context(store, "scrum")

    view = resolve_queue(ctx, load_project("scrum", store), "cto")

    assert _slugs(view) == []
    assert view.blocked == {"blocked-task": "depends_on:risk-item"}
