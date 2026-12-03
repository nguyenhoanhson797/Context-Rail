"""Doctor findings for live loops, their recipes and their membership."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import yaml

from context_rail.core.result import is_ok
from context_rail.doctor.checks import run_doctor
from context_rail.gateway.gateway import invoke
from context_rail.model.manifest import load_manifest
from context_rail.model.pack import load_pack
from context_rail.store.index import Index
from helpers import (
    approve_picture,
    init_loop_store,
    loop_begin,
    loop_new,
    loop_ok,
    loop_pack_document,
    loop_task,
    touch_doc,
)


def _doctor(store: Path) -> dict:
    result = invoke("doctor", {}, store=store, actor="cto")
    assert is_ok(result), result
    return result["value"]


def _codes(store: Path) -> list[str]:
    return [issue["code"] for issue in _doctor(store)["issues"]]


def _edit_pack(store: Path) -> dict:
    path = store / "packs" / "loops" / "pack.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _write_pack(store: Path, document: dict) -> None:
    path = store / "packs" / "loops" / "pack.yaml"
    path.write_text(
        yaml.safe_dump(document, sort_keys=False), encoding="utf-8", newline="\n"
    )
    approved = approve_picture(store)
    assert is_ok(approved), approved


def _live_store(tmp_path: Path) -> tuple[Path, str, str]:
    store = init_loop_store(tmp_path)
    loop, task = loop_begin(store)
    return store, loop, task


def test_a_live_loop_naming_a_missing_recipe_is_reported(tmp_path: Path) -> None:
    store, _loop, _task = _live_store(tmp_path)
    document = _edit_pack(store)
    document["operating"]["recipes"].pop("simple")
    _write_pack(store, document)

    assert "loop_recipe_unknown" in _codes(store)


def test_a_live_loop_naming_an_unknown_gate_is_reported(tmp_path: Path) -> None:
    document = loop_pack_document(
        recipes={"gated": [{"kind": "work"}, {"kind": "gate", "gate": "ghost"}]}
    )
    store = init_loop_store(tmp_path, document)
    loop = loop_new(store, recipe="gated")
    task = loop_task(store)
    loop_ok(store, "loop add", {"loop": loop, "task": task}, actor="cto")
    loop_ok(store, "loop start", {"loop": loop}, actor="cto")

    assert "loop_gate_unknown" in _codes(store)


def test_a_task_in_two_live_loops_is_reported(tmp_path: Path) -> None:
    store, loop, task = _live_store(tmp_path)
    other = loop_new(store, title="Batch two")
    path = invoke("show", {"slug": task}, store=store, actor="cto")["value"]["doc"]["path"]
    touch_doc(store, path, runs_in=[f"[[{loop}]]", f"[[{other}]]"])
    loop_ok(store, "loop start", {"loop": other}, actor="cto")

    assert "task_two_loops" in _codes(store)


def test_a_live_loop_with_a_missing_member_is_reported(tmp_path: Path) -> None:
    store, loop, _task = _live_store(tmp_path)
    pack = load_pack("loops", store)
    index = Index.open(store, pack)
    index.sync()
    row = index.conn.execute(
        "SELECT path FROM docs WHERE slug = ?", (loop,)
    ).fetchone()
    index.conn.execute(
        "INSERT INTO relations (src_path, src, rel, dst) VALUES (?, ?, 'runs_in', ?)",
        (row[0], "ghost-task", loop),
    )
    index.conn.commit()
    try:
        result = run_doctor(store, load_manifest(store), pack, index)
    finally:
        index.close()

    assert "loop_member_missing" in [issue["code"] for issue in result["issues"]]


def test_a_live_loop_step_preset_the_pack_dropped_is_reported(
    tmp_path: Path,
) -> None:
    store, _loop, _task = _live_store(tmp_path)
    pack = load_pack("loops", store)
    stripped = replace(
        pack, presets={name: preset for name, preset in pack.presets.items() if name != "plan-note"}
    )
    index = Index.open(store, stripped)
    index.sync()
    try:
        result = run_doctor(store, load_manifest(store), stripped, index)
    finally:
        index.close()

    assert "loop_step_preset_unknown" in [
        issue["code"] for issue in result["issues"]
    ]
