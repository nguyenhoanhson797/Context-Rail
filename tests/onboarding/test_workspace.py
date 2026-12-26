"""The workspace stage seeds pack profiles and skills without overwriting."""

from __future__ import annotations

from pathlib import Path

import pytest

from context_rail.gateway.gateway import Context
from context_rail.gateway.handlers import onboarding
from context_rail.gateway.handlers.init import skeleton
from context_rail.gateway.handlers.onboarding import agent_ops
from context_rail.gateway.handlers.onboarding_pipeline import workspace_seed
from context_rail.model.manifest import load_manifest
from context_rail.model.pack import load_pack
from context_rail.store.write import WriteRefused


def _context(store: Path) -> Context:
    manifest = load_manifest(store)
    return Context(
        store=store,
        manifest=manifest,
        pack=load_pack(manifest.pack, store),
        actor="human",
    )


def _args(tmp_path: Path) -> dict[str, object]:
    return {
        "dir": str(tmp_path),
        "root": "context-rail",
        "pack": "scrum",
        "key": None,
    }


def test_workspace_seed_writes_profiles_and_skills(tmp_path: Path) -> None:
    skeleton(None, _args(tmp_path), "human", allow_existing=True)
    store = tmp_path / "context-rail"
    context = _context(store)
    try:
        result = workspace_seed(context)
    finally:
        context.close()

    assert result["state"] == "written"
    assert "workspace/profiles/implementer/profile.md" in result["written"]
    assert "workspace/profiles/reviewer/profile.md" in result["written"]
    assert "workspace/skills/rail-coordinate.md" in result["written"]
    assert not (store / "workspace" / "cto" / "profile.md").exists()
    assert (store / "workspace" / "profiles" / "implementer" / "profile.md").is_file()
    assert (store / "workspace" / "skills" / "rail-coordinate.md").is_file()
    assert (
        store / "workspace" / "profiles" / "implementer" / "skills" / "lean-testing.md"
    ).is_file()


def test_workspace_seed_is_absent_only(tmp_path: Path) -> None:
    skeleton(None, _args(tmp_path), "human", allow_existing=True)
    store = tmp_path / "context-rail"
    context = _context(store)
    try:
        workspace_seed(context)
        path = store / "workspace" / "profiles" / "implementer" / "profile.md"
        edited = path.read_bytes() + b"\nlocal edit\n"
        path.write_bytes(edited)

        again = workspace_seed(context)
    finally:
        context.close()

    assert again["state"] == "unchanged"
    assert path.read_bytes() == edited


def test_workspace_seed_returns_unchanged_when_complete(tmp_path: Path) -> None:
    skeleton(None, _args(tmp_path), "human", allow_existing=True)
    store = tmp_path / "context-rail"
    context = _context(store)
    try:
        workspace_seed(context)
        result = workspace_seed(context)
    finally:
        context.close()

    assert result == {"state": "unchanged", "written": []}


def test_an_unresolvable_pin_is_refused_at_seeding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    skeleton(None, _args(tmp_path), "human", allow_existing=True)
    store = tmp_path / "context-rail"
    manifest = load_manifest(store)
    monkeypatch.setattr(onboarding, "load_skill_sources", lambda pack: {})

    pattern = (
        r"the packaged implementer profile pins "
        r"workspace/profiles/implementer/skills/[a-z-]+\.md, "
        r"but no pack or engine skill is named [a-z-]+"
    )
    with pytest.raises(WriteRefused, match=pattern) as refused:
        agent_ops(store, manifest, "scrum")

    assert refused.value.code == "INTEGRATION_FAILURE"
