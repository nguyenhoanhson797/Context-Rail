"""Shared workspace helpers: effective skills and read-only task context."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from context_rail.context.role_brief import effective_skill_pins
from context_rail.core.result import is_ok
from context_rail.gateway.gateway import Context, invoke
from context_rail.gateway.handlers.common import effective_skill_pins_for
from context_rail.gateway.handlers.workspace import (
    TASK_CONTEXT_CHARS,
    task_context_view,
)
from context_rail.gateway.identity import Identity
from context_rail.model.manifest import load_manifest
from context_rail.model.pack import load_pack
from context_rail.store.write import WriteRefused
from helpers import as_human, edit_roles


def _context(store: Path) -> Context:
    manifest = load_manifest(store)
    context = Context(
        store=store,
        manifest=manifest,
        pack=load_pack(manifest.pack, store),
        actor="human",
    )
    context.identity = Identity(kind="human", name="human")
    return context


def _add_skill(store: Path, name: str) -> None:
    with as_human():
        added = invoke(
            "add",
            {
                "preset": "skill",
                "title": name,
                "set": ["version=1", f"description={name} description"],
            },
            store=store,
        )
    assert is_ok(added), added


def test_effective_skill_pins_orders_profile_pins_dedupes_then_role_skills(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    _add_skill(store, "lean")
    _add_skill(store, "extra")
    edit_roles(
        store,
        lambda roles: roles["implementer"].update(
            {"skills": ["lean-testing", "lean", "extra", "lean"]}
        ),
    )

    pins = effective_skill_pins(_context(store), "implementer", "implementer")

    assert [(pin.name, pin.declared, pin.slug) for pin in pins] == [
        (
            "lean-testing",
            "workspace/profiles/implementer/skills/lean-testing.md",
            None,
        ),
        ("lean", None, "lean"),
        ("extra", None, "extra"),
    ]


def test_effective_skill_pins_refuses_a_missing_skill(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    context = _context(store)
    missing_pin = store / "workspace/profiles/implementer/skills/lean-testing.md"
    missing_pin.unlink()
    with pytest.raises(WriteRefused) as pin_error:
        effective_skill_pins_for(context, "implementer", "implementer")
    assert pin_error.value.code == "VALIDATION_FAILED"
    assert "lean-testing" in pin_error.value.message

    _add_skill(store, "lean")
    edit_roles(store, lambda roles: roles["implementer"].update({"skills": ["ghost"]}))
    with pytest.raises(WriteRefused) as role_error:
        effective_skill_pins_for(_context(store), "implementer", None)
    assert role_error.value.code == "VALIDATION_FAILED"
    assert "ghost" in role_error.value.message


def test_task_context_view_reads_without_writing_and_clips_to_bound(
    role_store: SimpleNamespace,
) -> None:
    store = role_store.store
    task = role_store.o1
    with as_human():
        brief = invoke(
            "task brief",
            {"item": task, "text": "Deliver login in small steps."},
            store=store,
        )
    assert is_ok(brief), brief
    context = _context(store)
    before = {
        path.relative_to(store).as_posix(): path.read_bytes()
        for path in store.rglob("*")
        if path.is_file() and ".rail-local" not in path.relative_to(store).parts
    }

    view = task_context_view(context, task)

    assert view["path"] == f"tasks/{task}/CONTEXT.md"
    assert view["truncated"] is False
    assert "Deliver login in small steps." in view["text"]
    assert f"rail task {task}" in view["text"]
    assert not (store / view["path"]).exists()
    after = {
        path.relative_to(store).as_posix(): path.read_bytes()
        for path in store.rglob("*")
        if path.is_file() and ".rail-local" not in path.relative_to(store).parts
    }
    assert after == before

    with as_human():
        updated = invoke(
            "task brief",
            {"item": task, "text": "word " * 1600},
            store=store,
        )
    assert is_ok(updated), updated
    clipped = task_context_view(context, task)
    assert clipped["truncated"] is True
    assert len(clipped["text"]) <= TASK_CONTEXT_CHARS
    assert clipped["text"].endswith("…")
    tiny = task_context_view(context, task, limit=40)
    assert len(tiny["text"]) <= 40
    assert tiny["truncated"] is True
    assert not (store / clipped["path"]).exists()
