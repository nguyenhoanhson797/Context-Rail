"""Adapter targets and capabilities come from one fail-closed registry."""

from __future__ import annotations

import pytest

from context_rail.store import adapters
from context_rail.store.location import PathEscape


def test_every_registered_target_declares_known_capabilities() -> None:
    assert adapters.HARNESSES == tuple(target.name for target in adapters.TARGETS)
    assert len(adapters.HARNESSES) == len(set(adapters.HARNESSES))
    for target in adapters.TARGETS:
        assert target.capabilities
        assert set(target.capabilities) <= set(adapters.CAPABILITIES)
    assert {"instructions", "skills", "delegation", "hooks"} == set(adapters.CAPABILITIES)
    builders = [
        target.name for target in adapters.TARGETS if "delegation" in target.capabilities
    ]
    assert len(builders) >= 2


def test_unknown_target_or_capability_is_refused() -> None:
    with pytest.raises(PathEscape):
        adapters.target_capabilities("unknown-target")
    with pytest.raises(PathEscape):
        adapters.descriptors(["unknown-target"])
    with pytest.raises(PathEscape):
        adapters.require_capability("claude", "telepathy")
    with pytest.raises(adapters.CapabilityUnsupported):
        adapters.require_capability("agents", "delegation")
    with pytest.raises(adapters.CapabilityUnsupported):
        adapters.require_capability("agents", "hooks")
    assert adapters.require_capability("claude", "delegation") is None


def test_a_tampered_registry_entry_with_an_unknown_capability_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tampered = adapters.AdapterTarget(
        name="tampered",
        capabilities=("instructions", "telepathy"),
        instruction_kind="agents",
    )
    monkeypatch.setitem(adapters._TARGETS_BY_NAME, "tampered", tampered)

    with pytest.raises(PathEscape):
        adapters.target_capabilities("tampered")
    with pytest.raises(PathEscape):
        adapters.descriptors(["tampered"])
