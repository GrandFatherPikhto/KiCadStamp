# tests/tree_import/test_tree_import.py
"""Cells ж, з, з2, к of plan_2026_11_29_import_trees_with_sheet_map (Т2).

A tree travels as a CLOSURE: its own nodes' records, the Cells behind those
records (with nested Cells), the trees and instances its `module` nodes name
(an instance brings its declaration, its template AND the template's `root`
entity), and the Points its anchors name — and nothing else.

Two rules are pinned beyond the closure itself:

  * Д1 — an OVERWRITE keeps the TARGET record's uuid while taking the source's
    content, so a tree of the target that already references that record still
    loads (cell з2 does a REAL load);
  * a refusal writes NOTHING — the target file is byte-identical afterwards
    (cell к, parametrized over every refusal class this step introduces).

Every fixture is a synthetic `.sexp` in `tmp_path`; `profiles/` is never read.
"""
import copy

import pytest

from kicadstamp.config.loader import load_config
from kicadstamp.config.sexp_format import dict_to_sexp, sexp_to_dict
from kicadstamp.exceptions import ValidationError
from kicadstamp.tree_import import import_trees, plan_import, tree_closure


# ── fixtures ───────────────────────────────────────────────────────────────

def _write(path, data: dict):
    path.write_text(dict_to_sexp(data), encoding="utf-8")
    return path


def _read(path) -> dict:
    return sexp_to_dict(path.read_text(encoding="utf-8")) or {}


def _source_graph() -> dict:
    """One `Main` tree that stands on four legs: a placement, copper, an
    INSTANCE (`Switch_B` -> template `Switch_A`), and a plain TREE (`Extra`).
    `Other` sits beside them and must never travel."""
    return {
        "layer": "F.Cu",
        "cells": {
            "leaf": {"uuid": "c-leaf-src", "layer": "F.Cu",
                     "components": [{"role": "R1", "offset_along_mm": 1.0}]},
            "nest": {"uuid": "c-nest-src", "layer": "F.Cu",
                     "clone_placements": [
                         {"name": "n1", "cell": "leaf", "cell_uuid": "c-leaf-src",
                          "xy": [0.0, 0.0]}]},
        },
        "points": {"Origin": {"uuid": "p-origin-src", "xy": [0.0, 0.0]}},
        "entities": [
            {"uuid": "e-main-src", "name": "E_MAIN", "cell": "leaf",
             "cell_uuid": "c-leaf-src", "cluster": "SWITCH"},
            {"uuid": "e-sw-src", "name": "E_SW", "cell": "nest",
             "cell_uuid": "c-nest-src", "cluster": "SWITCH"},
            {"uuid": "e-ext-src", "name": "E_EXT", "cell": "leaf",
             "cell_uuid": "c-leaf-src", "cluster": "SWITCH"},
            {"uuid": "e-out-src", "name": "E_OUT", "cell": "leaf",
             "cell_uuid": "c-leaf-src", "cluster": "OTHER"},
        ],
        "net_traces": [
            {"uuid": "nt1-src", "name": "NT1", "net": "/N1",
             "anchor_role": "R1", "anchor_sheet": "/", "anchor_cluster": "SWITCH",
             "anchor_pad": "1", "pads": ["R1.1"], "tracks": [], "vias": []},
            {"uuid": "nt2-src", "name": "NT2", "net": "/N2",
             "anchor_role": "R1", "anchor_sheet": "/", "anchor_cluster": "OTHER",
             "anchor_pad": "1", "pads": ["R1.1"], "tracks": [], "vias": []},
        ],
        "trees": [
            {"name": "Main",
             "anchor": {"point": "Origin", "point_uuid": "p-origin-src"},
             "nodes": [
                 {"ref": "E_MAIN", "kind": "placement",
                  "ref_uuid": "e-main-src", "xy": [0.0, 0.0]},
                 {"ref": "NT1", "kind": "net_trace", "ref_uuid": "nt1-src"},
                 {"ref": "Switch_B", "kind": "module"},
                 {"ref": "Extra", "kind": "module"},
             ]},
            {"name": "Switch_A",
             "nodes": [{"ref": "E_SW", "kind": "placement",
                        "ref_uuid": "e-sw-src", "xy": [1.0, 0.0]}]},
            {"name": "Extra",
             "nodes": [{"ref": "E_EXT", "kind": "placement",
                        "ref_uuid": "e-ext-src", "xy": [2.0, 0.0]}]},
            {"name": "Other",
             "nodes": [{"ref": "E_OUT", "kind": "placement",
                        "ref_uuid": "e-out-src", "xy": [3.0, 0.0]}]},
        ],
        "tree_instances": [
            {"template": "Switch_A", "name": "Switch_B", "sheet": "ArmB",
             "anchor": {"point": "Origin", "point_uuid": "p-origin-src"},
             "root": {"ref": "E_SW", "ref_uuid": "e-sw-src"}},
        ],
    }


def _target_graph() -> dict:
    """A loadable target whose `Main` places `E_MAIN`, so the overwrite of that
    record is exactly Д1's case."""
    return {
        "layer": "F.Cu",
        "cells": {"leaf": {"uuid": "c-leaf-tgt", "layer": "F.Cu",
                           "components": []}},
        "points": {"Origin": {"uuid": "p-origin-tgt", "xy": [0.0, 0.0]}},
        "entities": [
            {"uuid": "e-main-tgt", "name": "E_MAIN", "cell": "leaf",
             "cell_uuid": "c-leaf-tgt", "cluster": "OLD"},
        ],
        "trees": [
            {"name": "Main",
             "anchor": {"point": "Origin", "point_uuid": "p-origin-tgt"},
             "nodes": [{"ref": "E_MAIN", "kind": "placement",
                        "ref_uuid": "e-main-tgt", "xy": [0.0, 0.0]}]},
        ],
    }


def _pair(tmp_path, source=None, target=None):
    return (_write(tmp_path / "source.sexp", source or _source_graph()),
            _write(tmp_path / "target.sexp", target or _target_graph()))


def _by_name(records: list, name: str) -> dict:
    return next(r for r in records if r.get("name") == name)


# ── ж: the closure is the tree, and nothing else ──────────────────────────

def test_zh_the_closure_is_the_tree_its_instances_its_template_and_no_more(tmp_path):
    """`Main` carries its record nodes, the Cells behind them (nested included),
    the INSTANCE `Switch_B` with its template `Switch_A`, the TREE `Extra` its
    other `module` names, and the anchor Point — `Other`/`NT2`/`E_OUT` stay."""
    source = _read(_write(tmp_path / "source.sexp", _source_graph()))
    closure = tree_closure(source, ["Main"])

    assert closure["trees"] == ["Main", "Switch_A", "Extra"]
    assert closure["tree_instances"] == ["Switch_B"]
    assert closure["entities"] == ["E_MAIN", "E_SW", "E_EXT"]
    assert closure["cells"] == ["leaf", "nest"]      # nested closure, no repeat
    assert closure["net_traces"] == ["NT1"]
    assert closure["points"] == ["Origin"]
    assert closure["coordinate_placements"] == []
    assert "Other" not in closure["trees"]
    assert "E_OUT" not in closure["entities"]
    assert "NT2" not in closure["net_traces"]


def test_zh_an_unhandled_node_kind_refuses_the_whole_tree():
    """The parser admits exactly `trees.KINDS`, and all nine travel today — the
    guard is for a dict written by a NEWER build (a tenth kind): ONE refusal
    naming tree and kind, never a partial closure."""
    graph = _source_graph()
    graph["trees"][0]["nodes"].append({"ref": "ghost", "kind": "wire"})

    with pytest.raises(ValidationError) as exc:
        tree_closure(graph, ["Main"])
    text = str(exc.value)
    assert "'Main'" in text and "'wire'" in text


def test_zh_plan_import_does_not_mutate_its_inputs(tmp_path):
    source_path, target_path = _pair(tmp_path)
    source_data, target_data = _read(source_path), _read(target_path)
    before = (copy.deepcopy(source_data), copy.deepcopy(target_data))

    plan_import(source_data, target_data, ["Main"], decision="overwrite")

    assert source_data == before[0]
    assert target_data == before[1]


# ── з: collisions — overwrite / skip, and the placed-by-target refusal ────

def test_z_a_name_collision_is_a_refusal_without_a_decision(tmp_path):
    source, target = _pair(tmp_path)

    with pytest.raises(ValidationError) as exc:
        import_trees(source, ["Main"], target)
    assert "already exists in the target profile" in str(exc.value)


def test_z_overwrite_takes_the_content_and_keeps_the_target_identity(tmp_path):
    source, target = _pair(tmp_path)

    plan = import_trees(source, ["Main"], target,
                        on_collision=lambda collisions: "overwrite")
    assert plan.written["trees"] == ["Main", "Switch_A", "Extra"]

    data = _read(target)
    assert [t["name"] for t in data["trees"]] == ["Main", "Switch_A", "Extra"]
    # Д1: the CONTENT is the source's, the uuid is the target's — here, on the
    # record the target's own tree references, and on the anchor point.
    entity = _by_name(data["entities"], "E_MAIN")
    assert entity["uuid"] == "e-main-tgt"
    assert entity["cluster"] == "SWITCH"
    assert data["cells"]["leaf"]["uuid"] == "c-leaf-tgt"
    main = _by_name(data["trees"], "Main")
    node = next(n for n in main["nodes"] if n["ref"] == "E_MAIN")
    assert node["ref_uuid"] == "e-main-tgt"
    assert main["anchor"]["point_uuid"] == "p-origin-tgt"


def test_z_skip_keeps_the_target_records_and_imports_the_rest(tmp_path):
    """A skipped record is not written, and every reference to it is re-pointed
    BY NAME at the target's uuid (Ч0 п.2) — otherwise the instance's anchor
    would carry a uuid the target graph does not hold."""
    source, target = _pair(tmp_path)

    plan = import_trees(source, ["Main"], target,
                        on_collision=lambda collisions: "skip")
    assert plan.written["trees"] == ["Switch_A", "Extra"]
    assert plan.payload["tree_instances"].keys() == {"Switch_B"}

    data = _read(target)
    # the target's own `Main` is untouched, the two non-colliding trees land
    assert [t["name"] for t in data["trees"]] == ["Main", "Switch_A", "Extra"]
    main = _by_name(data["trees"], "Main")
    assert main["anchor"]["point_uuid"] == "p-origin-tgt"
    assert [n["ref"] for n in main["nodes"]] == ["E_MAIN"]
    entity = _by_name(data["entities"], "E_MAIN")
    assert (entity["uuid"], entity["cluster"]) == ("e-main-tgt", "OLD")
    instance = _by_name(data["tree_instances"], "Switch_B")
    assert instance["anchor"]["point_uuid"] == "p-origin-tgt"
    assert instance["root"]["ref_uuid"] == "e-sw-src"    # E_SW came with it


def test_z_a_record_the_target_already_places_refuses_the_tree(tmp_path):
    """ONE record — ONE node per file: overwrite cannot fix two nodes, so this is
    a refusal that names the record and the target's tree."""
    target = _target_graph()
    target["trees"] = [{"name": "Other",
                        "nodes": [{"ref": "E_MAIN", "kind": "placement",
                                   "ref_uuid": "e-main-tgt",
                                   "xy": [0.0, 0.0]}]}]
    source, target_path = _pair(tmp_path, target=target)
    before = target_path.read_bytes()

    with pytest.raises(ValidationError) as exc:
        import_trees(source, ["Main"], target_path,
                     on_collision=lambda collisions: "overwrite")
    assert "already placed by the target's tree 'Other'" in str(exc.value)
    assert target_path.read_bytes() == before


# ── з2: Д1 through a REAL load ────────────────────────────────────────────

def test_z2_overwrite_keeps_the_uuid_so_the_target_tree_still_loads(tmp_path):
    """The acceptance's cell з2: `E_MAIN` already stands in the TARGET's `Main`;
    an overwrite replaces its content, keeps `e-main-tgt`, and the target loads —
    its tree finds the record, and the uuid is the one it always had."""
    source, target = _pair(tmp_path)

    import_trees(source, ["Main"], target, target_root=target,
                 on_collision=lambda collisions: "overwrite")

    cfg, _ctx = load_config(str(target))
    tree = next(t for t in cfg.trees if t.name == "Main")
    assert any(node.ref == "E_MAIN" for node in tree.nodes)
    data = _read(target)
    entity = _by_name(data["entities"], "E_MAIN")
    assert entity["uuid"] == "e-main-tgt"
    assert entity["cluster"] == "SWITCH"


# ── к: every refusal writes NOTHING ───────────────────────────────────────

def _refusal_unknown_kind(source: dict) -> None:
    source["trees"][0]["nodes"].append({"ref": "ghost", "kind": "clone"})


def _refusal_placed_by_target(target: dict) -> None:
    target["trees"] = [{"name": "Other",
                        "nodes": [{"ref": "E_MAIN", "kind": "placement",
                                   "ref_uuid": "e-main-tgt",
                                   "xy": [0.0, 0.0]}]}]


def _refusal_uuid_conflict(target: dict) -> None:
    target["entities"] = [{"uuid": "e-main-src", "name": "E_OTHER",
                           "cell": "leaf", "cell_uuid": "c-leaf-tgt"}]
    target["trees"] = [{"name": "Other",
                        "nodes": [{"ref": "E_OTHER", "kind": "placement",
                                   "ref_uuid": "e-main-src",
                                   "xy": [0.0, 0.0]}]}]


REFUSALS = {
    "unknown node kind": (_refusal_unknown_kind, None),
    "placed by the target": (_refusal_placed_by_target, "overwrite"),
    "name collision": (None, None),
    "invalid decision": (None, "rename"),
    "uuid owned by another record": (_refusal_uuid_conflict, None),
}


@pytest.mark.parametrize("scenario", list(REFUSALS))
def test_k_every_refusal_leaves_the_target_byte_identical(tmp_path, scenario):
    mutate, decision = REFUSALS[scenario]
    source_graph, target_graph = _source_graph(), _target_graph()
    if mutate is not None:
        mutate(source_graph if mutate is _refusal_unknown_kind else target_graph)
    source, target = _pair(tmp_path, source=source_graph, target=target_graph)
    before = target.read_bytes()

    callback = (lambda collisions: decision) if decision is not None else None
    with pytest.raises(ValidationError):
        import_trees(source, ["Main"], target, on_collision=callback)

    assert target.read_bytes() == before
