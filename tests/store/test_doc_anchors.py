"""Documents own ``anchors``: parsed for items, notes and records, refused elsewhere."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from helpers import touch_doc

from context_rail.gateway.gateway import invoke
from context_rail.model.anchors import Anchor
from context_rail.model.errors import ModelError
from context_rail.model.pack import load_pack
from context_rail.store.doc import INVALID_ANCHORS, parse_doc


def _md(primitive: str, preset: str, anchors: str) -> bytes:
    return (
        f"---\nprimitive: {primitive}\npreset: {preset}\ntitle: Rule\n"
        f"anchors: {anchors}\n---\nbody\n"
    ).encode()


def test_anchors_parse_on_item_note_and_record() -> None:
    expected = (
        Anchor("path", "src/a.py", None, None, "src/a.py"),
        Anchor("glob", None, None, "src/**", "src/**"),
    )
    item = parse_doc("items/task/a.md", _md("item", "task", "[src/a.py, 'src/**']"))
    note = parse_doc("notes/note/a.md", _md("note", "note", "[src/a.py, 'src/**']"))
    record = parse_doc(
        "records/decisions/a.json",
        json.dumps(
            {
                "id": "01JREC",
                "primitive": "record",
                "preset": "decision",
                "anchors": ["src/a.py", "src/**"],
            }
        ).encode(),
    )

    for doc in (item, note, record):
        assert doc.problems == () and doc.anchors == expected
        assert "anchors" not in doc.fields


@pytest.mark.parametrize("value", ["[/abs.py]", "[a.py, a.py]", "src/a.py", "[]", "[3]"])
def test_a_malformed_value_loads_with_the_problem(value: str) -> None:
    doc = parse_doc("items/task/a.md", _md("item", "task", value))

    assert doc.problems == (INVALID_ANCHORS,)
    assert doc.anchors == ()
    assert doc.title == "Rule" and doc.primitive == "item"


def test_anchors_on_another_primitive_are_a_problem() -> None:
    doc = parse_doc("checks/c.md", _md("check", "check", "[src/a.py]"))

    assert doc.problems == (INVALID_ANCHORS,)
    assert doc.anchors == ()


def test_doctor_reports_invalid_anchors(leaf_item: SimpleNamespace) -> None:
    shown = invoke("show", {"slug": leaf_item.slug}, store=leaf_item.store, actor="cto")
    touch_doc(leaf_item.store, shown["value"]["doc"]["path"], anchors=["/abs.py"])

    report = invoke("ops doctor", {}, store=leaf_item.store, actor="cto")

    issues = [issue for issue in report["value"]["issues"] if issue["code"] == INVALID_ANCHORS]
    assert [issue["severity"] for issue in issues] == ["error"]


def test_a_preset_cannot_declare_a_field_named_anchors(tmp_path: Path) -> None:
    pack = yaml.safe_load(
        (Path(__import__("context_rail").__file__).parent / "packs" / "basic" / "pack.yaml").read_text(
            encoding="utf-8"
        )
    )
    pack["presets"]["task"]["required"] = ["anchors"]
    target = tmp_path / "packs" / "basic" / "pack.yaml"
    target.parent.mkdir(parents=True)
    target.write_text(yaml.safe_dump(pack, sort_keys=False), encoding="utf-8")

    with pytest.raises(ModelError) as refused:
        load_pack("basic", tmp_path)

    assert "anchors" in refused.value.message
