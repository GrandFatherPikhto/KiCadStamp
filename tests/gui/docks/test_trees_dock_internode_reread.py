# tests/gui/test_trees_dock_internode_reread.py
"""Э4 GUI tests: the "Reread inter-node copper" finish path of TreesDock
(plan_2026_09_12_internode_copper_core, stage Э4; design §6).

The live-board half runs on a worker and is covered by
tests/test_internode_capture.py; what is pinned down HERE is where the new
nodes LAND on the UI thread:
  * the new records become kind="net_trace" nodes INSIDE the tree's EXISTING
    copper container when it has one, and in the tree ROOT when it has none —
    Т1.4 of plan_2026_09_16_copper_pseudo_node SUPERSEDES P.2.5: this path no
    longer CREATES a container at all, because the VIEW folds the copper under
    its "Copper" pseudo-node (a second, data-side grouping mechanism is no
    longer wanted);
  * the records the re-read did not find are MARKED, not deleted, and the mark
    never touches the config;
  * the touched records are STAGED into the working set (Save persists them)
    while the untouched ones and the missing one stay exactly as they were.
"""
import logging
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from kicadstamp.config.sexp_format import dict_to_sexp, sexp_to_dict
from kicadstamp.domain.board import BoardLayer, Footprint, Track
from kicadstamp.internode_capture import apply_reread_plan, plan_internode_reread

from gui.docks.trees_dock import _STALE_NET_TRACE_TAG, TreesDock


# ── fixtures ──────────────────────────────────────────────────────────────

def _root(tmp_path, record, nodes=None):
    """A minimal, loadable root config: a cell, two entities (clusters A/B), a
    tree with a placement node for each and ONE net_trace node.

    `nodes` overrides the tree's node list (the copper-CONTAINER tests need
    their own shape — P.2.5); None keeps the pre-container tree Denis runs
    today, which is exactly what the compatibility guards want."""
    if nodes is None:
        nodes = [
            {"ref": "e_a", "kind": "placement", "xy": [0.0, 0.0]},
            {"ref": "e_b", "kind": "placement", "xy": [0.0, 0.0]},
            {"ref": record["name"], "kind": "net_trace"},
        ]
    root = tmp_path / "root.sexp"
    root.write_text(dict_to_sexp({
        "cells": {"c": {"components": [{"role": "R", "offset_along_mm": 0.0,
                                        "offset_across_mm": 0.0}]}},
        "entities": [{"name": "e_a", "cell": "c", "cluster": "A"},
                     {"name": "e_b", "cell": "c", "cluster": "B"}],
        "net_traces": [record],
        "trees": [{"name": "t", "anchor": {"origin": True}, "nodes": nodes}],
    }, format_number=2), encoding="utf-8")
    return root


def _record():
    """A NAMED record whose stored pad set does NOT match the board copper, so
    the re-read reports it as missing (and adds the fresh unit)."""
    return {
        "net": "N", "name": "gone__a__z", "pads": ["A.1", "Z.9"],
        "anchor_role": "A", "anchor_pad": "1",
        "tracks": [{"start_along_mm": 0.0, "start_across_mm": 0.0,
                    "end_along_mm": 10.0, "end_across_mm": 0.0,
                    "width_mm": 0.25, "layer": "F.Cu",
                    "net_from_role": "A", "net_from_role_pad": "1"}],
    }


def _fp(ref, role, cluster, x_mm, y_mm):
    fp = Footprint(ref=ref, uuid=f"fp-{ref}",
                   position=SimpleNamespace(x=int(x_mm * 1e6), y=int(y_mm * 1e6)),
                   angle_deg=0.0, layer=BoardLayer.BL_F_Cu)
    fp._role = role
    fp._cluster = cluster
    return fp


def _board():
    """R1 (cluster A) and R2 (cluster B) with a single track between their
    pads — the fresh inter-node unit."""
    r1 = _fp("R1", "A", "A", 10, 10)
    r2 = _fp("R2", "B", "B", 20, 10)
    pads = {
        "R1": [SimpleNamespace(number="1", net_name="N",
                               position=SimpleNamespace(x=10_000_000, y=10_000_000))],
        "R2": [SimpleNamespace(number="1", net_name="N",
                               position=SimpleNamespace(x=20_000_000, y=10_000_000))],
    }
    board = MagicMock()
    board.get_footprints.return_value = [r1, r2]
    board.get_selected_items.return_value = []
    board.get_field_value.side_effect = lambda fp, name: {
        "Role": getattr(fp, "_role", None),
        "Cluster": getattr(fp, "_cluster", None)}.get(name)
    board.get_footprint.side_effect = lambda ref: next(
        (f for f in (r1, r2) if f.ref == ref), None)
    board.get_footprint_pads.side_effect = lambda fp: pads.get(fp.ref, [])
    board.get_pad_by_number.side_effect = lambda fp, num: next(
        (p for p in pads.get(fp.ref, []) if str(p.number) == str(num)), None)
    board.get_bounding_boxes.side_effect = lambda items: [
        SimpleNamespace(pos=SimpleNamespace(x=it.position.x - 300_000,
                                            y=it.position.y - 300_000),
                        size=SimpleNamespace(x=600_000, y=600_000),
                        inflate=lambda _d: None)
        for it in items]
    track = Track(uuid="t1", start=SimpleNamespace(x=10_000_000, y=10_000_000),
                  end=SimpleNamespace(x=20_000_000, y=10_000_000),
                  net_name="N", width_mm=0.25, layer=BoardLayer.BL_F_Cu)
    return board, [r1, r2], [track]


def _dock(main_window, tmp_path):
    root = _root(tmp_path, _record())
    dock = TreesDock(main_window)
    dock.set_root_file(root)
    return dock, root


# ── Д-1 / Д-2: the WORKER passes the profile, so cell copper goes back ──────

def _cell_copper_root(tmp_path):
    """`_root` plus an entry whose pads ARE the piece's — the "duplicates cell copper" case of
    Д-2 (acceptance 23.10)."""
    dup = {"net": "N", "name": "dup__a__b", "pads": ["A.1", "B.1"],
           "anchor_role": "A", "anchor_pad": "1",
           "tracks": [{"start_along_mm": 0.0, "start_across_mm": 0.0,
                       "end_along_mm": 10.0, "end_across_mm": 0.0, "width_mm": 0.25,
                       "layer": "F.Cu", "net_from_role": "A", "net_from_role_pad": "1"}]}
    root = tmp_path / "root.sexp"
    root.write_text(dict_to_sexp({
        "cells": {"c": {"components": [{"role": "R", "offset_along_mm": 0.0,
                                        "offset_across_mm": 0.0}]}},
        "entities": [{"name": "e_a", "cell": "c", "cluster": "A"},
                     {"name": "e_b", "cell": "c", "cluster": "B"}],
        "net_traces": [dup],
        "trees": [{"name": "t", "anchor": {"origin": True}, "nodes": [
            {"ref": "e_a", "kind": "placement", "xy": [0.0, 0.0]},
            {"ref": "e_b", "kind": "placement", "xy": [0.0, 0.0]},
            {"ref": "dup__a__b", "kind": "net_trace"}]}],
    }, format_number=2), encoding="utf-8")
    return root


def _own_the_whole_piece(monkeypatch, seen):
    """Make the cell own the piece the worker reads, and RECORD the `config_path` the door passed.

    The ownership itself has its own cells (`tests/net/test_internode_cell_copper.py`); what this
    door cell must prove is that the WORKER forwards the profile — the mutation "the worker
    passes `config_path=None`" has no other way to be caught."""
    import kicadstamp.internode_cell_copper as module
    from kicadstamp.internode_cell_copper import CellCopperMap

    def fake(adapter, cfg, config_path, tree, *, sheet_names=None, live=None, registry=None):
        seen["config_path"] = config_path
        seen["live"] = live is not None          # the seam: one read per run
        return CellCopperMap(uuids={"t1"}, tracks=1, by_cell={"c": 1})

    monkeypatch.setattr(module, "tree_cell_copper", fake)


def _the_worker_gets_our_board(board, monkeypatch):
    """Patch the adapter factory WHERE THE WORKER LOOKS IT UP (Д-4, CI 23.10).

    `gui/docks/trees_dock.py` binds the name at module level
    (`from kicadstamp.adapter_factory import create_board_adapter`), so patching
    `kicadstamp.adapter_factory.create_board_adapter` left the worker building a
    REAL adapter — it read the live board of whatever KiCad happened to be open.
    That made the two cells below green on every developer machine and red on CI
    (`kipy.errors.ConnectionError: Failed to connect to KiCad`). The fix is the
    patch target; `tests/conftest.py::_no_live_kicad` is the guard that makes the
    same mistake impossible to hide anywhere else."""
    import gui.docks.trees_dock as trees_dock_mod

    monkeypatch.setattr(trees_dock_mod, "create_board_adapter",
                        lambda **kwargs: board)


def _run_reread_worker(tmp_path, *, selected=()):
    """The real worker: it builds its own adapter (our double) and reads the profile."""
    from gui.docks.trees_dock import run_internode_reread_worker
    from kicadstamp.config.loader import load_config

    board, fps, items = _board()
    # `_board()` leaves the copper getters as auto-mocks (they iterate empty), and the worker
    # reads the WHOLE board through them — wire the fixture's own track in.
    board.get_tracks.return_value = list(items)
    board.get_vias.return_value = []
    board.get_selected_items.return_value = list(selected)
    loaded = load_config(str(tmp_path / "root.sexp"))
    cfg = loaded[0] if isinstance(loaded, tuple) else loaded
    tree = next(t for t in cfg.trees if t.name == "t")
    return run_internode_reread_worker({
        "cfg": cfg, "tree": tree, "config_path": str(tmp_path / "root.sexp"),
        # The fixture's footprints carry no sheet path, so the sheet->name map would only make
        # every component unmatched; the nodes are matched by Cluster alone.
        "sheet_names": {}}), board


def test_the_worker_forwards_the_profile_and_names_the_duplicate(tmp_path, monkeypatch):
    """Д-1 + Д-2 (acceptance 23.10): the re-read WORKER hands the profile it carries to the
    classifier (`payload["config_path"]`), the piece then loses the cell's copper (nothing
    added), and the stored entry whose pads are that piece is NOT called "no longer on the
    board" — it is named as a duplicate of cell copper. Mutations 'the worker passes None' and
    'the duplicate goes to `missing`' each turn this red."""
    from kicadstamp.config import format_version

    monkeypatch.setattr(format_version, "CURRENT_FORMAT", 2)   # the fixture is a format-2 file
    root = _cell_copper_root(tmp_path)
    board, _fps, _items = _board()
    _the_worker_gets_our_board(board, monkeypatch)
    seen = {}
    _own_the_whole_piece(monkeypatch, seen)

    result, _board_used = _run_reread_worker(tmp_path)
    plan = result["plan"]

    assert seen["config_path"] == str(root)      # the door passed the profile through
    # И1: the run takes the board reading ONCE and hands it to the map (the seam's point is
    # still "one read per run", now shared with the connectivity context).
    assert seen["live"] is True
    assert plan.added == []                      # no fresh record from a cell's own copper
    assert any("cell copper left to cells: 1 tracks" in w for w in plan.warnings), \
        plan.warnings


def test_the_worker_forwards_the_profile_on_a_selection_too(tmp_path, monkeypatch):
    """Д-1, the selection branch: the AREA is the selection and the profile still reaches the
    classifier — the piece is dropped just the same."""
    from kicadstamp.config import format_version

    monkeypatch.setattr(format_version, "CURRENT_FORMAT", 2)
    root = _cell_copper_root(tmp_path)
    board, _fps, items = _board()
    board.get_selected_items.return_value = list(items)
    _the_worker_gets_our_board(board, monkeypatch)
    seen = {}
    _own_the_whole_piece(monkeypatch, seen)

    result, _board_used = _run_reread_worker(tmp_path, selected=items)

    assert result["narrowed_to_selection"] is True
    assert seen["config_path"] == str(root)
    assert result["plan"].added == []
    assert any("cell copper left to cells" in w for w in result["plan"].warnings)


# ── the finish path ───────────────────────────────────────────────────────

def test_finish_adds_nodes_marks_missing_and_stages(main_window, tmp_path):
    dock, root = _dock(main_window, tmp_path)
    tree = dock._trees[0]
    board, fps, items = _board()
    plan = plan_internode_reread(board, dock._cfg, tree, config_path=None, area_items=items,
                                 area_footprints=fps)

    assert len(plan.added) == 1 and plan.missing == ["gone__a__z"]
    added_identity = plan.added[0].identity

    dock._finish_reread_internode_copper({
        "plan": plan,
        "cfg": apply_reread_plan(dock._cfg, plan),
        "tree": tree,
        "added": [added_identity],
        "narrowed_to_selection": True,
    })

    # Т1.4 (plan_2026_09_16_copper_pseudo_node): the new unit goes to the tree
    # ROOT — exactly where it went before 2026-09-16 — and NO container is
    # created, since the view's "Copper" pseudo-node now does the folding
    node = tree.nodes[-1]
    assert node.kind == "net_trace" and node.ref == added_identity
    assert node.xy is None
    assert not [n for n in tree.nodes if n.kind == "copper"]
    # Denis' pre-existing root-level copper node was NOT touched or moved
    assert "gone__a__z" in [n.ref for n in tree.nodes]

    # nothing was removed: the unfound record stays a node AND a record
    assert "gone__a__z" in [n.ref for n in tree.nodes]
    assert "gone__a__z" in [nt.name for nt in dock._cfg.net_traces]

    # the stale mark is session presentation only
    assert dock._stale_net_traces == {"gone__a__z"}
    stale_node = next(n for n in tree.nodes if n.ref == "gone__a__z")
    assert _STALE_NET_TRACE_TAG in dock._node_item_text(stale_node, stale=True)
    assert _STALE_NET_TRACE_TAG not in dock._node_item_text(stale_node)

    # staged into the working set: the fresh record is in the file, the missing
    # one is untouched, and the dock is dirty (File > Save persists)
    data = sexp_to_dict(root.read_text(encoding="utf-8"))
    entries = {e.get("name") or e.get("net"): e for e in data["net_traces"]}
    assert set(entries) == {"gone__a__z", added_identity}
    fresh = entries[added_identity]
    assert fresh["pads"] == ["A.1", "B.1"]
    assert fresh["tracks"][0]["net_from_role"] == "A"
    assert "net" not in fresh["tracks"][0]
    assert dock._dirty is True


def test_finish_uses_an_existing_container_however_it_is_named(main_window, tmp_path):
   """С9: a tree that ALREADY has a container keeps using it — the new copper
   node goes inside THAT one (found at any depth) and no second container is
   created."""
   record = _record()
   nodes = [
       {"ref": "e_a", "kind": "placement", "xy": [0.0, 0.0]},
       {"ref": "e_b", "kind": "placement", "xy": [0.0, 0.0]},
       {"ref": "my_copper", "kind": "copper", "children": [
           {"ref": record["name"], "kind": "net_trace"}]},
   ]
   root = _root(tmp_path, record, nodes=nodes)
   dock = TreesDock(main_window)
   dock.set_root_file(root)
   tree = dock._trees[0]
   board, fps, items = _board()
   plan = plan_internode_reread(board, dock._cfg, tree, config_path=None, area_items=items,
                                area_footprints=fps)
   assert len(plan.added) == 1
   added_identity = plan.added[0].identity

   dock._finish_reread_internode_copper({
       "plan": plan, "cfg": apply_reread_plan(dock._cfg, plan), "tree": tree,
       "added": [added_identity], "narrowed_to_selection": True})

   containers = [n for n in tree.nodes if n.kind == "copper"]
   assert [c.ref for c in containers] == ["my_copper"]   # no second one
   assert [c.ref for c in containers[0].children] == [record["name"],
                                                      added_identity]


def test_finish_ignores_a_node_merely_named_copper(
       main_window, tmp_path, caplog):
   """Т1.4 supersedes С9's name-substitution rule: this path no longer creates a
   container at all, so a node that merely OWNS the name "copper" (here an
   ordinary external node) is neither mistaken for one nor renamed. The fresh
   copper goes to the ROOT, the look-alike node stays byte-for-byte as it was,
   and nothing is logged about a name that is no longer being taken."""
   record = _record()
   nodes = [
       {"ref": "e_a", "kind": "placement", "xy": [0.0, 0.0]},
       {"ref": "e_b", "kind": "placement", "xy": [0.0, 0.0]},
       # an ordinary (external) node already OWNS the name "copper"
       {"ref": "copper", "kind": "external", "xy": [0.0, 0.0]},
   ]
   root = _root(tmp_path, record, nodes=nodes)
   dock = TreesDock(main_window)
   dock.set_root_file(root)
   tree = dock._trees[0]
   board, fps, items = _board()
   plan = plan_internode_reread(board, dock._cfg, tree, config_path=None, area_items=items,
                                area_footprints=fps)
   added_identity = plan.added[0].identity

   with caplog.at_level(logging.INFO):
       dock._finish_reread_internode_copper({
           "plan": plan, "cfg": apply_reread_plan(dock._cfg, plan), "tree": tree,
           "added": [added_identity], "narrowed_to_selection": True})

   assert not [n for n in tree.nodes if n.kind == "copper"]
   assert tree.nodes[-1].ref == added_identity
   # the node that OWNED the name is untouched — same ref, still the same kind
   lookalike = next(n for n in tree.nodes if n.ref == "copper")
   assert lookalike.kind == "external"
   assert [n.ref for n in tree.nodes].count("copper") == 1
   assert not any("is taken by another node" in r.getMessage()
                  for r in caplog.records)


def test_finish_with_nothing_changed_keeps_the_tree_and_is_clean(main_window, tmp_path):
    """A re-read that finds nothing new and loses nothing adds no node, marks
    nothing, and still reports (the Log) — no dialog, no exception."""
    dock, root = _dock(main_window, tmp_path)
    tree = dock._trees[0]
    board, fps, items = _board()
    # make the stored record match the board exactly -> unchanged, no additions
    stored = {
        "net": "N", "name": "match__a__b", "pads": ["A.1", "B.1"],
        "anchor_role": "A", "anchor_pad": "1",
        "tracks": [{"start_along_mm": 0.0, "start_across_mm": 0.0,
                    "end_along_mm": 10.0, "end_across_mm": 0.0,
                    "width_mm": 0.25, "layer": "F.Cu",
                    "net_from_role": "A", "net_from_role_pad": "1"}],
    }
    root.unlink()
    root = _root(tmp_path, stored)
    dock.set_root_file(root)
    tree = dock._trees[0]
    plan = plan_internode_reread(board, dock._cfg, tree, config_path=None, area_items=items,
                                 area_footprints=fps)
    assert plan.unchanged == ["match__a__b"]
    before = len(tree.nodes)
    dock._finish_reread_internode_copper({
        "plan": plan, "cfg": apply_reread_plan(dock._cfg, plan), "tree": tree,
        "added": [], "narrowed_to_selection": False})

    assert len(tree.nodes) == before
    assert dock._stale_net_traces == set()


# ── Э2 (plan_2026_09_12_busy_indicator): the guard widget ──────────────────
# A menu-only flow has no dock button to disable, so the Tools-menu QAction
# itself is handed to start_long_op: greyed out while the operation runs, a
# second click on the same entry therefore refused. These tests pin both halves
# — the wiring (the right Action per flow) and the behaviour.

def test_dock_hub_delegates_hand_the_menu_action_down(real_main_window, monkeypatch):
    """Every Tools → Trees delegate passes ITS OWN QAction down to the dock
    method — the action that the user actually clicked, not a guess. Since
    plan_2026_10_13_trees_menus_cleanup Ч2 the three tree-scoped delegates also
    pass the TREE (`None` from Tools = the dock's active tab; the tree ROOT's
    context menu passes its own)."""
    hub = real_main_window._dock_hub
    dock = hub.trees_dock
    seen = {}
    for name in ("_on_redraw_selected", "_on_redraw_whole_tree",
                 "_on_reread_internode_copper",
                 "_on_identify_selected_copper"):
        seen[name] = []
        monkeypatch.setattr(
            dock, name,
            (lambda n: lambda *args, **kwargs: seen[n].append(args))(name))

    hub.redraw_selected()
    hub.redraw_whole_tree()
    hub.reread_internode_copper()
    hub.identify_selected_copper()

    assert seen["_on_redraw_selected"] == [
        (real_main_window.redraw_selected_action, None)]
    assert seen["_on_redraw_whole_tree"] == [
        (real_main_window.redraw_whole_tree_action, None)]
    assert seen["_on_reread_internode_copper"] == [
        (real_main_window.reread_internode_action, None)]
    assert seen["_on_identify_selected_copper"] == [
        (real_main_window.identify_copper_action,)]


def test_reread_internode_copper_disables_the_menu_action_while_it_runs(
        main_window, tmp_path, monkeypatch, qapp):
    """The action handed in is start_long_op's guard widget: it reaches the
    worker as the ONLY widget, is disabled for the whole read, and is enabled
    again once the read finishes (the worker fails here — the release path is
    the same one for success and failure).

    Called WITHOUT a trigger (the direct/test entry point) the list stays empty
    and the action is not touched at all."""
    import gui.docks.trees_dock as trees_dock_mod
    from PyQt6.QtGui import QAction
    from gui.worker import start_long_op as real_start_long_op
    from tests.gui.conftest import _pump

    dock, _root_path = _dock(main_window, tmp_path)
    action = QAction("Reread inter-node copper")
    assert action.isEnabled()

    widgets_seen = []
    enabled_seen = []

    def spy_start_long_op(connection, widgets, fn, on_success, on_error,
                          *args, **kwargs):
        widgets_seen.append(list(widgets))
        return real_start_long_op(connection, widgets, fn, on_success, on_error,
                                  *args, **kwargs)

    def fake_worker(_payload):
        enabled_seen.append(action.isEnabled())
        raise RuntimeError("stop here — this test is about the guard widget")

    monkeypatch.setattr(trees_dock_mod, "start_long_op", spy_start_long_op)
    monkeypatch.setattr(trees_dock_mod, "run_internode_reread_worker", fake_worker)

    dock._on_reread_internode_copper(action)
    _pump(qapp, lambda: not main_window.connection.long_op_active)

    assert widgets_seen == [[action]]
    assert enabled_seen == [False], "the QAction stayed enabled while the read ran"
    assert action.isEnabled(), "the QAction was not restored after the read"

    dock._on_reread_internode_copper()
    _pump(qapp, lambda: not main_window.connection.long_op_active)

    assert widgets_seen == [[action], []]
    assert enabled_seen == [False, True], \
        "a trigger-less call must not touch the menu action"


@pytest.fixture(autouse=True)
def _active_graph_root(tmp_path):
    """У3.5 A, class (в): the format-3 writer resolves a reference's UUID against
    the ACTIVE GRAPH ROOT. These cells write a self-contained config; the root is
    a path that does NOT exist, so the stamp indexes THIS write's own records
    (config/format3._build_format3_index) — the format-3 product path, no
    on-disk graph walked. Under format 2 (< 3) the root is never consulted."""
    from kicadstamp.config_working_set import set_active_graph_root

    set_active_graph_root(tmp_path / "active_root.sexp")
    yield
    set_active_graph_root(None)
