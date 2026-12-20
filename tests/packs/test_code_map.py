"""The shipped code map: code notes and their reverse dependency impact."""

from __future__ import annotations

from pathlib import Path

import pytest

from context_rail.core.result import is_ok
from context_rail.gateway.gateway import invoke
from context_rail.model.pack import load_pack
from helpers import as_human, init_store

PACKS = ("scrum", "waterfall")






def test_code_dependencies_are_the_reverse_impact_list(tmp_path: Path) -> None:
    store = init_store(tmp_path)
    config = invoke(
        "add",
        {
            "preset": "code",
            "title": "src/config.py",
            "set": ["kind=file"],
            "anchor": ["src/config.py"],
        },
        store=store,
        actor="cto",
    )
    app = invoke(
        "add",
        {
            "preset": "code",
            "title": "src/app.py",
            "set": ["kind=file"],
            "anchor": ["src/app.py"],
        },
        store=store,
        actor="cto",
    )
    assert is_ok(config) and is_ok(app)

    linked = invoke(
        "link",
        {
            "src": app["value"]["slug"],
            "rel": "depends_on",
            "dst": config["value"]["slug"],
            "expect": app["value"]["etag"],
        },
        store=store,
        actor="cto",
    )
    assert is_ok(linked), linked

    shown = invoke("show", {"slug": config["value"]["slug"]}, store=store)["value"]
    assert shown["doc"]["anchors"] == ["src/config.py"]
    assert shown["in"]["depends_on"] == [app["value"]["slug"]]

    dependents = invoke(
        "find",
        {
            "preset": "code",
            "rel": f"depends_on={config['value']['slug']}",
        },
        store=store,
    )["value"]
    assert [item["slug"] for item in dependents["items"]] == [app["value"]["slug"]]

    status = invoke("status", {}, store=store)["value"]
    assert status["executable"] == []
