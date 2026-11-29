# kicadstamp/tree_import.py
"""Import a TREE from another profile — with its CLOSURE — into the open one.

Т2 of plan_2026_11_29_import_trees_with_sheet_map (п.2, п.7, п.8 and Д1 of the
Ч0 acceptance). One tree is the unit: everything without which it cannot stand
comes with it, and nothing else does.

CLOSURE, by node kind (`trees.KINDS`):

  placement   -> entities              coordinate -> coordinate_placements
  point       -> points                net_trace  -> net_traces (by identity:
                                                       `name`, else `net`)
  module      -> ANOTHER TREE by name: a hand-written tree, OR an INSTANCE name
                 (then the declaration comes too, AND its template, and the
                 declaration's `root` entity), recursively;
  mount / copper / component / external  -> no record (local names).

Plus: the Cells of every copied Entity with their nested Cells (the ONE walk of
`profile_copy._collect_cell_closure`), the points the anchors and the copied
points/coordinate placements chain to, and every record an instance's own anchor
names. A node kind the import does not handle refuses the WHOLE tree with one
line naming tree and kind — never a partial write.

COLLISIONS are `profile_copy.copy_items`': `on_collision` gets the summary and
answers "overwrite" / "skip" / None (cancel); without a callback ANY collision
is a clear refusal and nothing is written. Two rules on top of that:

  * Д1 — an OVERWRITE keeps the TARGET record's `uuid`: the content comes from
    the source, the identity stays the target's, so a tree of the target that
    references that record (by `ref_uuid`) keeps loading;
  * a record a tree of the TARGET already PLACES refuses the imported tree
    (one record — one node per file). Overwrite does not help there: it would
    still be two nodes on one record;
  * a SOURCE uuid the target already owns under ANOTHER name is refused: the
    writer matches list entries by uuid first, so it would silently replace that
    foreign record.

After the decision every format-3 reference in the payload is re-pointed BY NAME
to the uuid the record has in the target once the write is done (Ч0 п.2) — the
`_f3_refs` table is the authority, so a tree anchor, a node's `ref_uuid`, an
instance's `root.ref_uuid`, a copied Cell's nested `cell_uuid` and a Point's
`anchor_point_uuid` all travel the same path. That is what makes a "skip" (the
target keeps ITS record with ITS uuid) load instead of dangling. A reference
into a section the import does NOT carry (an Entity's `imprint`) resolves only
if the target already has that record; otherwise the tree is refused, naming the
record — those sections are deliberately outside the closure.

Everything is decided BEFORE the first write: a refusal leaves the target file
byte-identical, exactly like `copy_items`. `transform` is the hook Т3 uses for
the sheet map and the net rewrite; it must not RENAME a record (identity is what
`refix` is keyed by). With no transform the records are copied verbatim, apart
from the uuid rules above.
"""
from __future__ import annotations

import copy
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from .config.format3 import _F3_RECORD_SECTIONS, _f3_refs
from .config.profile_copy import _collect_cell_closure, _load_source
from .config_writer import merge_write, upsert_list_entry
from .config_working_set import format3_stamp_disabled
from .exceptions import ValidationError, format_fatal_error
from .i18n import _

logger = logging.getLogger(__name__)

DICT_SECTIONS = ("cells", "points")
LIST_SECTIONS = ("entities", "trees", "tree_instances", "net_traces",
                 "coordinate_placements")
SECTIONS = DICT_SECTIONS + LIST_SECTIONS

# tree-node kind -> the section its `ref` names a record in.
NODE_SECTION = {"placement": "entities", "coordinate": "coordinate_placements",
                "point": "points", "net_trace": "net_traces"}
LOCAL_KINDS = frozenset({"mount", "copper", "component", "external"})
# a record that names ANOTHER record of the closure by property (not by uuid).
CHAIN_FIELD = {"points": "anchor_point", "coordinate_placements": "anchor_point"}

_SECTION_LABEL = {
    "cells": _("cell"), "points": _("point"), "entities": _("entity"),
    "trees": _("tree"), "tree_instances": _("tree instance"),
    "net_traces": _("net_traces record"),
    "coordinate_placements": _("coordinate placement"),
}


def record_identity(record: dict) -> Optional[str]:
    """The identity of ONE list entry: `name`, else a net_traces record's `net`
    (the same rule `link_trees`/`net_trace_effective_name` use)."""
    if not isinstance(record, dict):
        return None
    return record.get("name") or record.get("net")


def _entries(data: dict, section: str) -> dict:
    """{identity: record} for ONE section of a raw (include-resolved) dict."""
    raw = data.get(section)
    if isinstance(raw, dict):
        return {name: entry for name, entry in raw.items()
                if isinstance(entry, dict)}
    out: dict = {}
    for entry in raw or []:
        if isinstance(entry, dict):
            identity = record_identity(entry)
            if identity is not None:
                out.setdefault(identity, entry)
    return out


def _uuid_of(record) -> Optional[str]:
    return record.get("uuid") if isinstance(record, dict) else None


def _fatal(message: str, detail: str) -> ValidationError:
    return ValidationError(format_fatal_error(message, [detail]))


# ── closure ────────────────────────────────────────────────────────────────

def tree_closure(data: dict, tree_names: list[str]) -> dict[str, list[str]]:
    """Every name the given trees need, per section, in discovery order.

    Raises ONE ValidationError (naming the tree and the offending node) for a
    node kind the import does not handle, or a name the source does not hold.
    """
    index = {section: _entries(data, section) for section in SECTIONS}
    trees = index["trees"]
    instances = index["tree_instances"]
    out: dict[str, list[str]] = {section: [] for section in SECTIONS}
    seen_trees: set[str] = set()
    seen_instances: set[str] = set()

    def add(section: str, name: str, tree: str) -> None:
        record = index[section].get(name) if name is not None else None
        if record is None:
            raise _fatal(
                _("cannot import tree {tree!r}: node {ref!r} names no {section} "
                  "record of the source").format(tree=tree, ref=name,
                                                 section=_SECTION_LABEL[section]),
                _("the source profile is missing that record — fix the source, or "
                  "import a tree whose closure is complete"))
        if name not in out[section]:
            out[section].append(name)
        if section == "entities":
            cell = record.get("cell")
            if cell:
                for nested in _collect_cell_closure(data, cell):
                    if nested not in out["cells"]:
                        out["cells"].append(nested)
        chained = record.get(CHAIN_FIELD.get(section, ""))
        if chained:
            add("points", chained, tree)

    def walk_anchor(anchor, tree: str) -> None:
        if isinstance(anchor, dict) and anchor.get("point"):
            add("points", anchor["point"], tree)

    def add_instance(name: str) -> None:
        if name in seen_instances:
            return
        seen_instances.add(name)
        out["tree_instances"].append(name)
        declaration = instances[name]
        walk_anchor(declaration.get("anchor"), name)
        root = declaration.get("root")
        if isinstance(root, dict) and root.get("ref"):
            add("entities", root["ref"], name)
        template = declaration.get("template")
        if template:
            add_tree(template)

    def add_tree(name: str) -> None:
        if name in instances:
            add_instance(name)
            return
        if name in seen_trees:
            return
        tree = trees.get(name)
        if tree is None:
            raise _fatal(
                _("cannot import tree {tree!r}: the source has no such tree")
                .format(tree=name),
                _("pick a tree of the source profile — an instance name is "
                  "resolved through its template"))
        seen_trees.add(name)
        out["trees"].append(name)
        walk_anchor(tree.get("anchor"), name)
        walk_nodes(tree.get("nodes"), name)

    def walk_nodes(nodes, tree: str) -> None:
        for node in nodes or []:
            if not isinstance(node, dict):
                continue
            kind = node.get("kind")
            ref = node.get("ref")
            if kind == "module":
                if ref in instances:
                    add_instance(ref)
                else:
                    add_tree(ref)
            elif kind in NODE_SECTION:
                add(NODE_SECTION[kind], ref, tree)
            elif kind in LOCAL_KINDS:
                pass
            else:
                raise _fatal(
                    _("cannot import tree {tree!r}: node {ref!r} has kind "
                      "{kind!r}, which the import does not handle").format(
                          tree=tree, ref=ref, kind=kind),
                    _("only placement / coordinate / point / net_trace / "
                      "module / mount / copper / component nodes can travel — "
                      "take that node out of the template first"))
            walk_anchor(node.get("anchor"), tree)
            walk_nodes(node.get("children"), tree)

    for name in tree_names:
        add_tree(name)
    return out


# ── the plan: collisions, uuid rules, reference re-pointing ────────────────

@dataclass
class ImportPlan:
    """What will be written, decided entirely from two raw dicts. `payload` is
    {section: {identity: record}}; `refix` is {(section, identity): uuid} — the
    uuid the record will have in the target once the write is done."""
    closure: dict[str, list[str]]
    payload: dict[str, dict[str, dict]] = field(default_factory=dict)
    collisions: dict[str, list[str]] = field(default_factory=dict)
    refix: dict[tuple[str, str], Optional[str]] = field(default_factory=dict)

    @property
    def written(self) -> dict[str, list[str]]:
        return {section: list(records)
                for section, records in self.payload.items()}

    def as_graph(self) -> dict:
        """The payload in the CONFIG-DICT shape (list sections as lists) — the
        shape `format3._f3_refs` and the writer's section primitives speak."""
        return {section: (dict(records) if section in DICT_SECTIONS
                          else list(records.values()))
                for section, records in self.payload.items() if records}


def _tree_refs(tree: dict) -> list[tuple[str, str]]:
    """(section, identity) for every record node of ONE tree, anchors' points
    included — the "what this tree places / names" list."""
    refs: list[tuple[str, str]] = []

    def anchor(anchor_node) -> None:
        if isinstance(anchor_node, dict) and anchor_node.get("point"):
            refs.append(("points", anchor_node["point"]))

    def walk(nodes) -> None:
        for node in nodes or []:
            if not isinstance(node, dict):
                continue
            kind = node.get("kind")
            if kind in NODE_SECTION:
                refs.append((NODE_SECTION[kind], node.get("ref")))
            anchor(node.get("anchor"))
            walk(node.get("children"))

    anchor(tree.get("anchor"))
    walk(tree.get("nodes"))
    return refs


def _placed_by_target(target_data: dict) -> dict[tuple[str, str], str]:
    """(section, identity) -> the target tree that already places it."""
    owners: dict[tuple[str, str], str] = {}
    for name, tree in _entries(target_data, "trees").items():
        for section, identity in _tree_refs(tree):
            if identity is not None:
                owners.setdefault((section, identity), name)
    return owners


def _refuse_placed_by_target(source_trees: dict, target_data: dict,
                             closure: dict) -> None:
    placed = _placed_by_target(target_data)
    for tree_name in closure["trees"]:
        for section, identity in _tree_refs(source_trees[tree_name]):
            owner = placed.get((section, identity))
            if owner is not None and owner != tree_name:
                raise _fatal(
                    _("cannot import tree {tree!r}: its node {ref!r} is already "
                      "placed by the target's tree {other!r}").format(
                          tree=tree_name, ref=identity, other=owner),
                    _("one record may have only ONE node in the whole profile — "
                      "import a tree that does not reuse that record, or remove "
                      "the target's node first"))


def _collisions(closure: dict, target: dict) -> dict[str, list[str]]:
    return {section: [name for name in closure[section]
                      if name in target[section]]
            for section in SECTIONS}


def _seeded_refix(target_data: dict) -> dict[tuple[str, str], Optional[str]]:
    """{(section, identity): target uuid} over EVERY format-3 record section —
    so a reference to a record the import does not carry (an Entity's imprint)
    resolves when the target has it."""
    refix: dict[tuple[str, str], Optional[str]] = {}
    for section in _F3_RECORD_SECTIONS:
        for name, record in _entries(target_data, section).items():
            refix[(section, name)] = _uuid_of(record)
    return refix


def _refuse_uuid_conflicts(plan: ImportPlan, target_data: dict) -> None:
    """A source uuid the target already owns under ANOTHER name would make the
    list-section writer replace that foreign record silently."""
    owners: dict[str, tuple[str, str]] = {}
    for section in _F3_RECORD_SECTIONS:
        for name, record in _entries(target_data, section).items():
            uuid = _uuid_of(record)
            if uuid:
                owners.setdefault(uuid, (section, name))
    for section in SECTIONS:
        for name, record in plan.payload[section].items():
            owner = owners.get(_uuid_of(record) or "")
            if owner is not None and owner != (section, name):
                raise _fatal(
                    _("cannot import {label} {name!r}: its uuid is already used "
                      "by the target's {other_section} {other!r}").format(
                          label=_SECTION_LABEL[section], name=name,
                          other_section=owner[0], other=owner[1]),
                    _("a copy would silently replace that record — take the "
                      "record out of the target, or import a different one"))


def _repoint_payload(plan: ImportPlan) -> None:
    """Every format-3 reference of the payload re-pointed BY NAME to the uuid
    the record has in the target graph after the write (Ч0 п.2)."""
    for ref in _f3_refs(plan.as_graph()):
        name = ref.holder.get(ref.name_field)
        if name is None:
            continue
        resolved = plan.refix.get((ref.target, name))
        if resolved is None:
            raise _fatal(
                _("{label} references a {section} {name!r} that neither the "
                  "import nor the target carries").format(
                      label=ref.label, section=ref.target, name=name),
                _("sections outside a tree's closure (imprints and the other "
                  "free-form records) do not travel — import that record on its "
                  "own first, or take the reference out of the source"))
        ref.holder[ref.uuid_field] = resolved


def _preflight(source_data: dict, target_data: dict, tree_names: list[str]
               ) -> tuple[dict, dict, dict]:
    """(closure, collisions, source entries) — every refusal that precedes the
    collision question, so a probe never asks before it can answer."""
    closure = tree_closure(source_data, tree_names)
    source = {section: _entries(source_data, section) for section in SECTIONS}
    target = {section: _entries(target_data, section) for section in SECTIONS}
    _refuse_placed_by_target(source["trees"], target_data, closure)
    return closure, _collisions(closure, target), source


def _refuse_collisions(collisions: dict, decision: Optional[str]) -> None:
    if not any(collisions.values()):
        return
    if decision is None:
        section, name = next((s, names[0]) for s, names in collisions.items()
                             if names)
        raise _fatal(
            _("{label} {name!r} already exists in the target profile").format(
                label=_SECTION_LABEL[section], name=name),
            _("an existing entry with this name is already reachable in the "
              "target's include: graph — import was refused, nothing was "
              "written. Rename or delete the existing entry, or pick a "
              "different source entry"))
    if decision not in ("overwrite", "skip"):
        raise _fatal(
            _("invalid collision decision {decision!r}").format(decision=decision),
            _("expected 'overwrite', 'skip' or None (cancel)"))


def plan_import(source_data: dict, target_data: dict,
                tree_names: list[str],
                decision: Optional[str] = None) -> ImportPlan:
    """Closure + collisions + the records as they will be written. Pure: it
    reads two raw dicts and touches neither file."""
    closure, collisions, source = _preflight(source_data, target_data, tree_names)
    _refuse_collisions(collisions, decision)
    target = {section: _entries(target_data, section) for section in SECTIONS}

    plan = ImportPlan(closure=closure, collisions=collisions)
    plan.refix = _seeded_refix(target_data)
    for section in SECTIONS:
        records: dict[str, dict] = {}
        for name in closure[section]:
            if decision == "skip" and name in target[section]:
                continue          # the target keeps ITS record — refix already says so
            record = copy.deepcopy(source[section][name])
            if decision == "overwrite" and name in target[section]:
                kept = _uuid_of(target[section][name])
                if kept:
                    record["uuid"] = kept         # Д1: identity stays the target's
            records[name] = record
            uuid = _uuid_of(record)
            if uuid:
                plan.refix[(section, name)] = uuid
            else:
                plan.refix.pop((section, name), None)
        plan.payload[section] = records

    _refuse_uuid_conflicts(plan, target_data)
    _repoint_payload(plan)
    return plan


# ── writing ────────────────────────────────────────────────────────────────

def _write_sections(target: Path, plan: ImportPlan) -> None:
    for section in DICT_SECTIONS:
        records = plan.payload.get(section) or {}
        if records:
            merge_write(target, {section: records}, section=section)
    for section in LIST_SECTIONS:
        for record in (plan.payload.get(section) or {}).values():
            upsert_list_entry(target, section, record, key_fn=record_identity)


def import_trees(source_path: Any, tree_names: list[str], target_path: Any,
                 target_root: Optional[Path] = None,
                 on_collision: Optional[Callable[[dict], Optional[str]]] = None,
                 transform: Optional[Callable[[ImportPlan], ImportPlan]] = None
                 ) -> ImportPlan:
    """Copy the given trees (and their closure) from `source_path` into
    `target_path`, atomically with respect to every REFUSAL: nothing is written
    before the closure, the collisions and the unhandled kinds are resolved."""
    if not tree_names:
        raise _fatal(_("no tree selected"),
                     _("tick at least one tree of the source profile"))
    source_data = _load_source(source_path)
    target = Path(target_path)
    target_data = _load_source(target) if target.exists() else {}

    decision = None
    if on_collision is not None:
        _closure, collisions, _source = _preflight(
            source_data, target_data, tree_names)
        if any(collisions.values()):
            decision = on_collision(collisions)
            if decision is None:
                raise _fatal(
                    _("Import cancelled — existing entries were left unchanged"),
                    _("nothing was written"))
    plan = plan_import(source_data, target_data, tree_names, decision)
    if transform is not None:
        plan = transform(plan)

    with format3_stamp_disabled():
        _write_sections(target, plan)

    if target_root is not None:
        from .config.format_version import current_format

        if current_format() >= 3:
            from .config.loader import load_config

            try:
                load_config(str(Path(target_root)))
            except Exception as error:  # noqa: BLE001 — any load failure fails it
                raise _fatal(
                    _("the imported trees do not load in the target: {error}")
                    .format(error=error),
                    _("the target {path} was written — fix the source or the "
                      "target").format(path=target_root)) from error
    logger.info(_(
        "imported {trees} tree(s) from {source}: {records}").format(
            trees=len(plan.payload.get("trees") or {}),
            source=source_path,
            records=", ".join(
                f"{len(plan.payload[s])} {s}" for s in SECTIONS
                if plan.payload.get(s))))
    return plan
