"""Live loops that change the same files are warned of each other."""

from __future__ import annotations

from pathlib import Path

from helpers import (
    init_loop_store,
    loop_begin,
    loop_brief,
    loop_new,
    loop_ok,
    loop_repository,
    loop_submit,
    loop_task,
    run_git,
    write_candidate,
)

from context_rail.context import loops as loop_context
from context_rail.gateway.gateway import Context
from context_rail.model.manifest import load_manifest
from context_rail.model.pack import load_pack


def _commit(root: Path, text: str) -> str:
    (root / "src" / "app.py").write_text(text, encoding="utf-8", newline="\n")
    run_git(root, "add", "src/app.py")
    run_git(root, "commit", "-m", text.strip())
    return run_git(root, "rev-parse", "HEAD").stdout.strip()


def _live_loop(store: Path, title: str, task_title: str) -> tuple[str, str]:
    loop = loop_new(store, title=title, recipe="work-only")
    task = loop_task(store, task_title)
    loop_ok(store, "loop add", {"loop": loop, "task": task}, actor="cto")
    loop_ok(store, "loop start", {"loop": loop}, actor="cto")
    return loop, task


def _setup(tmp_path: Path) -> tuple[Path, str, str, str, str]:
    """A done loop and a live loop that touched src/app.py, then a second live loop."""
    store = init_loop_store(tmp_path)
    done, done_task = loop_begin(store, "work-only", title="Batch done")
    loop_ok(store, "task start", {"item": done_task}, actor="cto")
    loop_brief(store, done_task)
    root, commit = loop_repository(store)
    loop_submit(store, done_task, tmp_path, commit)
    loop_ok(store, "loop advance", {"loop": done}, actor="cto")
    loop_ok(store, "loop done", {"loop": done}, actor="cto")
    other, other_task = _live_loop(store, "Batch other", "Task other")
    write_candidate(
        store,
        "01JCAND000000000000000000L1",
        other_task,
        "b" * 40,
        files_changed=["src/app.py"],
    )
    mine, mine_task = _live_loop(store, "Batch mine", "Task mine")
    loop_ok(store, "task start", {"item": mine_task}, actor="cto")
    loop_brief(store, mine_task)
    return store, other, other_task, mine, mine_task


def test_a_candidate_names_the_other_live_loops_on_its_files(tmp_path: Path) -> None:
    store, other, other_task, _mine, mine_task = _setup(tmp_path)
    write_candidate(
        store,
        "01JCAND000000000000000000L2",
        mine_task,
        "c" * 40,
        files_changed=["src/app.py"],
    )
    commit = _commit(store.parent, "VALUE = 3\n")

    recorded = loop_ok(store, "candidate", {"item": mine_task, "commit": commit}, actor="impl")

    assert recorded["overlaps"] == [
        {"loop": other, "items": [other_task], "files": ["src/app.py"]}
    ]


def test_a_candidate_with_no_shared_files_has_no_overlaps(tmp_path: Path) -> None:
    store, _other, _other_task, _mine, mine_task = _setup(tmp_path)
    (store.parent / "src" / "extra.py").write_text("X = 1\n", encoding="utf-8", newline="\n")
    run_git(store.parent, "add", "src/extra.py")
    run_git(store.parent, "commit", "-m", "extra")
    commit = run_git(store.parent, "rev-parse", "HEAD").stdout.strip()

    recorded = loop_ok(store, "candidate", {"item": mine_task, "commit": commit}, actor="impl")

    assert recorded["overlaps"] == []


def test_the_other_loop_is_warned_back_and_the_overview_lists_the_pair_once(
    tmp_path: Path,
) -> None:
    store, other, other_task, mine, mine_task = _setup(tmp_path)
    commit = _commit(store.parent, "VALUE = 3\n")
    loop_ok(store, "candidate", {"item": mine_task, "commit": commit}, actor="impl")
    ctx = Context(
        store=store,
        manifest=load_manifest(store),
        pack=load_pack("loops", store),
        actor="cto",
    )

    warned = loop_context.overlaps_for(ctx, other_task, ["src/app.py"])
    brief = loop_ok(store, "cto brief", {}, actor="cto")

    assert [row["loop"] for row in warned] == [mine]
    first, second = sorted([mine, other])
    assert brief["text"].count(f"loops overlap: {first} and {second} both changed src/app.py") == 1
