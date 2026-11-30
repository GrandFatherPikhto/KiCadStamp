# kicadstamp/tree_import.py
"""Import a TREE from another profile — with its CLOSURE — into the open one.

Т2/Т2а of plan_2026_11_29_import_trees_with_sheet_map (п.2, п.7, п.8 and Д1 of
the Ч0 acceptance; Н1–Н4 of the Codex acceptance). One tree is the unit:
everything without which it cannot stand comes with it, and nothing else does.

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
names. An anchor POINT is a dependency, never a placement: two trees may stand
on the same `Origin` (Н4). An explicit `kind=point` NODE is a placement. A node
kind the import does not handle refuses the whole tree with one line.

READ — three different views, each from its owner:
  * the SOURCE is read by `profile_copy._load_source` (include-resolved, lifted
    per file, NEVER the working set, never `load_config`);
  * the TARGET is read by `loader.resolved_graph(root)` — the same function the
    GUI's own «as it will be after the write» checks use: it reads through
    `cached_file_read` (so the UNSAVED working set is what we see, Н3), resolves
    includes the same way, and runs the format-3 graph checks — WITHOUT the
    on-disk format upgrade `load_config` performs;
  * the OWNER of each record (which FILE defines it) comes from
    `includes.walk_include_tree` + `cached_file_read`, so an overwrite updates
    the record where the target defines it instead of appending a duplicate to
    the destination (Н2).

The ROOT must exist to be read at all — on disk, or in the working set while it
is ENABLED (`_target_root_present`, the same visibility rule `forced()` gives the
readers). A missing root is an EXPLICIT refusal before anything is staged (Н5):
with no graph there is no owner map, no collision set and no future state to
validate, so «no root» must never read as «nothing to check».

PLAN — closure + collisions. Collisions follow `profile_copy.copy_items`
(overwrite / skip / cancel; without a callback any collision is a refusal), and
`trees` shares ONE namespace with `tree_instances` (an instance materializes a
tree of its name — loader.py checks the generated set), so a tree named like a
declaration is refused even with overwrite: the other side is not a record the
import writes (Н1). Two more rules:

  * Д1 — an OVERWRITE keeps the TARGET record's `uuid`;
  * a record a tree of the TARGET already PLACES refuses the imported tree (one
    record — one node per file); a source uuid the target owns under ANOTHER
    name refuses too (the writer matches list entries by uuid first).

After the decision every format-3 reference of the payload is re-pointed BY NAME
to the record's uuid in the target graph (`_f3_refs` is the authority), which is
what makes a "skip" load instead of dangling.

PUBLISH — validate the FUTURE state with the REAL loader, then commit:
  1. snapshot the working set (`ConfigWorkingSet.capture`);
  2. stage the records into the overlay (`forced()` makes it visible to every
     reader) — the update primitives are the writer's own;
  3. `load_config(root)` over that overlay: ANY refusal restores the snapshot and
     re-raises, so a refusal leaves neither bytes nor staged changes (Н1, Н3);
  4. success: with the set ON (the GUI) the records STAY staged — the docks
     redraw and the user's Save publishes them (Д3); with the set OFF (CLI and
     the cells) the same validated bytes are written through `write_config_file`.

`transform` is the hook Т3 uses for the sheet map and the net rewrite; it must
not RENAME a record (identity is what `refix` is keyed by).
"""
from __future__ import annotations

import copy
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from .config.format3 import _F3_RECORD_SECTIONS, _f3_refs
from .config.includes import _load_config_file, walk_include_tree
from .config.loader import load_config, resolved_graph
from .config.profile_copy import _collect_cell_closure, _load_source
from .config_writer import merge_write, upsert_list_entry, write_config_file
from .config_working_set import WORKING_SET, format3_stamp_disabled
from .exceptions import ValidationError, format_fatal_error
from .i18n import _
from .utils.file_cache import cached_file_read

logger = logging.getLogger(__name__)

DICT_SECTIONS = ("cells", "points")
LIST_SECTIONS = ("entities", "trees", "tree_instances", "net_traces",
                 "coordinate_placements")
SECTIONS = DICT_SECTIONS + LIST_SECTIONS

# tree-node kind -> the section its `ref` names a record in. These are the
# PLACEMENTS; an anchor's `point` is a dependency and is handled separately.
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


def _placements(tree: dict) -> list[tuple[str, str]]:
    """(section, identity) for every record a tree PLACES — its nodes of a
    record kind, nested ones included.

    An anchor's `point` is NOT here: it is a dependency of the closure, shared
    freely (Н4). A `kind=point` NODE is a placement and is listed like any other
    node of a record kind."""
    refs: list[tuple[str, str]] = []

    def walk(nodes) -> None:
        for node in nodes or []:
            if not isinstance(node, dict):
                continue
            kind = node.get("kind")
            if kind in NODE_SECTION:
                refs.append((NODE_SECTION[kind], node.get("ref")))
            walk(node.get("children"))

    walk(tree.get("nodes"))
    return refs


def _placed_by_target(target_data: dict) -> dict[tuple[str, str], str]:
    """(section, identity) -> the target tree that already places it."""
    owners: dict[tuple[str, str], str] = {}
    for name, tree in _entries(target_data, "trees").items():
        for section, identity in _placements(tree):
            if identity is not None:
                owners.setdefault((section, identity), name)
    return owners


def _refuse_placed_by_target(source_trees: dict, target_data: dict,
                             closure: dict) -> None:
    placed = _placed_by_target(target_data)
    for tree_name in closure["trees"]:
        for section, identity in _placements(source_trees[tree_name]):
            owner = placed.get((section, identity))
            if owner is not None and owner != tree_name:
                raise _fatal(
                    _("cannot import tree {tree!r}: its node {ref!r} is already "
                      "placed by the target's tree {other!r}").format(
                          tree=tree_name, ref=identity, other=owner),
                    _("one record may have only ONE node in the whole profile — "
                      "import a tree that does not reuse that record, or remove "
                      "the target's node first"))


def _refuse_namespace_clash(closure: dict, target: dict) -> None:
    """`trees` and `tree_instances` share ONE name space: an instance materializes
    a tree of its own name (loader.py checks the generated set). Overwrite cannot
    fix such a clash — the other side is not a record this import writes."""
    clash = sorted(set(closure["trees"]) & set(target["tree_instances"]))
    clash += sorted(set(closure["tree_instances"]) & set(target["trees"]))
    if clash:
        name = clash[0]
        raise _fatal(
            _("cannot import: {name!r} is a tree on one side and a tree "
              "instance declaration on the other").format(name=name),
            _("an instance materializes a tree of its own name, so both would "
              "produce the same tree — rename one of them first"))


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
    _refuse_namespace_clash(closure, target)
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
    reads two dicts and touches neither file. `target_data` must be the target's
    RESOLVED graph (`loader.resolved_graph`), so the collision set is what the
    GUI sees, unsaved edits included."""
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


# ── target views: the graph, the files, the owners ────────────────────────

def _target_root_present(root: Path) -> bool:
    """Is the target's root there to be READ? Two places count, and
    `Path.exists()` alone is not the question (Н5):

      * on disk;
      * staged in the working set WHILE IT IS ENABLED — exactly when
        `cached_file_read` serves it to every reader (the `forced()` contract),
        so a not-yet-Saved root is a graph the loader and the writer both see.

    With the set off the overlay is invisible to the readers, so a root that
    lives only there cannot be read consistently and is NOT present. A missing
    root used to read as «nothing to check» — an empty file set, an empty target
    dict and a skipped loader, i.e. an import into an unvalidated graph. No
    graph means no owner map, no collision set and no future state, so the only
    honest answer is a refusal BEFORE anything is staged."""
    if root.exists():
        return True
    return bool(WORKING_SET.enabled
                and WORKING_SET.staged_content(str(root.resolve())) is not None)


def _graph_files(root: Path) -> set[Path]:
    """Every distinct file of the target's include: graph, by resolved path."""
    if not _target_root_present(root):
        return set()
    files: set[Path] = set()

    def walk(node) -> None:
        resolved = node.path.resolve()
        if resolved in files:
            return
        files.add(resolved)
        for child in node.children:
            walk(child)

    walk(walk_include_tree(str(root)))
    return files


def _read_target(root: Path) -> dict:
    """The target's resolved graph — the view `resolved_graph` gives the GUI
    (working set honoured, format-3 checks run, NO on-disk upgrade)."""
    if not _target_root_present(root):
        return {}
    return resolved_graph(str(root))


def _owners(root: Path) -> dict[str, dict[str, Path]]:
    """{section: {identity: the file that DEFINES it}} over the whole target
    graph (Н2). Each file is read through `cached_file_read`, the one read
    chokepoint that honours the working set, so an overwrite lands on the record
    the user is looking at — even before Save. A diamond contributes its file
    once.

    The FILE SET comes from `walk_include_tree`, which parses the include: graph
    off the disk: a staged edit to `include:` itself is not reflected here (the
    import never adds include entries, so that gap cannot hide a record the
    import would have to overwrite — it is documented, not fixed)."""
    owners: dict[str, dict[str, Path]] = {section: {} for section in SECTIONS}
    if not _target_root_present(root):
        return owners
    seen: set[Path] = set()

    def walk(node) -> None:
        resolved = node.path.resolve()
        if resolved in seen:
            return
        seen.add(resolved)
        data = cached_file_read(node.path, _load_config_file)
        for section in SECTIONS:
            for name in _entries(data, section):
                owners[section].setdefault(name, node.path)
        for child in node.children:
            walk(child)

    walk(walk_include_tree(str(root)))
    return owners


def _routes(plan: ImportPlan, owners: dict, destination: Path,
            target_data: dict) -> dict[tuple[Path, str], dict[str, dict]]:
    """{(file, section): {identity: record}} — EVERY record to the file that
    must receive it.

    An overwritten record goes to the file that already defines it (Н2); a new
    one goes to `destination`. A name the target holds but NO file defines (the
    loader materialized it from a `sheet_templates` record) cannot be overwritten
    at all — refusal, before any write."""
    routes: dict[tuple[Path, str], dict[str, dict]] = {}
    for section in SECTIONS:
        known = _entries(target_data, section)
        for name, record in plan.payload[section].items():
            owner = owners[section].get(name)
            if owner is None and name in known:
                raise _fatal(
                    _("cannot overwrite {label} {name!r}: no file of the target "
                      "defines it").format(label=_SECTION_LABEL[section],
                                           name=name),
                    _("the target MATERIALIZES that record from a template, so "
                      "an import cannot replace it — edit the template instead"))
            path = owner or destination
            routes.setdefault((path, section), {})[name] = record
    return routes


def _stage(routes: dict) -> None:
    """Write the routes through the writer's own primitives. Under `forced()`
    they land in the working set, never on disk."""
    for (path, section), records in routes.items():
        if section in DICT_SECTIONS:
            merge_write(path, {section: records}, section=section)
        else:
            for record in records.values():
                upsert_list_entry(path, section, record, key_fn=record_identity)


def _publish(routes: dict) -> None:
    """Commit the staged files to disk — the CLI/cell path only (Д3: the GUI
    leaves them staged and the user's Save publishes them). Exactly the bytes the
    loader validated, so the checked text is the written text."""
    for path in sorted({path for path, _section in routes}, key=str):
        staged = WORKING_SET.staged_content(str(Path(path).resolve()))
        if staged is not None:
            write_config_file(Path(path), staged)


# ── the entry point ────────────────────────────────────────────────────────

def import_trees(source_path: Any, tree_names: list[str], target_path: Any,
                 target_root: Optional[Path] = None,
                 on_collision: Optional[Callable[[dict], Optional[str]]] = None,
                 transform: Optional[Callable[[ImportPlan], ImportPlan]] = None
                 ) -> ImportPlan:
    """Copy the given trees (and their closure) from `source_path` into the
    open profile.

    `target_root` defaults to `target_path` (Н1: the guard never needs to be
    asked for). `target_path` is the DESTINATION FILE for new records; it must
    belong to the target's include: graph. Refusals — of the plan, of the
    routing, or of the loader over the staged future — leave the target exactly
    as it was: same bytes, same staged edits.
    """
    if not tree_names:
        raise _fatal(_("no tree selected"),
                     _("tick at least one tree of the source profile"))
    source_data = _load_source(source_path)
    destination = Path(target_path)
    root = Path(target_root) if target_root is not None else destination
    if not _target_root_present(root):
        raise _fatal(
            _("cannot import into {root}: the target profile's root does not exist")
            .format(root=root),
            _("a profile is imported into an EXISTING graph — open the target "
              "profile first, or point the import at a file of that graph"))
    graph_files = _graph_files(root)
    if destination.resolve() not in graph_files:
        raise _fatal(
            _("the destination {path} is not part of the target profile {root}")
            .format(path=destination, root=root),
            _("records written outside the include: graph would be invisible — "
              "pick a file of that graph"))
    target_data = _read_target(root)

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

    owners = _owners(root)
    routes = _routes(plan, owners, destination, target_data)

    snapshot = WORKING_SET.capture()
    was_enabled = WORKING_SET.enabled
    try:
        with WORKING_SET.forced():
            with format3_stamp_disabled():
                _stage(routes)
            load_config(str(root))   # the REAL loader over the overlay
    except Exception as error:  # noqa: BLE001 — any refusal undoes everything
        WORKING_SET.restore(snapshot)
        raise _fatal(
            _("the imported trees would not load in the target: {error}")
            .format(error=error),
            _("nothing was written: the target still holds what it held before, "
              "unsaved edits included")) from error

    if not was_enabled:
        with format3_stamp_disabled():
            _publish(routes)
        WORKING_SET.restore(snapshot)
    logger.info(_(
        "imported {trees} tree(s) from {source}: {records}").format(
            trees=len(plan.payload.get("trees") or {}),
            source=source_path,
            records=", ".join(
                f"{len(plan.payload[s])} {s}" for s in SECTIONS
                if plan.payload.get(s))))
    return plan
