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
from kicadstamp.config_working_set import WORKING_SET, format3_stamp_disabled
from kicadstamp.config_writer import merge_write, read_data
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


# ── Т2а: Н1–Н4 of the Codex acceptance, and Д3 (staged, visible) ──────────

def _target_with_instance_named_main() -> dict:
    """A loadable target whose DECLARATION materializes a tree called `Main`."""
    return {
        "layer": "F.Cu",
        "cells": {"leaf": {"uuid": "c-leaf-tgt", "layer": "F.Cu",
                           "components": []}},
        "entities": [{"uuid": "e-tpl-tgt", "name": "E_TPL", "cell": "leaf",
                      "cell_uuid": "c-leaf-tgt"}],
        "trees": [{"name": "Template",
                   "nodes": [{"ref": "E_TPL", "kind": "placement",
                              "ref_uuid": "e-tpl-tgt", "xy": [0.0, 0.0]}]}],
        "tree_instances": [{"template": "Template", "name": "Main",
                            "sheet": "ArmA",
                            "root": {"ref": "E_TPL", "ref_uuid": "e-tpl-tgt"}}],
    }


def _split_target(tmp_path):
    """`child.sexp` defines the whole target; `root.sexp` only includes it."""
    child = _write(tmp_path / "child.sexp", _target_graph())
    root = _write(tmp_path / "root.sexp", {"include": ["child.sexp"]})
    return root, child


def test_a_tree_name_cannot_take_an_instance_name(tmp_path):
    """Н1: `trees` and `tree_instances` share ONE namespace — an instance
    materializes a tree of its name. Both profiles load on their own; the import
    refuses before anything is staged, and the target stays loadable."""
    source = _write(tmp_path / "source.sexp", _source_graph())
    target = _write(tmp_path / "target.sexp", _target_with_instance_named_main())
    load_config(str(source))
    load_config(str(target))
    before = target.read_bytes()

    with pytest.raises(ValidationError) as exc:
        import_trees(source, ["Main"], target)
    assert "tree instance declaration on the other" in str(exc.value)

    assert target.read_bytes() == before
    load_config(str(target))


def test_an_overwrite_updates_the_record_where_the_target_defines_it(tmp_path):
    """Н2: an overwrite goes to the FILE that defines the record, never to the
    destination — appending it to the root would create a duplicate key."""
    source = _write(tmp_path / "source.sexp", _source_graph())
    root, child = _split_target(tmp_path)
    child_before = child.read_bytes()

    import_trees(source, ["Main"], root,
                 on_collision=lambda collisions: "overwrite")

    child_data = _read(child)
    assert child_data["cells"]["leaf"]["uuid"] == "c-leaf-tgt"       # Д1, in place
    assert _by_name(child_data["entities"], "E_MAIN")["cluster"] == "SWITCH"
    root_data = _read(root)
    assert "leaf" not in (root_data.get("cells") or {}), "no duplicate in the root"
    assert "E_SW" in {e["name"] for e in root_data["entities"]}, (
        "a NEW record goes to the destination file")
    cfg, _ctx = load_config(str(root))
    assert {t.name for t in cfg.trees} >= {"Main", "Switch_A", "Extra"}
    assert child.read_bytes() != child_before


def test_a_root_owned_collision_is_seen_when_the_destination_is_an_included_file(
        tmp_path):
    """Н2, second branch: the destination is an INCLUDED file while the colliding
    records live in the root. The preflight reads the whole graph, the overwrite
    updates the root, and the included file receives only what is new."""
    source = _write(tmp_path / "source.sexp", _source_graph())
    child = _write(tmp_path / "child.sexp", {"cells": {}})
    root_data = dict(_target_graph())
    root_data["include"] = ["child.sexp"]
    root = _write(tmp_path / "root.sexp", root_data)

    import_trees(source, ["Main"], child, target_root=root,
                 on_collision=lambda collisions: "overwrite")

    assert _read(root)["cells"]["leaf"]["uuid"] == "c-leaf-tgt"
    child_data = _read(child)
    assert "leaf" not in (child_data.get("cells") or {}), "not duplicated"
    assert "E_SW" in {e["name"] for e in child_data["entities"]}
    cfg, _ctx = load_config(str(root))
    assert any(t.name == "Switch_A" for t in cfg.trees)


def test_unsaved_target_changes_participate_and_survive_a_refusal(tmp_path,
                                                                  monkeypatch):
    """Н3: the target is read the way the GUI sees it. The staged records ARE
    collisions, so the import refuses; the staged content — the user's own edit
    included — is exactly what it was."""
    source = _write(tmp_path / "source.sexp", _source_graph())
    target = _write(tmp_path / "target.sexp", {"layer": "F.Cu"})
    monkeypatch.setattr(WORKING_SET, "enabled", True)
    staged = _target_graph()
    staged["cells"]["user_cell"] = {"uuid": "c-user-tgt", "layer": "F.Cu",
                                    "components": []}
    WORKING_SET.stage_write(target, staged)
    snapshot = WORKING_SET.capture()

    with pytest.raises(ValidationError) as exc:
        import_trees(source, ["Main"], target)
    assert "already exists in the target profile" in str(exc.value)

    assert WORKING_SET.capture() == snapshot, "staged state untouched"
    assert "user_cell" in read_data(target)["cells"]
    assert "leaf" not in (_read(target).get("cells") or {}), "nothing on disk"
    load_config(str(target))
    WORKING_SET.clear()


def test_an_import_into_an_open_project_stays_unsaved_but_visible(tmp_path,
                                                                  monkeypatch):
    """Д3: with the working set on (the GUI) a successful import is STAGED — the
    Save publishes it — and the docks' own readers see it at once."""
    source, target = _pair(tmp_path)
    monkeypatch.setattr(WORKING_SET, "enabled", True)
    disk_before = target.read_bytes()

    import_trees(source, ["Main"], target,
                 on_collision=lambda collisions: "overwrite")

    assert target.read_bytes() == disk_before, "nothing published: Save does it"
    assert "E_SW" in {e["name"] for e in read_data(target)["entities"]}
    cfg, _ctx = load_config(str(target))
    assert any(t.name == "Switch_A" for t in cfg.trees)
    WORKING_SET.clear()


def _duplicate_one_uuid(plan):
    """A transform that hands one uuid to two DIFFERENT sections — the writer's
    per-section upserts cannot see it, so the format-3 graph check is the only
    thing that can catch it (a transform is a public hook: Т3 will use it)."""
    plan.payload["cells"]["nest"]["uuid"] = plan.payload["entities"]["E_SW"]["uuid"]
    return plan


def test_a_loader_refusal_after_staging_undoes_the_overlay_too(tmp_path,
                                                               monkeypatch):
    """The future state is validated by the REAL loader AFTER the records are
    staged. Its refusal must put the overlay back — bytes alone are not enough:
    a half-applied staged graph would make the next load fail."""
    source, target = _pair(tmp_path)
    monkeypatch.setattr(WORKING_SET, "enabled", True)
    with format3_stamp_disabled():
        merge_write(target, {"cells": {"user_cell": {"uuid": "c-user-tgt",
                                                     "layer": "F.Cu",
                                                     "components": []}}},
                    section="cells")
    snapshot = WORKING_SET.capture()
    before = target.read_bytes()

    with pytest.raises(ValidationError) as exc:
        import_trees(source, ["Main"], target,
                     on_collision=lambda collisions: "skip",
                     transform=_duplicate_one_uuid)
    assert "uuid" in str(exc.value).lower()

    assert target.read_bytes() == before
    assert WORKING_SET.capture() == snapshot, "the overlay is exactly as before"
    assert "user_cell" in read_data(target)["cells"], "the user's edit survived"
    load_config(str(target))
    WORKING_SET.clear()


def _anchor_sharing_source() -> dict:
    """One tree standing on the SAME `Origin` the target's tree uses."""
    return {
        "layer": "F.Cu",
        "cells": {"leaf": {"uuid": "c-leaf-src", "layer": "F.Cu",
                           "components": []}},
        "points": {"Origin": {"uuid": "p-origin-src", "xy": [0.0, 0.0]}},
        "entities": [{"uuid": "e-new-src", "name": "E_NEW", "cell": "leaf",
                      "cell_uuid": "c-leaf-src"}],
        "trees": [{"name": "New",
                   "anchor": {"point": "Origin", "point_uuid": "p-origin-src"},
                   "nodes": [{"ref": "E_NEW", "kind": "placement",
                              "ref_uuid": "e-new-src", "xy": [0.0, 0.0]}]}],
    }


def test_two_trees_may_share_an_anchor_point(tmp_path):
    """Н4: an anchor POINT is a dependency, not a placement — two trees standing
    on `Origin` is a healthy config (the control is the real load)."""
    source = _write(tmp_path / "source.sexp", _anchor_sharing_source())
    target = _write(tmp_path / "target.sexp", _target_graph())

    import_trees(source, ["New"], target,
                 on_collision=lambda collisions: "skip")

    cfg, _ctx = load_config(str(target))
    assert {t.name for t in cfg.trees} >= {"Main", "New"}
    new = _by_name(_read(target)["trees"], "New")
    assert new["anchor"]["point_uuid"] == "p-origin-tgt"


def test_a_shared_anchor_point_is_not_a_placement_but_a_point_node_is(tmp_path):
    """Н4, the other half: an explicit `kind=point` NODE places the record, so a
    second one is refused — same rule as any other placed record."""
    target_data = _target_graph()
    target_data["trees"][0]["nodes"].append(
        {"ref": "Origin", "kind": "point", "ref_uuid": "p-origin-tgt"})
    target = _write(tmp_path / "target.sexp", target_data)
    source_data = _anchor_sharing_source()
    source_data["trees"][0]["nodes"].append(
        {"ref": "Origin", "kind": "point", "ref_uuid": "p-origin-src"})
    source = _write(tmp_path / "source.sexp", source_data)
    load_config(str(target))          # both are healthy on their own
    load_config(str(source))
    before = target.read_bytes()

    with pytest.raises(ValidationError) as exc:
        import_trees(source, ["New"], target,
                     on_collision=lambda collisions: "skip")
    assert "already placed by the target's tree 'Main'" in str(exc.value)
    assert target.read_bytes() == before


# ── Т2а-7 (Н5): the target's root must EXIST to be read ───────────────────

def _in_mode(monkeypatch, enabled: bool) -> None:
    """The two doors the product has: the set OFF is the CLI (the import
    publishes the validated bytes itself), ON is the GUI (it stays staged)."""
    monkeypatch.setattr(WORKING_SET, "enabled", enabled)


@pytest.mark.parametrize("enabled", [False, True], ids=["cli", "gui"])
def test_a_missing_root_is_refused_before_anything_is_staged(tmp_path, monkeypatch,
                                                             enabled):
    """Н5: a destination that does not exist yet is NOT an invitation to import
    without validation. The refusal comes BEFORE the working set is touched: no
    file appears, no staged change remains, the source is untouched — and the
    reason names the missing root, not a wrong destination file."""
    _in_mode(monkeypatch, enabled)
    source = _write(tmp_path / "source.sexp", _source_graph())
    destination = tmp_path / "target.sexp"   # `target_root` omitted -> the default
    source_before = source.read_bytes()
    snapshot = WORKING_SET.capture()

    with pytest.raises(ValidationError) as exc:
        import_trees(source, ["Main"], destination)
    assert "root does not exist" in str(exc.value)

    assert not destination.exists(), "an import never creates a profile"
    assert WORKING_SET.capture() == snapshot, "nothing is staged on a refusal"
    assert not WORKING_SET.is_dirty()
    assert source.read_bytes() == source_before


@pytest.mark.parametrize("enabled", [False, True], ids=["cli", "gui"])
def test_an_explicit_missing_root_is_refused_even_when_the_destination_is_valid(
        tmp_path, monkeypatch, enabled):
    """Н5, second branch: a VALID destination file plus an explicitly WRONG
    `target_root` must not be silently replaced by the destination. The refusal
    leaves both files alone — the destination still loads, the missing root is
    not created, and the source stays byte-identical."""
    _in_mode(monkeypatch, enabled)
    source = _write(tmp_path / "source.sexp", _source_graph())
    target = _write(tmp_path / "target.sexp", _target_graph())
    load_config(str(target))
    missing = tmp_path / "missing-root.sexp"
    before = target.read_bytes()
    source_before = source.read_bytes()
    snapshot = WORKING_SET.capture()

    with pytest.raises(ValidationError) as exc:
        import_trees(source, ["Main"], target, target_root=missing)
    assert "root does not exist" in str(exc.value)

    assert target.read_bytes() == before
    assert not missing.exists()
    assert WORKING_SET.capture() == snapshot
    assert source.read_bytes() == source_before
    load_config(str(target))                 # the destination is still whole


def test_a_missing_root_leaves_the_users_unsaved_edits_alone(tmp_path, monkeypatch):
    """Н5 on a dirty set: a wrong root must not cost the user an unsaved edit.
    The staged profile collides with NOTHING the import carries, so only the root
    guard can refuse here; the overlay is exactly the snapshot it was, because
    the refusal precedes staging and the loader never ran over it."""
    _in_mode(monkeypatch, True)
    source = _write(tmp_path / "source.sexp", _source_graph())
    target = _write(tmp_path / "target.sexp", {"layer": "F.Cu"})
    WORKING_SET.stage_write(target, {
        "layer": "F.Cu",
        "cells": {"user_cell": {"uuid": "c-user-tgt", "layer": "F.Cu",
                                "components": []}}})
    snapshot = WORKING_SET.capture()
    missing = tmp_path / "missing-root.sexp"

    with pytest.raises(ValidationError) as exc:
        import_trees(source, ["Main"], target, target_root=missing)
    assert "root does not exist" in str(exc.value)

    assert WORKING_SET.capture() == snapshot
    assert "user_cell" in read_data(target)["cells"], "the edit is still there"
    assert "leaf" not in (_read(target).get("cells") or {}), "nothing on disk"
    load_config(str(target))
    WORKING_SET.clear()


def test_a_root_that_lives_only_in_the_working_set_is_read_and_validated(
        tmp_path, monkeypatch):
    """The other half of the rule: `Path.exists()` is not the question while the
    working set can hold the root. A not-yet-Saved file staged in the overlay IS
    a graph every reader sees, so the import accepts it, and the SUCCESS branch
    still goes through the REAL loader — nothing reaches the disk (Save does)."""
    _in_mode(monkeypatch, True)
    source = _write(tmp_path / "source.sexp", _source_graph())
    destination = tmp_path / "staged-root.sexp"
    assert not destination.exists()
    WORKING_SET.stage_write(destination, _target_graph())

    import_trees(source, ["Main"], destination,
                 on_collision=lambda collisions: "overwrite")

    assert not destination.exists(), "the GUI publishes with Save, not here"
    cfg, _ctx = load_config(str(destination))        # the REAL loader over the overlay
    assert {t.name for t in cfg.trees} >= {"Main", "Switch_A", "Extra"}
    assert "E_SW" in {e["name"] for e in read_data(destination)["entities"]}
    WORKING_SET.clear()
