# kicadstamp/schema_instances.py
"""The OFFLINE instance index of a schematic — Qt-free home of the two functions
that used to live in `gui/schema_model.py` (Т1 of
plan_2026_11_29_import_trees_with_sheet_map).

`full_key` / `instances_by_key` are the full-path index the Pending-changes diff
has always used: `board fp.sheet_path.path -> the schematic instance that
footprint physically is` (key = the `(instances ...)` path minus its root uuid,
plus the block's own top-level uuid). They moved here VERBATIM so the Import page
can build the same index without importing a GUI module — `gui/schema_model.py`
is now a delegate and keeps its old private names for the existing callers.

`instance_rows` is the one new reader the plan asks for (п.1): for every symbol
of ONE project it returns (ref, Role, Cluster, the INSTANCE ADDRESS from
`sheet_names.instance_sheet_of`). That address is the unit the import's sheet map
matches on, and the address of a target instance needs no board: the key has the
same shape as a footprint's `sheet_path_uuids`.
"""
from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from typing import Dict, Optional

from .schematic_blocks import find_property_value_span
from .sheet_names import instance_sheet_of


@dataclass
class SchematicInstance:
    """One PLACED instance of a symbol — the per-instance (path ...) entry
    from (instances ...) resolved to the block's Role/Cluster. The unit the
    full-path diff (compute_pending_edits with path_index) matches against:
    a board footprint's sheet_path.path equals exactly one of these keys."""
    ref: str
    role: Optional[str]
    cluster: Optional[str]
    file: str
    block_start: int


def full_key(inst_path: tuple, top_uuid: str) -> tuple:
    """The key a board fp.sheet_path.path equals: the schematic (instances ...)
    path minus its root uuid, plus the block's top-level uuid. For a root-sheet
    symbol inst_path is (root,) -> key is just (top_uuid,). Empirically this
    joins 358/364 footprints on 3CH-AWG-TIA (the 6 misses are board-only)."""
    return inst_path[1:] + (top_uuid,) if len(inst_path) > 1 else (top_uuid,)


def instances_by_key(file_texts: Dict[str, str],
                     all_blocks) -> Dict[tuple, SchematicInstance]:
    """Full-path index: board `fp.sheet_path.path` -> the schematic instance
    that footprint physically is, regardless of whether the two sides agree
    on the refdes (re-annotation desync). Key = full_key(instances path, block
    uuid). This is what lets Pending changes diff a re-annotated board's
    footprints against the correct schematic symbol instead of silently
    dropping them as "board-only" or pairing them by a stale refdes."""
    index: Dict[tuple, SchematicInstance] = {}
    for block in all_blocks:
        if not block.instances or not block.uuid:
            continue
        span_text = file_texts[block.file][block.start:block.end]
        role_span = find_property_value_span(span_text, "Role")
        cluster_span = find_property_value_span(span_text, "Cluster")
        role = span_text[role_span[0]:role_span[1]] if role_span else None
        cluster = span_text[cluster_span[0]:cluster_span[1]] if cluster_span else None
        for inst_path, ref in block.instances:
            if ref.startswith("#"):
                continue
            key = full_key(inst_path, block.uuid)
            index.setdefault(key, SchematicInstance(ref, role, cluster,
                                                    block.file, block.start))
    return index


def instance_rows(root_sheet: str, sheet_names) -> list[dict]:
    """Every schematic instance of ONE project as `{ref, role, cluster,
    address, file, block_start}` — the offline index the Import page builds its
    target sheet map from (п.1 of plan_2026_11_29_import_trees_with_sheet_map).

    `address` is `instance_sheet_of` on the instance's own key, i.e. the SAME
    instance address a footprint on that sheet reports — computed from the
    schematic alone (the key has the footprint's `sheet_path_uuids` shape), so
    no board is needed. `sheet_names` is the profile's lazy map (or a plain
    `{uuid: name}` dict); without a hierarchy `instance_sheet_of` falls back to
    the historical first-segment rule, which is deliberate (Р4)."""
    from .schematic_discovery import load_schematic_tree

    _files, texts, blocks = load_schematic_tree(str(root_sheet))
    rows: list[dict] = []
    for key, inst in instances_by_key(texts, blocks).items():
        address = instance_sheet_of(
            SimpleNamespace(sheet_path_uuids=tuple(key)), sheet_names)
        rows.append({"ref": inst.ref, "role": inst.role,
                     "cluster": inst.cluster, "address": address,
                     "file": inst.file, "block_start": inst.block_start})
    return rows
