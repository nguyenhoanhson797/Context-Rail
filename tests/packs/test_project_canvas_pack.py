"""The built-in ``project-canvas`` pack: layered references, gates and canvas."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from helpers import (
    approve_picture,
    compiled_model,
    init_store,
    record_result_for_test,
    require_git_identity,
    run_git,
)
from portfolio_helpers import _answers_file

from context_rail.context import surface
from context_rail.core.result import is_ok
from context_rail.gateway.gateway import Context, invoke
from context_rail.model.manifest import load_manifest
from context_rail.model.pack import load_pack
from context_rail.ui import snapshot


def _onboarded(
    tmp_path: Path, *, drop_gate: str | None = None, approve: bool = True
) -> Path:
    root = tmp_path / "canvas-project"
    root.mkdir(parents=True, exist_ok=True)
    answers = _answers_file(root, "project-canvas")
    if drop_gate is not None:
        payload = json.loads(answers.read_text(encoding="utf-8"))
        payload["charter"]["gates"].pop(drop_gate, None)
        answers.write_text(
            json.dumps(payload, indent=2), encoding="utf-8", newline="\n"
        )
    created = invoke(
        "init",
        {
            "dir": str(root),
            "pack": "project-canvas",
            "answers_file": str(answers),
            "confirm": "APPROVE charter",
        },
        actor="human",
    )
    answers.unlink()
    assert is_ok(created), created
    store = Path(created["value"]["store"])
    if approve:
        approved = approve_picture(store, actor="human")
        assert is_ok(approved), approved
    return store


def _add(store: Path, preset: str, title: str, rel: list[str] | None = None) -> str:
    args: dict[str, Any] = {"preset": preset, "title": title}
    if rel:
        args["rel"] = rel
    result = invoke("add", args, store=store, actor="cto")
    assert result["ok"], result
    return result["value"]["slug"]


def _move(store: Path, slug: str, status: str, *, actor: str = "cto") -> dict[str, Any]:
    shown = invoke("show", {"slug": slug}, store=store, actor=actor)
    assert shown["ok"], shown
    return invoke(
        "move",
        {"slug": slug, "status": status, "expect": shown["value"]["doc"]["etag"]},
        store=store,
        actor=actor,
    )


def _ok(
    tool: str, args: dict[str, Any], store: Path, *, actor: str = "human"
) -> dict[str, Any]:
    result = invoke(tool, args, store=store, actor=actor)
    assert result["ok"], result
    return result["value"]


def test_project_canvas_pack_validates_and_declares_recipes_and_canvas(
    tmp_path: Path,
) -> None:
    store = init_store(tmp_path)
    validated = invoke(
        "pack validate", {"name": "project-canvas"}, store=store, actor="cto"
    )

    assert validated["ok"], validated
    assert validated["value"] == {"valid": True, "problems": []}

    model = compiled_model(store, "project-canvas")
    assert set(model.operating.recipes) >= {"standard", "verified", "ui"}
    assert [step.kind for step in model.operating.recipes["verified"].steps] == [
        "plan",
        "work",
        "gate",
        "review",
        "gate",
    ]
    canvas = model.presentation.canvas
    assert canvas is not None
    assert canvas.orientation == "vertical"
    assert [layer.id for layer in canvas.layers] == ["intent", "analysis", "delivery"]
    assert canvas.default_depth == 3
    assert canvas.metrics == ("progress", "gates", "stale", "loops")


def test_onboarding_declares_pack_gates_with_reference_only_defaults(
    tmp_path: Path,
) -> None:
    store = _onboarded(tmp_path, drop_gate="item_done", approve=False)

    shown = _ok("show", {"slug": "charter"}, store)
    gates = shown["doc"]["fields"]["gates"]

    assert set(gates) >= {"g1", "g2", "g3", "g4", "item_done"}
    for name in ("g1", "g2", "g3", "g4"):
        assert gates[name] == {
            "require_checks": False,
            "require_acceptance": False,
            "require_review": False,
            "require_human": False,
        }
    assert gates["item_done"] == {
        "require_checks": True,
        "require_acceptance": False,
        "require_review": True,
        "require_human": False,
    }


def test_project_canvas_reference_chain_gates_each_layer(tmp_path: Path) -> None:
    store = _onboarded(tmp_path)
    goal = "ship-project"
    requirement = _add(
        store, "requirement", "Requirement one", rel=[f"references={goal}"]
    )
    ba = _add(
        store, "ba-doc", "BA document one", rel=[f"references={requirement}"]
    )
    deliverable = _add(
        store, "deliverable", "Deliverable one", rel=[f"references={ba}"]
    )
    task = _add(store, "task", "Task one", rel=[f"references={ba}"])

    assert _move(store, requirement, "review")["ok"] is True
    refused = _move(store, requirement, "approved")
    assert refused["ok"] is False
    assert refused["error"]["details"]["gate"] == "g1"
    assert any(
        "referenced goal 'ship-project'" in reason and "'draft'" in reason
        for reason in refused["error"]["details"]["reasons"]
    )

    assert _move(store, ba, "review")["ok"] is True
    refused = _move(store, ba, "approved")
    assert refused["ok"] is False
    assert refused["error"]["details"]["gate"] == "g2"
    assert any(
        "referenced requirement" in reason
        for reason in refused["error"]["details"]["reasons"]
    )

    assert _move(store, deliverable, "review")["ok"] is True
    refused = _move(store, deliverable, "approved")
    assert refused["ok"] is False
    assert refused["error"]["details"]["gate"] == "g3"
    assert any(
        "referenced ba-doc" in reason
        for reason in refused["error"]["details"]["reasons"]
    )

    assert _move(store, goal, "approved")["ok"] is True
    assert _move(store, requirement, "approved")["ok"] is True
    assert _move(store, ba, "approved")["ok"] is True
    assert _move(store, deliverable, "approved")["ok"] is True

    no_loop = invoke("task start", {"item": task}, store=store, actor="human")
    assert no_loop["ok"] is False
    assert no_loop["error"]["details"]["reason"] == "loop_required"

    pending_deliverable = _add(
        store,
        "deliverable",
        "Deliverable two",
        rel=[f"references={ba}"],
    )
    second_task = _add(
        store,
        "task",
        "Task two",
        rel=[f"references={ba}", f"references={pending_deliverable}"],
    )
    missing_ba = _add(store, "task", "Task without BA")

    loop = _ok(
        "loop new",
        {"preset": "run", "title": "Run one", "recipe": "standard"},
        store,
    )["slug"]
    _ok("loop add", {"loop": loop, "task": task}, store)
    _ok("loop add", {"loop": loop, "task": missing_ba}, store)
    _ok("loop start", {"loop": loop}, store)
    _ok("task start", {"item": task}, store)
    reviewed = _move(store, task, "review")
    assert reviewed["ok"] is True, reviewed

    second_loop = _ok(
        "loop new",
        {"preset": "run", "title": "Run two", "recipe": "standard"},
        store,
    )["slug"]
    _ok("loop add", {"loop": second_loop, "task": second_task}, store)
    _ok("loop start", {"loop": second_loop}, store)
    _ok("task start", {"item": second_task}, store)
    assert _move(store, second_task, "review")["ok"] is True
    shown_loop = _ok("show", {"slug": second_loop}, store)
    _ok(
        "move",
        {
            "slug": second_loop,
            "status": "blocked",
            "expect": shown_loop["doc"]["etag"],
        },
        store,
    )
    _ok("loop drop", {"loop": second_loop}, store)
    refused = _move(store, second_task, "accepted")
    assert refused["ok"] is False, refused
    assert refused["error"]["details"]["gate"] == "item_done"
    reasons = refused["error"]["details"]["reasons"]
    assert any("no current completed producer result" in reason for reason in reasons)
    assert any(
        "referenced deliverable 'deliverable-two'" in reason and "planned" in reason
        for reason in reasons
    )

    _ok("task start", {"item": missing_ba}, store)
    refused = _move(store, missing_ba, "review")
    assert refused["ok"] is False
    assert refused["error"]["details"]["gate"] == "g4"
    assert any(
        "no referenced 'ba-doc' item" in reason
        for reason in refused["error"]["details"]["reasons"]
    )

    why = _ok("why", {"slug": requirement}, store, actor="cto")
    assert why["references"][0]["slug"] == goal
    assert why["staleness"]["state"] == "fresh"


def test_verified_loop_gate_step_waits_for_the_layered_reference(
    tmp_path: Path,
) -> None:
    require_git_identity()
    store = _onboarded(tmp_path)
    goal = "ship-project"
    requirement = _add(
        store, "requirement", "Requirement one", rel=[f"references={goal}"]
    )
    ba = _add(store, "ba-doc", "BA document one", rel=[f"references={requirement}"])
    task = _add(store, "task", "Task one")

    assert _move(store, goal, "approved")["ok"] is True
    assert _move(store, requirement, "review")["ok"] is True
    assert _move(store, requirement, "approved")["ok"] is True
    assert _move(store, ba, "review")["ok"] is True

    loop = _ok(
        "loop new",
        {"preset": "run", "title": "Verified run", "recipe": "verified"},
        store,
    )["slug"]
    _ok("loop add", {"loop": loop, "task": task}, store)
    loop_shown = _ok("show", {"slug": loop}, store)
    _ok(
        "link",
        {
            "src": loop,
            "rel": "references",
            "dst": ba,
            "expect": loop_shown["doc"]["etag"],
        },
        store,
        actor="cto",
    )
    _ok("loop start", {"loop": loop}, store)
    _ok("task start", {"item": task}, store)
    assert _ok("show", {"slug": task}, store, actor="cto")["doc"]["status"] == "doing"
    _add(store, "plan-note", "Verified run plan", rel=[f"about={loop}"])
    _ok("loop advance", {"loop": loop}, store)

    _add(store, "bot-brief", "Task one brief", rel=[f"about={task}"])
    root = store.parent
    run_git(root, "init", "-b", "main")
    run_git(root, "config", "user.email", "test@example.com")
    run_git(root, "config", "user.name", "Test")
    run_git(root, "add", "-A")
    run_git(root, "commit", "-m", "picture")
    (root / "src").mkdir(exist_ok=True)
    (root / "src" / "app.py").write_text("VALUE = 1\n", encoding="utf-8", newline="\n")
    run_git(root, "add", "src/app.py")
    run_git(root, "commit", "-m", "change")
    commit = run_git(root, "rev-parse", "HEAD").stdout.strip()
    _ok("candidate", {"item": task, "commit": commit}, store)
    record_result_for_test(store, task, actor="human", commit=commit)
    _ok("loop advance", {"loop": loop}, store)

    shown = _ok("loop show", {"loop": loop}, store)
    assert shown["step"]["kind"] == "gate"
    assert shown["step"]["gate"] == "g4"
    assert shown["step"]["met"] is False
    assert any("ba-doc" in reason for reason in shown["step"]["missing"])
    assert shown["references"][0]["slug"] == ba
    assert shown["references"][0]["origin"] == "self"

    assert _move(store, ba, "approved")["ok"] is True
    shown = _ok("loop show", {"loop": loop}, store)
    assert shown["step"]["met"] is True
    _ok("loop advance", {"loop": loop}, store)
    assert _ok("loop show", {"loop": loop}, store)["step"]["kind"] == "review"


def test_canvas_snapshot_and_map_expose_config_references_and_gates(
    tmp_path: Path,
) -> None:
    store = _onboarded(tmp_path)
    goal = "ship-project"
    requirement = _add(
        store, "requirement", "Requirement one", rel=[f"references={goal}"]
    )
    ba = _add(store, "ba-doc", "BA document one", rel=[f"references={requirement}"])
    task = _add(store, "task", "Task one", rel=[f"references={ba}"])

    assert _move(store, goal, "approved")["ok"] is True
    assert _move(store, requirement, "review")["ok"] is True
    assert _move(store, requirement, "approved")["ok"] is True
    assert _move(store, ba, "review")["ok"] is True

    context = Context(
        store=store,
        manifest=load_manifest(store),
        pack=load_pack("project-canvas", store),
        actor="cto",
    )
    try:
        built = snapshot.build(context)
    finally:
        context.close()

    canvas = built["operating"]["canvas"]
    assert canvas["orientation"] == "vertical"
    assert [layer["id"] for layer in canvas["layers"]] == [
        "intent",
        "analysis",
        "delivery",
    ]
    assert canvas["show_references"] is True
    assert canvas["show_loops"] is True
    assert canvas["default_depth"] == 3
    assert canvas["metrics"] == ["progress", "gates", "stale", "loops"]

    task_doc = next(doc for doc in built["tasks"] if doc["id"] == task)
    assert task_doc["reference_states"] == [
        {
            "slug": ba,
            "preset": "ba-doc",
            "status": "review",
            "origin": "self",
            "readable": True,
            "etag": task_doc["reference_states"][0]["etag"],
        }
    ]
    assert task_doc["staleness"]["state"] == "unrecorded"
    requirements = {entry["status"]: entry for entry in task_doc["gate_requirements"]}
    assert requirements["review"]["satisfied"] is False
    assert requirements["review"]["requirements"] == [
        {"preset": "ba-doc", "states": ["approved"], "category": None}
    ]
    assert requirements["accepted"]["requirements"] == [
        {"preset": "deliverable", "states": ["approved"], "category": None}
    ]

    requirement_doc = next(
        doc
        for doc in built["tasks"] + built["phases"] + built["scope_items"]
        if doc["id"] == requirement
    )
    assert requirement_doc["staleness"]["state"] == "fresh"
    assert requirement_doc["gate_requirements"][0]["satisfied"] is True

    mapped = invoke("map", {}, store=store, actor="cto")["value"]
    node = next(entry for entry in mapped["nodes"] if entry["slug"] == task)
    assert node["references"][0]["slug"] == ba
    assert node["gate_requirements"] == task_doc["gate_requirements"]
    assert {"src": task, "dst": ba, "via": "self", "readable": True} in mapped[
        "reference_edges"
    ]
    tree = invoke("read map", {}, store=store, actor="cto")["value"]
    assert {"src": task, "dst": ba, "via": "self", "readable": True} in tree[
        "reference_edges"
    ]
    task_card = invoke("show", {"slug": task}, store=store, actor="cto")["value"][
        "card"
    ]
    assert [entry["slug"] for entry in task_card["references"]] == [ba]
    assert len(json.dumps(task_card, sort_keys=True)) <= surface.CARD_CHARS + 64
