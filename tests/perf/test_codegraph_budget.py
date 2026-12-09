"""A code target answers from the cache fast, on a large graph and a large store."""

from __future__ import annotations

import pytest
from helpers import median_ms
from perf.gen import large_snapshot, make_store

from context_rail.context import surface
from context_rail.gateway.gateway import Context
from context_rail.gateway.handlers import views
from context_rail.model.manifest import load_manifest
from context_rail.model.pack import load_pack
from context_rail.store.codegraph import save_snapshot

CODE_TARGET_MS = 80


@pytest.mark.perf
def test_code_targets_are_fast_on_a_large_graph(tmp_path) -> None:
    store = make_store(tmp_path, 1000)
    snapshot = large_snapshot()
    assert len(snapshot.nodes) >= 5000 and len(snapshot.edges) >= 13000
    save_snapshot(store, snapshot)
    context = Context(
        store=store,
        manifest=load_manifest(store),
        pack=load_pack("basic", store),
        actor="cto",
    )
    target = "src/m42.py:f3"

    first = surface.why(context, target)
    assert first["callers"], first
    assert median_ms(lambda: surface.why(context, target), 5) < CODE_TARGET_MS
    assert median_ms(lambda: views.show(context, {"slug": target, "body_chars": 0}, "cto"), 5) < CODE_TARGET_MS
    assert median_ms(lambda: surface.why(context, "src/m42.py"), 5) < CODE_TARGET_MS
