"""`ops upgrade` moves a note's or item's `source_path` into `anchors`."""

from __future__ import annotations

from pathlib import Path

import yaml
from helpers import init_store

from context_rail.core.result import is_ok
from context_rail.gateway.gateway import invoke

PHRASE = "UPGRADE store"


def _note(store: Path, title: str, *sets: str, anchors: tuple[str, ...] = ()) -> str:
    added = invoke(
        "add",
        {
            "preset": "code",
            "title": title,
            "set": [*sets, "kind=file"],
            **({"anchor": list(anchors)} if anchors else {}),
        },
        store=store,
        actor="cto",
    )
    assert is_ok(added), added
    return added["value"]["path"]


def _upgrade(store: Path, **args: object) -> dict:
    return invoke("upgrade", {"confirm": PHRASE, **args}, store=store, actor="human")


def _fields(store: Path, rel: str) -> dict:
    return yaml.safe_load((store / rel).read_text(encoding="utf-8").split("---\n")[1])


def test_a_code_note_moves_to_anchors_and_why_still_lists_it(tmp_path: Path) -> None:
    store = init_store(tmp_path)
    rel = _note(store, "src/app.py", "source_path=src/app.py")

    upgraded = _upgrade(store)

    assert is_ok(upgraded), upgraded
    assert rel in upgraded["value"]["changed"]
    fields = _fields(store, rel)
    assert fields["anchors"] == ["src/app.py"]
    assert "source_path" not in fields
    why = invoke("why", {"slug": "src/app.py"}, store=store, actor="cto")
    assert is_ok(why), why
    assert [row["slug"] for row in why["value"]["context"]] == ["src-app-py"]


def test_the_move_is_idempotent_and_keeps_existing_anchors(tmp_path: Path) -> None:
    store = init_store(tmp_path)
    plain = _note(store, "src/plain.py", "source_path=src/plain.py")
    both = _note(
        store,
        "src/both.py",
        "source_path=src/both.py",
        anchors=("src/other.py", "src/both.py"),
    )
    untouched = _note(store, "src/none.py")
    before = (store / untouched).read_bytes()

    first = _upgrade(store)
    second = _upgrade(store)

    assert is_ok(first) and is_ok(second), (first, second)
    assert {plain, both} <= set(first["value"]["changed"])
    assert untouched not in first["value"]["changed"]
    assert not {plain, both} & set(second["value"]["changed"])
    assert _fields(store, both)["anchors"] == ["src/other.py", "src/both.py"]
    assert (store / untouched).read_bytes() == before


def test_a_source_path_that_is_not_a_repository_path_is_refused(tmp_path: Path) -> None:
    store = init_store(tmp_path)
    rel = _note(store, "outside", "source_path=../outside.py")
    before = (store / rel).read_bytes()

    refused = _upgrade(store)

    assert not is_ok(refused)
    assert refused["error"]["code"] == "VALIDATION_FAILED"
    assert rel in refused["error"]["message"]
    assert (store / rel).read_bytes() == before
