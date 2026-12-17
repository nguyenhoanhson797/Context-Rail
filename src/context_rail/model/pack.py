"""The pack (``pack.yaml``): statuses, transitions, presets and policy.

A pack may also ship ``layout.yaml`` with placement defaults for a new store.
Everything here fails closed: an unknown version, key, category, status or
policy value is refused instead of being guessed at.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field, replace
from importlib import resources
from pathlib import Path
from typing import Any, NoReturn

import yaml

from context_rail.core.defaults import DEFAULT_PACK
from context_rail.core.util import load_yaml, sha256_hex
from context_rail.kernel.gates import ReferenceRequirement
from context_rail.model.cache import cached_model
from context_rail.model.actions import Action, parse_actions
from context_rail.model.codegraph import PACK_CODE_GRAPH_CHOICES
from context_rail.model.errors import ModelError
from context_rail.model.fields import relative_path, reserved_fields
from context_rail.model.operating import OperatingSpec, parse_operating
from context_rail.model.placement import SCOPED_KEYS, scoped_map
from context_rail.model.primitives import (
    BOT_PRESETS,
    CATEGORIES,
    PACK_POLICY_KEYS,
    PRIMITIVES,
    WORKABLE_CATEGORIES,
)
from context_rail.model.results import (
    ArtifactSpec,
    ResultProtocol,
    parse_results,
    parse_workflow_results,
    validate_result_protocol,
    validate_template_headings,
    validate_workflow_overrides,
)

__all__ = [
    "DEPRECATED_PACK_ALIASES",
    "DEFAULT_PACK",
    "LAYOUT_FILE",
    "LAYOUT_KEYS",
    "PACK_KEYS",
    "PACK_VERSION",
    "SUPPORTED_PACK_VERSIONS",
    "Pack",
    "Preset",
    "QualityRule",
    "ReferenceRequirement",
    "Workflow",
    "ModelError",
    "REQUIRED_PRESETS",
    "canonical_pack_name",
    "check_pack_name",
    "check_scoped_presets",
    "effective_measurement_min_runs",
    "effective_results_for",
    "load_pack",
    "pack_layout",
    "pack_layout_source",
    "pack_policy_digest",
    "pack_source",
    "result_template_problems",
]

PACK_KEYS = (
    "name",
    "version",
    "statuses",
    "initial",
    "transitions",
    "presets",
    "policy",
    "execution",
    "workflows",
    "actions",
    "operating",
    "results",
    "extends",
)
REQUIRED_PACK_KEYS = ("name", "version", "statuses", "initial", "transitions", "presets", "policy")
PRESET_KEYS = (
    "primitive",
    "tags",
    "fields",
    "template",
    "required",
    "defaults",
    "workflow",
    "container",
)
EXECUTION_KEYS = ("queue",)
RENAMED_EXECUTION_KEYS = {"dispatch": "queue"}
REMOVED_EXECUTION_KEYS = ("merge",)
WORKFLOW_KEYS = ("initial", "transitions", "execution", "quality", "results")
QUALITY_KEYS = ("gate", "checks", "requires")
REQUIREMENT_KEYS = ("preset", "states", "category")
LAYOUT_FILE = "layout.yaml"
LAYOUT_KEYS = ("placement", "presets", *SCOPED_KEYS)
PACK_VERSION = 3
SUPPORTED_PACK_VERSIONS = (1, 2, 3)
DEFAULT_TEMPLATE = "templates/{primitive}.md"
DEFAULT_MEASUREMENT_MIN_RUNS = 10
_PACK_NAME = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
_FIELD_NAME = re.compile(r"^[A-Za-z0-9_.-]+$")
_WORKFLOW_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_GATE_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]*$")

# The engine reads these presets by name (the charter and skill documents, the
# manifest's placed presets and the legacy migration fallback), so every pack
# must declare them rather than letting a store fail later.
REQUIRED_PRESETS = (
    "charter",
    "cto",
    "decision",
    "goal",
    "note",
    "profile",
    "scope",
    "skill",
    "vision",
    "wont",
)

# Names shipped by an earlier release. They keep working, and the store's
# manifest keeps the name it was approved with, so an approval still matches.
DEPRECATED_PACK_ALIASES = {"small": "basic", "indie": "flow"}


@dataclass(frozen=True)
class QualityRule:
    """The gate a workflow evaluates on entering one status, its checks and requirements."""

    gate: str
    checks: tuple[str, ...] = ()
    requires: tuple[ReferenceRequirement, ...] = ()


@dataclass(frozen=True)
class Workflow:
    """One named lifecycle: an initial status, its moves and its quality bar."""

    name: str
    initial: str
    transitions: dict[str, tuple[str, ...]]
    execution: dict[str, dict[str, bool]]
    quality: dict[str, QualityRule]
    statuses: dict[str, str] = field(default_factory=dict)
    results: dict[str, ArtifactSpec] = field(default_factory=dict)

    def queued(self, status: str) -> bool:
        """Whether an Item in ``status`` may appear in the work queue."""
        declared = self.execution.get(status, {})
        if "queue" in declared:
            return declared["queue"]
        return self.statuses.get(status) in WORKABLE_CATEGORIES

    def gate_for(self, target: str) -> str | None:
        """The gate this workflow evaluates on entering ``target``, if any."""
        rule = self.quality.get(target)
        return None if rule is None else rule.gate

    def checks_for(self, target: str) -> tuple[str, ...] | None:
        """The checks this workflow selects for ``target``, or None for all."""
        rule = self.quality.get(target)
        if rule is None or not rule.checks:
            return None
        return rule.checks

    def requires_for(self, target: str) -> tuple[ReferenceRequirement, ...]:
        """The referenced items this workflow requires on entering ``target``."""
        rule = self.quality.get(target)
        return () if rule is None else rule.requires


@dataclass(frozen=True)
class Preset:
    """One preset: a primitive, its tags, enum fields and body template."""

    name: str
    primitive: str
    tags: tuple[str, ...]
    fields: dict[str, tuple[str, ...]]
    template: str
    required: tuple[str, ...] = ()
    defaults: dict[str, Any] = field(default_factory=dict)
    workflow: str = "default"
    container: bool | None = None


@dataclass(frozen=True)
class Pack:
    """A validated ``pack.yaml``."""

    name: str
    version: int
    statuses: dict[str, str]
    initial: str
    transitions: dict[str, tuple[str, ...]]
    presets: dict[str, Preset]
    policy: dict[str, Any]
    execution: dict[str, dict[str, bool]]
    workflows: dict[str, Workflow]
    actions: dict[str, Action] = field(default_factory=dict)
    operating: OperatingSpec | None = None
    results: ResultProtocol | None = None
    extends: str | None = None
    _raw_results: Any = field(default=None, repr=False, compare=False)
    _template_packs: tuple[str, ...] = field(default=(), repr=False, compare=False)

    def workflow(self, name: str) -> Workflow:
        """The workflow called ``name``, refusing an unknown one."""
        workflow = self.workflows.get(name)
        if workflow is None:
            _refuse(f"unknown workflow {name!r}")
        return workflow

    def workflow_for(self, preset: str) -> Workflow:
        """The workflow a preset selects, refusing an unknown preset."""
        declared = self.presets.get(preset)
        if declared is None:
            _refuse(f"unknown preset {preset!r}")
        return self.workflow(declared.workflow)

    def action(self, name: str) -> Action:
        """The action called ``name``, refusing an unknown verb."""
        action = self.actions.get(name)
        if action is None:
            _refuse(f"unknown action {name!r}")
        return action


def pack_source(name: str, store: Path) -> Any | None:
    """The resolved ``pack.yaml`` source for ``name`` in ``store`` (local, then built-in)."""
    _check_name(name)
    local = Path(store) / "packs" / name / "pack.yaml"
    if local.is_file():
        return local
    canonical = canonical_pack_name(name)
    local = Path(store) / "packs" / canonical / "pack.yaml"
    if local.is_file():
        return local
    builtin = _builtin_pack(canonical)
    return builtin


def load_pack(name: str, store: Path) -> Pack:
    """Load ``<store>/packs/<name>/pack.yaml``, else the built-in pack of that name.

    A deprecated alias resolves to the pack that replaced it, but the returned
    :class:`Pack` keeps the requested name: approvals bind to the manifest's
    pack name, which an existing store still spells the old way.

    When a pack declares ``extends: <base>``, the base pack is loaded and
    merged underneath it before validation: statuses and workflows are united
    (a base status re-mapped to a different category is refused, never
    guessed), presets and actions override by name, and ``operating`` is
    replaced when the child declares one. The merge stays fail-closed: an
    unknown ``extends``, a cycle, or a child preset naming an unknown
    workflow or status is refused at load time.
    """
    return _load_pack(name, store, seen=())


def _load_pack(name: str, store: Path, *, seen: tuple[str, ...]) -> Pack:
    _check_name(name)
    if name in seen:
        _refuse("pack extends cycle: " + " -> ".join([*seen, name]))
    local = Path(store) / "packs" / name / "pack.yaml"
    if local.is_file():
        pack = cached_model(local, lambda: _parse_pack(_read_text(local), name))
        return _resolve_extends(pack, store, seen=( *seen, name))
    canonical = canonical_pack_name(name)
    local = Path(store) / "packs" / canonical / "pack.yaml"
    if local.is_file():
        pack = cached_model(local, lambda: _parse_pack(_read_text(local), canonical))
        resolved = _resolve_extends(pack, store, seen=( *seen, name))
        return replace(resolved, name=name)
    builtin = _builtin_pack(canonical)
    if builtin is None:
        _refuse(f"unknown pack {name!r}")
    pack = cached_model(builtin, lambda: _parse_pack(_read_text(builtin), canonical), packaged=True)
    resolved = _resolve_extends(pack, store, seen=( *seen, name))
    return replace(resolved, name=name)


def _resolve_extends(pack: Pack, store: Path, *, seen: tuple[str, ...]) -> Pack:
    """Merge ``pack.extends`` underneath ``pack`` (every layer validated)."""
    if pack.extends is None:
        return pack
    extends = pack.extends
    if not isinstance(extends, str) or not extends.strip():
        _refuse(f"pack {pack.name!r} extends must be a pack name")
    if extends == pack.name:
        _refuse(f"pack {pack.name!r} cannot extend itself")
    base = _load_pack(extends, store, seen=seen)
    merged_statuses = dict(base.statuses)
    for status, category in pack.statuses.items():
        existing = merged_statuses.get(status)
        if existing is not None and existing != category:
            _refuse(f"pack {pack.name!r} remaps status {status!r} from {existing!r} to {category!r}")
        merged_statuses[status] = category
    merged_workflows = {
        name: replace(workflow, statuses=merged_statuses)
        for name, workflow in {**base.workflows, **pack.workflows}.items()
    }
    merged_presets = dict(base.presets)
    merged_presets.update(pack.presets)
    merged_actions = dict(base.actions)
    merged_actions.update(pack.actions)
    merged_policy = dict(base.policy)
    merged_policy.update(pack.policy)
    merged_results = _merge_results(pack, base, merged_presets)
    for wf_name, workflow in merged_workflows.items():
        if not workflow.results:
            continue
        if merged_results is None:
            _refuse(
                f"pack {pack.name!r} workflow {wf_name!r} declares results "
                "without pack-level results"
            )
        validate_workflow_overrides(
            workflow.results,
            presets=merged_presets,
            where=f"workflows.{wf_name}.results",
        )
    # Every child preset's workflow and every child action source must resolve
    # against the merged registries (child presets may select base workflows).
    for preset in merged_presets.values():
        if preset.workflow not in merged_workflows:
            _refuse(f"pack {pack.name!r} preset {preset.name!r} names unknown workflow {preset.workflow!r}")
    base_chain = base._template_packs or (base.name,)
    template_packs = tuple(dict.fromkeys((pack.name, *base_chain)))
    merged = replace(
        pack,
        statuses=merged_statuses,
        workflows=merged_workflows,
        presets=merged_presets,
        actions=merged_actions,
        policy=merged_policy,
        operating=pack.operating or base.operating,
        results=merged_results,
        _template_packs=template_packs,
    )
    _check_loop_version(merged.presets, merged.version)
    if merged.version >= 3:
        _check_active_initial(merged.presets, merged.workflows, merged.statuses)
    _validate_quality_requires(merged.workflows, merged.statuses, merged.presets)
    return merged


def _merge_results(
    pack: Pack, base: Pack, merged_presets: dict[str, Preset]
) -> ResultProtocol | None:
    if pack._raw_results is not None:
        return parse_results(
            pack._raw_results,
            presets=merged_presets,
            where="results",
            inherited=base.results,
        )
    if base.results is not None:
        validate_result_protocol(
            base.results, presets=merged_presets, where="results"
        )
        return base.results
    return None


def pack_layout_source(name: str, store: Path) -> Any | None:
    """The optional ``layout.yaml`` beside the pack, or None when it ships none."""
    _check_name(name)
    local = Path(store) / "packs" / name
    if (local / "pack.yaml").is_file():
        layout = local / LAYOUT_FILE
        return layout if layout.is_file() else None
    canonical = canonical_pack_name(name)
    local = Path(store) / "packs" / canonical
    if (local / "pack.yaml").is_file():
        layout = local / LAYOUT_FILE
        return layout if layout.is_file() else None
    builtin = _builtin_pack(canonical)
    if builtin is None:
        return None
    layout = builtin.parent.joinpath(LAYOUT_FILE)
    return layout if layout.is_file() else None


def pack_layout(name: str, store: Path) -> dict[str, Any] | None:
    """Load a pack's layout defaults, refusing an unknown key or malformed file."""
    source = pack_layout_source(name, store)
    if source is None:
        return None
    data = _mapping(
        _strict_yaml(_read_text(source, LAYOUT_FILE), LAYOUT_FILE), LAYOUT_FILE
    )
    unknown = sorted(set(data) - set(LAYOUT_KEYS))
    if unknown:
        _refuse(f"{LAYOUT_FILE} has unknown key(s): " + ", ".join(unknown))
    placement = _mapping(data.get("placement", {}), f"{LAYOUT_FILE} placement")
    presets = _mapping(data.get("presets", {}), f"{LAYOUT_FILE} presets")
    layout: dict[str, Any] = {"placement": dict(placement), "presets": dict(presets)}
    scoped = {
        key: scoped_map(data.get(key), key)
        for key in SCOPED_KEYS
        if key in data and data[key] is not None
    }
    if scoped:
        pack = load_pack(name, store)
        for key, mapping in scoped.items():
            check_scoped_presets(key, mapping, pack.presets)
            layout[key] = mapping
    return layout


def check_scoped_presets(
    key: str, scoped: dict[str, str], presets: dict[str, Preset]
) -> None:
    """Refuse a scoped map naming undeclared or record presets."""
    undeclared = sorted(name for name in scoped if name not in presets)
    if undeclared:
        _refuse(
            f"{key} placement for undeclared preset(s): " + ", ".join(undeclared)
        )
    for name in scoped:
        if presets[name].primitive == "record":
            _refuse(f"{key}.{name} may not place a record")


def canonical_pack_name(name: str) -> str:
    """The current name of ``name``: a deprecated alias resolves to its successor."""
    return DEPRECATED_PACK_ALIASES.get(name, name)


def check_pack_name(name: str) -> None:
    """Refuse a name that cannot safely become a directory under ``packs/``."""
    _check_name(name)


def effective_measurement_min_runs(pack: Pack) -> int:
    """The pack's minimum comparable runs, or the fixed default when it is absent."""
    value = pack.policy.get("measurement_min_runs", DEFAULT_MEASUREMENT_MIN_RUNS)
    return int(value)


def pack_policy_digest(pack: Pack) -> str:
    """The digest an approval of this pack's policy binds to."""
    canonical = json.dumps(
        pack.policy, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return sha256_hex(canonical.encode("utf-8"))


def effective_results_for(pack: Pack, workflow_name: str) -> ResultProtocol | None:
    """The effective producer/review artifact specs for ``workflow_name``."""
    if pack.results is None:
        return None
    workflow = pack.workflows.get(workflow_name)
    if workflow is None or not workflow.results:
        return pack.results
    return ResultProtocol(
        produce=workflow.results.get("produce", pack.results.produce),
        review=workflow.results.get("review", pack.results.review),
    )


def result_template_problems(pack: Pack, store: Path) -> list[dict[str, str]]:
    """Validate that every declared result/review artifact template exists and declares its sections."""
    if pack.results is None:
        return []
    problems: list[dict[str, str]] = []
    seen_checks: set[tuple[str, tuple[str, ...]]] = set()
    for wf_name in sorted(pack.workflows):
        protocol = effective_results_for(pack, wf_name)
        if protocol is None:
            continue
        for role, spec in (("produce", protocol.produce), ("review", protocol.review)):
            key = (spec.preset, spec.sections)
            if key in seen_checks:
                continue
            seen_checks.add(key)
            preset = pack.presets.get(spec.preset)
            if preset is None:
                continue
            template = preset.template.replace("{primitive}", preset.primitive)
            source = _template_source(pack, template, store)
            if source is None:
                problems.append(
                    {
                        "path": template,
                        "message": f"pack {pack.name!r} ships no {template}",
                    }
                )
                continue
            text = _read_text(source, template)
            problem = validate_template_headings(
                text, spec.sections, template=template
            )
            if problem is not None:
                problems.append(
                    {
                        "path": template,
                        "message": f"pack {pack.name!r} {wf_name}.{role}: {problem}",
                    }
                )
    return problems


def _template_source(pack: Pack, template: str, store: Path) -> Any | None:
    parts = [part for part in template.split("/") if part]
    search_names = pack._template_packs or (pack.name,)
    candidates: list[str] = []
    for name in search_names:
        candidates.append(name)
        candidates.append(canonical_pack_name(name))
    for candidate_name in dict.fromkeys(candidates):
        local = Path(store) / "packs" / candidate_name
        if (local / "pack.yaml").is_file():
            candidate = local.joinpath(*parts)
            if candidate.is_file():
                return candidate
        builtin = _builtin_pack(candidate_name)
        if builtin is not None:
            candidate = builtin.parent.joinpath(*parts)
            if candidate.is_file():
                return candidate
    return None


def _builtin_pack(name: str) -> Any | None:
    candidate = resources.files("context_rail").joinpath("packs", name, "pack.yaml")
    return candidate if candidate.is_file() else None


def _parse_pack(text: str, requested_name: str) -> Pack:
    data = _mapping(_strict_yaml(text), "pack.yaml")

    if "version" not in data:
        _refuse("pack.yaml is missing version")
    version = data["version"]
    if isinstance(version, bool) or not isinstance(version, int):
        _refuse("pack version must be an integer")
    if version not in SUPPORTED_PACK_VERSIONS:
        raise ModelError(
            "SCHEMA_UNSUPPORTED",
            f"pack version {version} is not supported; "
            f"expected {PACK_VERSION}",
        )

    unknown = sorted(set(data) - set(PACK_KEYS))
    if unknown:
        _refuse("unknown pack key(s): " + ", ".join(unknown))
    missing = [key for key in REQUIRED_PACK_KEYS if key not in data]
    if missing:
        _refuse("pack.yaml is missing " + ", ".join(missing))

    name = data["name"]
    if not isinstance(name, str) or not name:
        _refuse("pack name must be a non-empty string")
    if name != requested_name:
        _refuse(f"pack.yaml is named {name!r} but {requested_name!r} was requested")

    extends_raw = data.get("extends")
    extends: str | None = None
    if extends_raw is not None:
        if not isinstance(extends_raw, str) or not extends_raw.strip():
            _refuse("extends must be a pack name")
        extends = extends_raw.strip()
        if not _PACK_NAME.fullmatch(extends):
            _refuse(f"invalid pack name {extends!r}")

    statuses = _statuses(data["statuses"])
    initial = data["initial"]
    if not isinstance(initial, str) or initial not in statuses:
        _refuse(f"initial status {initial!r} is not a declared status")
    transitions = _transitions(data["transitions"], statuses)
    execution = _execution(data.get("execution", {}), statuses)
    if version < 2 and "results" in data:
        _refuse("pack version 1 may not declare results; declare version 2")
    workflows = _workflows(
        data.get("workflows", {}),
        statuses,
        initial,
        transitions,
        execution,
        version=version,
        extends=extends,
    )
    presets = _presets(data["presets"], workflows, version=version)
    _check_loop_version(presets, version)
    if version >= 3:
        _check_active_initial(presets, workflows, statuses)
    if extends is None:
        _validate_quality_requires(workflows, statuses, presets)
    policy = _policy(data["policy"])
    actions = parse_actions(data.get("actions", {}), statuses, presets, workflows)

    raw_results = data["results"] if "results" in data else None
    results: ResultProtocol | None = None
    if "results" in data:
        if raw_results is None or isinstance(raw_results, bool):
            _refuse("results must be a mapping")
        if extends is None:
            results = parse_results(raw_results, presets=presets, where="results")
        else:
            # Parse structure here; inherited half and merged presets validate in _resolve_extends.
            parse_workflow_results(
                raw_results, presets=presets, where="results", validate_presets=False
            )
    if extends is None:
        for wf_name, workflow in workflows.items():
            if not workflow.results:
                continue
            if results is None:
                _refuse(
                    f"workflows.{wf_name}.results requires pack-level results"
                )
            validate_workflow_overrides(
                workflow.results,
                presets=presets,
                where=f"workflows.{wf_name}.results",
            )

    pack = Pack(
        name=name,
        version=version,
        statuses=statuses,
        initial=initial,
        transitions=transitions,
        presets=presets,
        policy=policy,
        execution=execution,
        workflows=workflows,
        actions=actions,
        results=results,
        extends=extends,
        _raw_results=raw_results,
    )
    if "operating" not in data:
        return pack
    if version < 2:
        _refuse("pack version 1 may not declare operating; declare version 2")
    return replace(pack, operating=parse_operating(data["operating"], pack))


def _statuses(raw: Any) -> dict[str, str]:
    statuses = _mapping(raw, "statuses")
    if not statuses:
        _refuse("statuses must declare at least one status")
    for status, category in statuses.items():
        if not isinstance(category, str):
            _refuse(f"status {status!r} must map to a category name")
        if category not in CATEGORIES:
            _refuse(f"status {status!r} maps to unknown category {category!r}")
    return dict(statuses)


def _transitions(raw: Any, statuses: dict[str, str]) -> dict[str, tuple[str, ...]]:
    transitions = _mapping(raw, "transitions")
    result: dict[str, tuple[str, ...]] = {}
    for source, targets in transitions.items():
        if source not in statuses:
            _refuse(f"transitions from undeclared status {source!r}")
        if not isinstance(targets, list):
            _refuse(f"transitions for {source!r} must be a list of statuses")
        values: list[str] = []
        for target in targets:
            if not isinstance(target, str) or target not in statuses:
                _refuse(
                    f"transitions.{source} targets unknown status {target!r}"
                )
            values.append(target)
        result[source] = tuple(values)
    return result


def _presets(
    raw: Any, workflows: dict[str, Workflow], *, version: int
) -> dict[str, Preset]:
    presets = _mapping(raw, "presets")
    return {
        name: _preset(name, entry, workflows, version=version)
        for name, entry in presets.items()
    }


def _workflows(
    raw: Any,
    statuses: dict[str, str],
    initial: str,
    transitions: dict[str, tuple[str, ...]],
    execution: dict[str, dict[str, bool]],
    *,
    version: int = 2,
    extends: str | None = None,
) -> dict[str, Workflow]:
    """The default workflow from the top level, then every declared workflow."""
    workflows = {
        "default": Workflow(
            name="default",
            initial=initial,
            transitions=transitions,
            execution=execution,
            quality={},
            statuses=statuses,
        )
    }
    declared = _mapping(raw, "workflows")
    for name, entry in declared.items():
        if name == "default":
            _refuse("workflows may not declare 'default'")
        if not _WORKFLOW_NAME.fullmatch(name):
            _refuse(f"invalid workflow name {name!r}")
        where = f"workflows.{name}"
        body = _mapping(entry, where)
        unknown = sorted(set(body) - set(WORKFLOW_KEYS))
        if unknown:
            _refuse(f"{where} has unknown key(s): " + ", ".join(unknown))
        missing = [key for key in ("initial", "transitions") if key not in body]
        if missing:
            _refuse(f"{where} is missing " + ", ".join(missing))
        workflow_initial = body["initial"]
        if not isinstance(workflow_initial, str) or workflow_initial not in statuses:
            _refuse(f"{where} initial status {workflow_initial!r} is not declared")
        workflow_transitions = _transitions(body["transitions"], statuses)
        workflow_execution = _execution(body.get("execution", {}), statuses)
        workflow_quality = _quality(body.get("quality", {}), statuses)
        workflow_results: dict[str, ArtifactSpec] = {}
        if "results" in body:
            if version < 2:
                _refuse("pack version 1 may not declare results; declare version 2")
            workflow_results = parse_workflow_results(
                body["results"],
                presets={},
                where=f"{where}.results",
                validate_presets=False,
            )
        workflows[name] = Workflow(
            name=name,
            initial=workflow_initial,
            transitions=workflow_transitions,
            execution=workflow_execution,
            quality=workflow_quality,
            statuses=statuses,
            results=workflow_results,
        )
    return workflows


def _quality(raw: Any, statuses: dict[str, str]) -> dict[str, QualityRule]:
    quality = _mapping(raw, "quality")
    result: dict[str, QualityRule] = {}
    for status, raw_rule in quality.items():
        if status not in statuses:
            _refuse(f"quality names undeclared status {status!r}")
        where = f"quality.{status}"
        rule = _mapping(raw_rule, where)
        unknown = sorted(set(rule) - set(QUALITY_KEYS))
        if unknown:
            _refuse(f"{where} has unknown key(s): " + ", ".join(unknown))
        gate = rule.get("gate")
        if not isinstance(gate, str) or not _GATE_NAME.fullmatch(gate):
            _refuse(f"{where} gate must be a safe gate name")
        checks = rule.get("checks", [])
        if not isinstance(checks, list) or not all(
            isinstance(check, str) and check for check in checks
        ):
            _refuse(f"{where} checks must be a list of non-empty names")
        requires = _requirements(rule.get("requires", []), f"{where}.requires")
        result[status] = QualityRule(
            gate=gate, checks=tuple(checks), requires=requires
        )
    return result


def _requirements(raw: Any, where: str) -> tuple[ReferenceRequirement, ...]:
    if not isinstance(raw, list):
        _refuse(f"{where} must be a list")
    requirements: list[ReferenceRequirement] = []
    for position, entry in enumerate(raw):
        spot = f"{where}[{position}]"
        body = _mapping(entry, spot)
        unknown = sorted(set(body) - set(REQUIREMENT_KEYS))
        if unknown:
            _refuse(f"{spot} has unknown key(s): " + ", ".join(unknown))
        if "preset" not in body:
            _refuse(f"{spot} is missing preset")
        preset = body["preset"]
        if not isinstance(preset, str) or not preset:
            _refuse(f"{spot} preset must be a non-empty string")
        has_states = "states" in body
        has_category = "category" in body
        if has_states == has_category:
            _refuse(f"{spot} must name exactly one of states or category")
        if has_states:
            states = _string_list(body["states"], f"{spot}.states")
            if not states:
                _refuse(f"{spot} states must not be empty")
            if len(set(states)) != len(states):
                _refuse(f"{spot} states repeats a status")
            requirements.append(ReferenceRequirement(preset=preset, states=states))
            continue
        category = body["category"]
        if not isinstance(category, str) or category not in CATEGORIES:
            _refuse(
                f"{spot} category must be one of " + ", ".join(CATEGORIES)
            )
        requirements.append(ReferenceRequirement(preset=preset, category=category))
    return tuple(requirements)


def _validate_quality_requires(
    workflows: dict[str, Workflow],
    statuses: dict[str, str],
    presets: dict[str, Preset],
) -> None:
    for workflow in workflows.values():
        for status, rule in workflow.quality.items():
            for requirement in rule.requires:
                where = f"workflow {workflow.name!r} status {status!r} requires"
                preset = presets.get(requirement.preset)
                if preset is None:
                    _refuse(
                        f"{where} unknown preset {requirement.preset!r}"
                    )
                if preset.primitive != "item":
                    _refuse(
                        f"{where} preset {requirement.preset!r} is not an item preset"
                    )
                for state in requirement.states:
                    if state not in statuses:
                        _refuse(f"{where} unknown status {state!r}")
                if requirement.category is not None and requirement.category not in CATEGORIES:
                    _refuse(
                        f"{where} unknown category {requirement.category!r}"
                    )


def _execution(raw: Any, statuses: dict[str, str]) -> dict[str, dict[str, bool]]:
    execution = _mapping(raw, "execution")
    result: dict[str, dict[str, bool]] = {}
    for status, raw_flags in execution.items():
        if status not in statuses:
            _refuse(f"execution names undeclared status {status!r}")
        flags = _mapping(raw_flags, f"execution.{status}")
        for key in flags:
            if key in RENAMED_EXECUTION_KEYS:
                _refuse(
                    f"execution.{status}.{key} was renamed "
                    f"{RENAMED_EXECUTION_KEYS[key]!r}; run rail ops upgrade"
                )
            if key in REMOVED_EXECUTION_KEYS:
                _refuse(f"execution.{status}.{key} was removed; run rail ops upgrade")
        unknown = sorted(set(flags) - set(EXECUTION_KEYS))
        if unknown:
            _refuse(f"execution.{status} has unknown key(s): " + ", ".join(unknown))
        values: dict[str, bool] = {}
        for key, value in flags.items():
            if not isinstance(value, bool):
                _refuse(f"execution.{status}.{key} must be true or false")
            values[key] = value
        result[status] = values
    return result


def _check_loop_version(presets: dict[str, Preset], version: int) -> None:
    """A pack version before 3 may not declare loops."""
    if version >= 3:
        return
    loops = sorted(name for name, preset in presets.items() if preset.primitive == "loop")
    if loops:
        _refuse(
            "loop presets need pack version 3: " + ", ".join(loops)
        )


def _check_active_initial(
    presets: dict[str, Preset],
    workflows: dict[str, Workflow],
    statuses: dict[str, str],
) -> None:
    """A version 3 executable leaf may not be born in an active state."""
    for preset in presets.values():
        if preset.primitive != "item" or preset.container is True:
            continue
        workflow = workflows[preset.workflow]
        if statuses.get(workflow.initial) == "active":
            _refuse(
                f"preset {preset.name!r} starts in active status "
                f"{workflow.initial!r}; a version 3 executable leaf must start "
                "outside an active state"
            )


def _preset(
    name: str, raw: Any, workflows: dict[str, Workflow], *, version: int
) -> Preset:
    entry = _mapping(raw, f"preset {name!r}")
    unknown = sorted(set(entry) - set(PRESET_KEYS))
    if unknown:
        _refuse(f"preset {name!r} has unknown key(s): " + ", ".join(unknown))
    if "primitive" not in entry:
        _refuse(f"preset {name!r} is missing primitive")
    primitive = entry["primitive"]
    if not isinstance(primitive, str) or primitive not in PRIMITIVES:
        _refuse(f"preset {name!r} has unknown primitive {primitive!r}")
    if primitive == "loop" and version < 3:
        _refuse(
            f"preset {name!r} is a loop preset; loop presets need pack version 3"
        )
    fixed = BOT_PRESETS.get(name)
    if fixed is not None and primitive != fixed:
        _refuse(
            f"preset {name!r} is fixed engine vocabulary: it is a {fixed} preset, "
            f"not {primitive!r}"
        )
    workflow = entry.get("workflow", "default")
    if not isinstance(workflow, str) or workflow not in workflows:
        _refuse(f"preset {name!r} names unknown workflow {workflow!r}")
    container = entry.get("container")
    if container is not None and not isinstance(container, bool):
        _refuse(f"preset {name!r} container must be true, false or null")
    if container is not None and primitive != "item":
        _refuse(f"preset {name!r} container is only valid on an item preset")
    tags = _string_list(entry.get("tags", []), f"preset {name!r} tags")
    fields = _fields(entry.get("fields", {}), name)
    required = _required(entry.get("required", []), name, primitive)
    defaults = _defaults(entry.get("defaults", {}), name, required, fields)
    template = entry.get("template", DEFAULT_TEMPLATE.format(primitive=primitive))
    if not isinstance(template, str) or not template:
        _refuse(f"preset {name!r} template must be a non-empty string")
    template = relative_path(template, f"preset {name!r} template")
    return Preset(
        name=name,
        primitive=primitive,
        tags=tags,
        fields=fields,
        template=template,
        required=required,
        defaults=defaults,
        workflow=workflow,
        container=container,
    )


def _required(raw: Any, preset: str, primitive: str) -> tuple[str, ...]:
    names = _string_list(raw, f"preset {preset!r} required")
    if len(set(names)) != len(names):
        _refuse(f"preset {preset!r} required repeats a field")
    reserved = reserved_fields(primitive)
    for name in names:
        if not _FIELD_NAME.fullmatch(name):
            _refuse(f"preset {preset!r} required has a malformed field {name!r}")
        if name in reserved:
            _refuse(f"preset {preset!r} required names reserved field {name!r}")
    return names


def _defaults(
    raw: Any,
    preset: str,
    required: tuple[str, ...],
    fields: dict[str, tuple[str, ...]],
) -> dict[str, Any]:
    defaults = _mapping(raw, f"preset {preset!r} defaults")
    missing = sorted(set(defaults) - set(required))
    if missing:
        _refuse(
            f"preset {preset!r} defaults field(s) that are not required: "
            + ", ".join(missing)
        )
    for name, value in defaults.items():
        if isinstance(value, bool):
            continue
        if isinstance(value, str):
            if not value:
                _refuse(f"preset {preset!r} default {name!r} must not be empty")
        elif isinstance(value, (int, float)):
            if not math.isfinite(value):
                _refuse(f"preset {preset!r} default {name!r} must be finite")
        else:
            _refuse(
                f"preset {preset!r} default {name!r} must be a JSON scalar"
            )
        allowed = fields.get(name)
        if allowed is not None and value not in allowed:
            _refuse(
                f"preset {preset!r} default {name!r} is outside its declared enum"
            )
    return dict(defaults)


def _fields(raw: Any, preset: str) -> dict[str, tuple[str, ...]]:
    fields = _mapping(raw, f"preset {preset!r} fields")
    return {
        name: _string_list(values, f"preset {preset!r} field {name!r}")
        for name, values in fields.items()
    }


def _policy(raw: Any) -> dict[str, Any]:
    policy = _mapping(raw, "policy")
    if "retries" in policy:
        _refuse("policy key 'retries' was removed; run rail ops upgrade")
    unknown = sorted(set(policy) - set(PACK_POLICY_KEYS) - {"code_graph"})
    if unknown:
        _refuse("unknown policy key(s): " + ", ".join(unknown))
    if "stuck_hours" not in policy:
        _refuse("pack.yaml policy is missing stuck_hours")

    stuck_hours = policy["stuck_hours"]
    if isinstance(stuck_hours, bool) or not isinstance(stuck_hours, (int, float)):
        _refuse("policy stuck_hours must be a number")
    if not math.isfinite(stuck_hours) or stuck_hours < 0:
        _refuse("policy stuck_hours must be finite and non-negative")

    result: dict[str, Any] = {"stuck_hours": stuck_hours}
    if "measurement_min_runs" in policy:
        minimum = policy["measurement_min_runs"]
        if isinstance(minimum, bool) or not isinstance(minimum, int):
            _refuse("policy measurement_min_runs must be an integer")
        if minimum < DEFAULT_MEASUREMENT_MIN_RUNS:
            _refuse(
                "policy measurement_min_runs must be at least "
                f"{DEFAULT_MEASUREMENT_MIN_RUNS}"
            )
        result["measurement_min_runs"] = minimum
    if "code_graph" in policy:
        choice = policy["code_graph"]
        if choice not in PACK_CODE_GRAPH_CHOICES:
            _refuse(
                "policy code_graph must be one of: " + ", ".join(PACK_CODE_GRAPH_CHOICES)
            )
        result["code_graph"] = choice
    return result


def _string_list(raw: Any, what: str) -> tuple[str, ...]:
    if not isinstance(raw, list):
        _refuse(f"{what} must be a list of strings")
    values: list[str] = []
    for value in raw:
        if not isinstance(value, str) or not value:
            _refuse(f"{what} must contain non-empty strings")
        values.append(value)
    return tuple(values)


def _check_name(name: Any) -> None:
    if not isinstance(name, str) or not name:
        _refuse("pack name must be a non-empty string")
    if not _PACK_NAME.fullmatch(name):
        _refuse(f"invalid pack name {name!r}")


def _mapping(value: Any, what: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        _refuse(f"{what} must be a mapping")
    for key in value:
        if not isinstance(key, str) or not key:
            _refuse(f"{what} keys must be non-empty strings")
    return value


def _read_text(source: Any, label: str = "pack.yaml") -> str:
    try:
        return source.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        _refuse(f"{label} is not valid UTF-8: {exc}")
    except OSError as exc:
        _refuse(f"cannot read {label}: {exc}")


_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def _strict_yaml(text: str, label: str = "pack.yaml") -> Any:
    try:
        node = yaml.compose(text, Loader=_LOADER)
    except yaml.YAMLError:
        _refuse(f"{label} is not valid YAML")
    if node is not None:
        _reject_duplicate_keys(node, label)
    return load_yaml(text)


def _reject_duplicate_keys(node: Any, label: str = "pack.yaml") -> None:
    if isinstance(node, yaml.MappingNode):
        seen: set[tuple[str, str]] = set()
        for key_node, value_node in node.value:
            if isinstance(key_node, yaml.ScalarNode):
                marker = (key_node.tag, key_node.value)
                if marker in seen:
                    _refuse(f"{label} repeats the key {key_node.value!r}")
                seen.add(marker)
            _reject_duplicate_keys(value_node, label)
    elif isinstance(node, yaml.SequenceNode):
        for item in node.value:
            _reject_duplicate_keys(item, label)


def _refuse(message: str) -> NoReturn:
    raise ModelError("VALIDATION_FAILED", message)
