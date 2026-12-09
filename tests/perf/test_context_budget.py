"""Derived context on code keeps the brief, ``why`` and the map inside their budgets."""

from __future__ import annotations

import pytest
from helpers import median_ms
from perf.gen import add_anchored_rules, add_code_context, large_snapshot, make_store
from perf.test_codegraph_budget import CODE_TARGET_MS
from perf.test_cto_budgets import LARGE_WARM_READ_MS

from context_rail.context import surface
from context_rail.gateway.gateway import Context, invoke
from context_rail.model.manifest import load_manifest
from context_rail.model.pack import load_pack
from context_rail.store.codegraph import save_snapshot

ITEMS = 2000  # the store holds 13,000 files, so the 10,000-document tier applies
RULES = 2000  # anchored notes on top of the derived context; 200 of them are globs


@pytest.mark.perf
def test_brief_why_and_map_stay_in_budget_with_derived_context(tmp_path) -> None:
    store = make_store(tmp_path, 3000)
    add_code_context(store, ITEMS)
    add_anchored_rules(store, RULES, globs=200)
    save_snapshot(store, large_snapshot())
    context = Context(
        store=store,
        manifest=load_manifest(store),
        pack=load_pack("basic", store),
        actor="cto",
    )

    def brief() -> dict:
        result = invoke("brief", {"item": "t0"}, store=store, actor="dev")
        assert result["ok"], result
        return result["value"]

    def branch() -> dict:
        result = invoke("map", {"item": "g0"}, store=store, actor="cto")
        assert result["ok"], result
        return result["value"]

    first = brief()
    assert "Context on this code:" in first["sections"]["conventions"], first["sections"]["conventions"]
    assert "[anchored " in first["sections"]["conventions"]
    assert surface.why(context, "src/m0.py")["context"][0]["anchor"]
    assert branch()["code_touched"]

    assert median_ms(brief, 5) < LARGE_WARM_READ_MS
    assert median_ms(lambda: surface.why(context, "src/m0.py"), 5) < CODE_TARGET_MS
    assert median_ms(branch, 5) < LARGE_WARM_READ_MS
