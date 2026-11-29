# tests/net/test_internode_select_reread_context.py
"""Cells а–к of plan_2026_11_29_internode_select_reread_context (И1).

The defect: «Select inter-node copper» subtracts the cell copper from what it
selects, so the re-read that follows splits a path whose middle is gone — the
pads behind it became unreachable, signatures shrank, and five links came out
`stub`/`cluster`. The fix keeps the cell copper as CONNECTIVITY CONTEXT: it
re-joins the geometry split, the record keeps its full signature, and only the
SELECTED pieces become its geometry.

Every cell drives the REAL paths — `internode_units` is the Select door and
`plan_internode_reread` the ReRead plan, both through `_classify_area` — on
small in-memory boards. Only the ownership map is supplied at its existing seam
(`internode_cell_copper.tree_cell_copper`, the same patch the Codex probe uses):
a registry and a PLACE pass are each proven by their own cells elsewhere.

Test names describe the PROPERTY (rule §37); each docstring names its plan cell.
"""
import dataclasses

from kicadstamp.config import Config, Entity, NetTrace, TemplateTrack
from kicadstamp.internode_capture import (
    _classify_area,
    apply_reread_plan,
    internode_units,
    plan_internode_reread,
)
from kicadstamp.internode_cell_copper import CellCopperMap, area_context

from tests.gui.test_select_internode_copper import (
    _Board, _fp, _node, _one_bridge_cfg, _pad, _track, _tree, _via,
)

CFG_PATH = "memory/config.sexp"
SHEETS = {"S": "S"}


# ── fixtures ───────────────────────────────────────────────────────────────

def _own(monkeypatch, *uuids):
    """The ownership map at its existing seam — `tree_cell_copper` itself.

    Both proofs (registry key, PLACE) end in this map, so a cell that pins the
    CONTEXT needs only the answer: which live uuids are a cell's."""
    stub = CellCopperMap(uuids=set(uuids), tracks=len(uuids))
    monkeypatch.setattr("kicadstamp.internode_cell_copper.tree_cell_copper",
                        lambda *args, **kwargs: stub)
    return stub


def _classify(board, cfg, area, fps, tree=None):
    return _classify_area(board, cfg, tree or cfg.trees[0], config_path=CFG_PATH,
                          area_items=area, area_footprints=fps, sheet_names=SHEETS)


def _select(board, cfg, area, fps):
    units, _discarded, _warnings = internode_units(
        board, cfg, cfg.trees[0], config_path=CFG_PATH, area_items=area,
        area_footprints=fps, sheet_names=SHEETS)
    return units


def _pads(unit):
    return {(p.ref, p.pad) for p in unit.pads}


def _uuids(items):
    return sorted(str(item.uuid) for item in items)


def _bridge(a_mm, b_mm, y_mm, net="N", cell_uuid=None):
    """A cell-owned first half and a free second half between two pads."""
    cell = _track(a_mm, y_mm, (a_mm + b_mm) / 2, y_mm, net, f"cell-{y_mm}")
    free = _track((a_mm + b_mm) / 2, y_mm, b_mm, y_mm, net, f"free-{y_mm}")
    return cell, free


def _two_pads_board(y_mm=10.0):
    fps = [_fp("R1", "A", "A", 10.0, y_mm), _fp("R2", "B", "B", 30.0, y_mm)]
    pads = {"R1": [_pad("1", "N", 10.0, y_mm)],
            "R2": [_pad("1", "N", 30.0, y_mm)]}
    cell, free = _bridge(10.0, 30.0, y_mm)
    return _Board(fps, pads, [cell, free]), fps, cell, free


def _record(name="rec", pads=("A.1", "B.1")):
    return NetTrace(name=name, net="N", anchor_role="A", anchor_pad="1",
                    anchor_cluster="A", anchor_rotation_deg=0.0, pads=list(pads),
                    tracks=[TemplateTrack(
                        start_along_mm=0.0, start_across_mm=0.0,
                        end_along_mm=20.0, end_across_mm=0.0,
                        width_mm=0.25, layer="F.Cu",
                        net_from_role="A", net_from_role_pad="1")])


# ── а: A-pad → cell-track → free-track → B-pad ────────────────────────────

def test_a_cell_track_keeps_the_bridge_when_the_selection_lost_it(monkeypatch):
    """Cell а: Select takes only `free`; the re-read on that selection must
    still produce ONE unit with BOTH pads — the cell half is connectivity, not
    geometry."""
    board, fps, cell, free = _two_pads_board()
    cfg = _one_bridge_cfg()
    _own(monkeypatch, "cell-10.0")

    selected = _select(board, cfg, [cell, free], fps)
    assert _uuids(p for unit in selected for p in unit.tracks) == ["free-10.0"]

    reread = _classify(board, cfg, [free], fps)
    assert len(reread.units) == 1
    assert _uuids(reread.units[0].tracks) == ["free-10.0"]
    assert _pads(reread.units[0]) == {("R1", "1"), ("R2", "1")}
    assert reread.context_only == 0


# ── б: the restored path runs through a cell via and a layer change ───────

def test_a_cell_via_restores_the_path_and_never_enters_the_record(monkeypatch):
    """Cell б: the pad→free→cell-via→cell B.Cu leg→free→pad chain comes back as
    one connection; the via and the leg are context, never geometry."""
    from kicadstamp.domain.board import BoardLayer

    fps = [_fp("R1", "A", "A", 10.0, 10.0), _fp("R2", "B", "B", 40.0, 30.0)]
    pads = {"R1": [_pad("1", "N", 10.0, 10.0)],
            "R2": [_pad("1", "N", 40.0, 30.0)]}
    free_f = _track(10.0, 10.0, 20.0, 10.0, "N", "free-f")
    cell_f = _track(20.0, 10.0, 30.0, 10.0, "N", "cell-f")
    via = _via(30.0, 10.0, "N", "cell-via")
    cell_b = _track(30.0, 10.0, 30.0, 20.0, "N", "cell-b")
    cell_b.layer = BoardLayer.BL_B_Cu
    free_b = _track(30.0, 20.0, 40.0, 30.0, "N", "free-b")
    free_b.layer = BoardLayer.BL_B_Cu
    board = _Board(fps, pads, [free_f, cell_f, cell_b, free_b], vias=[via])
    cfg = _one_bridge_cfg()
    _own(monkeypatch, "cell-f", "cell-b", "cell-via")

    selected = _select(board, cfg, [*board.get_tracks(), via], fps)
    assert _uuids(p for unit in selected for p in unit.vias) == []

    items = [p for unit in selected for p in (*unit.tracks, *unit.vias)]
    reread = _classify(board, cfg, items, fps)
    assert len(reread.units) == 1
    unit = reread.units[0]
    assert _uuids(unit.tracks) == ["free-b", "free-f"]
    assert unit.vias == []                       # the cell via stays on the board
    assert _pads(unit) == {("R1", "1"), ("R2", "1")}


# ── в: a free branch between one node's pads, context reaching another ────

def test_a_free_branch_stays_inter_node_when_the_context_reaches_the_other_node(
        monkeypatch):
    """Cell в (the live SOURCE shape): the selection keeps both pads of ONE node;
    the branch to the OTHER node's pad is cell copper. Without context the unit
    reads `cluster`; with it the link is the inter-node connection it is."""
    fps = [_fp("R1", "A", "A", 10.0, 10.0), _fp("R2", "A2", "A", 30.0, 10.0),
           _fp("R3", "B", "B", 20.0, 20.0)]
    pads = {"R1": [_pad("1", "N", 10.0, 10.0)],
            "R2": [_pad("1", "N", 30.0, 10.0)],
            "R3": [_pad("1", "N", 20.0, 20.0)]}
    left = _track(10.0, 10.0, 20.0, 10.0, "N", "free-left")
    right = _track(20.0, 10.0, 30.0, 10.0, "N", "free-right")
    branch = _track(20.0, 10.0, 20.0, 20.0, "N", "cell-branch")
    board = _Board(fps, pads, [left, right, branch])
    cfg = _one_bridge_cfg()
    _own(monkeypatch, "cell-branch")

    selected = _select(board, cfg, [left, right, branch], fps)
    assert len(selected) == 1
    assert _pads(selected[0]) == {("R1", "1"), ("R2", "1"), ("R3", "1")}

    items = [p for unit in selected for p in unit.tracks]
    reread = _classify(board, cfg, items, fps)
    assert len(reread.units) == 1, reread.discarded
    assert _pads(reread.units[0]) == {("R1", "1"), ("R2", "1"), ("R3", "1")}
    assert _uuids(reread.units[0].tracks) == ["free-left", "free-right"]


# ── г: a whole selected set next to unselected links ─────────────────────

def _two_bridges_cfg():
    entities = [Entity(name="e_a", cell="c", cluster="A", sheet="S"),
                Entity(name="e_b", cell="c", cluster="B", sheet="S"),
                Entity(name="e_c", cell="c", cluster="C", sheet="S"),
                Entity(name="e_d", cell="c", cluster="D", sheet="S")]
    tree = _tree("t", [_node("e_a"), _node("e_b"), _node("e_c"), _node("e_d"),
                       _node("rec-1", "net_trace"), _node("rec-2", "net_trace")])
    return Config(entities=entities, trees=[tree],
                  net_traces=[_record("rec-1", ("A.1", "B.1")),
                              _record("rec-2", ("C.1", "D.1"))])


def test_only_the_selected_links_are_re_read_and_the_neighbour_is_left_alone(
        monkeypatch):
    """Cell г: two healthy links on the board; the selection covers ONE. Its
    record is untouched-or-updated, the neighbour is `not_in_selection` — never
    `missing`, never a fresh record."""
    fps = [_fp("R1", "A", "A", 10.0, 10.0), _fp("R2", "B", "B", 30.0, 10.0),
           _fp("R3", "C", "C", 10.0, 50.0), _fp("R4", "D", "D", 30.0, 50.0)]
    pads = {f"R{i}": [_pad("1", "N", x, y)] for i, x, y in
            ((1, 10.0, 10.0), (2, 30.0, 10.0), (3, 10.0, 50.0), (4, 30.0, 50.0))}
    cell1, free1 = _bridge(10.0, 30.0, 10.0)
    cell2, free2 = _bridge(10.0, 30.0, 50.0)
    board = _Board(fps, pads, [cell1, free1, cell2, free2])
    cfg = _two_bridges_cfg()
    _own(monkeypatch, "cell-10.0", "cell-50.0")

    selected = _select(board, cfg, [cell1, free1, cell2, free2], fps)
    first = next(u for u in selected if ("R1", "1") in _pads(u))
    items = [p for p in (*first.tracks, *first.vias)]

    plan = plan_internode_reread(board, cfg, cfg.trees[0], config_path=CFG_PATH,
                                 area_items=items, area_footprints=fps,
                                 sheet_names=SHEETS, narrowed=True)
    assert plan.added == []
    assert plan.missing == []
    assert plan.not_in_selection == ["rec-2"]
    assert [captured.identity for captured, _counts in plan.updated] in ([], ["rec-1"])
    assert "rec-1" not in plan.not_in_selection


# ── д: a partially selected piece with an unselected FREE bridge ─────────

def test_an_unselected_free_bridge_is_not_used_as_context(monkeypatch):
    """Cell д: only the FIRST half is selected. The unselected free bridge stays
    out — the area is not widened, and the stub it leaves is a stub."""
    fps = [_fp("R1", "A", "A", 10.0, 10.0), _fp("R2", "B", "B", 30.0, 10.0)]
    pads = {"R1": [_pad("1", "N", 10.0, 10.0)],
            "R2": [_pad("1", "N", 30.0, 10.0)]}
    first = _track(10.0, 10.0, 20.0, 10.0, "N", "free-first")
    second = _track(20.0, 10.0, 30.0, 10.0, "N", "free-second")
    board = _Board(fps, pads, [first, second])
    cfg = _one_bridge_cfg()
    _own(monkeypatch)                            # no cell copper at all

    reread = _classify(board, cfg, [first], fps)
    assert reread.units == []
    assert reread.discarded.get("stub") == 1
    assert reread.context_only == 0


# ── е: only cell copper selected / nothing selected ─────────────────────

def test_cell_copper_alone_is_counted_and_the_empty_area_changes_nothing(
        monkeypatch):
    """Cell е: a selected bridge that is cell copper ENTIRELY is counted and
    dropped (no record, no `stub`); a lone cell piece moored to one pad is a
    stub it always was; an EMPTY area produces nothing at all."""
    fps = [_fp("R1", "A", "A", 10.0, 10.0), _fp("R2", "B", "B", 30.0, 10.0)]
    pads = {"R1": [_pad("1", "N", 10.0, 10.0)],
            "R2": [_pad("1", "N", 30.0, 10.0)]}
    all_cell = _track(10.0, 10.0, 30.0, 10.0, "N", "cell-all")
    board = _Board(fps, pads, [all_cell])
    cfg = _one_bridge_cfg()
    _own(monkeypatch, "cell-all")

    only_cell = _classify(board, cfg, [all_cell], fps)
    assert only_cell.units == []
    assert only_cell.cell_only == 1
    assert only_cell.context_only == 0

    empty = _classify(board, cfg, [], fps)
    assert empty.units == [] and empty.discarded == {}
    assert empty.cell_only == 0 and empty.context_only == 0


# ── ж: a pad stays a terminator; a foreign net is not joined ─────────────

def test_a_pad_terminates_the_restored_path_and_a_foreign_net_adds_no_pads(
        monkeypatch):
    """Cell ж: the middle pad terminates the unit — restoring the cell half does
    NOT connect across it; and a piece of another net sharing a joint adds no
    pad to the record (pads are moored by their OWN net)."""
    fps = [_fp("R1", "A", "A", 10.0, 10.0), _fp("RM", "AM", "A", 20.0, 10.0),
           _fp("R2", "B", "B", 30.0, 10.0)]
    pads = {"R1": [_pad("1", "N", 10.0, 10.0)],
            "RM": [_pad("1", "N", 20.0, 10.0)],
            "R2": [_pad("1", "N", 30.0, 10.0)]}
    cell = _track(10.0, 10.0, 20.0, 10.0, "N", "cell-term")
    free = _track(20.0, 10.0, 30.0, 10.0, "N", "free-term")
    foreign = _track(20.0, 10.0, 20.0, 5.0, "X", "foreign")
    board = _Board(fps, pads, [cell, free, foreign])
    cfg = _one_bridge_cfg()
    _own(monkeypatch, "cell-term")

    reread = _classify(board, cfg, [free], fps)
    assert len(reread.units) == 1
    unit = reread.units[0]
    assert _pads(unit) == {("RM", "1"), ("R2", "1")}      # never across the pad
    assert "foreign" not in _uuids(unit.tracks)           # foreign net is no geometry


# ── з: an existing record keeps its identity across Select → ReRead ──────

def test_an_existing_record_keeps_its_identity_when_select_preceded_the_reread(
        monkeypatch):
    """Cell з: the record already matches the full signature; running Select and
    then TWO re-reads adds nothing, loses nothing, and keeps the record's own
    uuid and name."""
    board, fps, cell, free = _two_pads_board()
    cfg = _one_bridge_cfg()
    cfg = dataclasses.replace(
        cfg, net_traces=[_record("rec")],
        trees=[_tree("t", [_node("e_a"), _node("e_b"), _node("rec", "net_trace")])])
    _own(monkeypatch, "cell-10.0")

    selected = _select(board, cfg, [cell, free], fps)
    items = [p for unit in selected for p in (*unit.tracks, *unit.vias)]

    for _round in range(2):
        plan = plan_internode_reread(board, cfg, cfg.trees[0],
                                     config_path=CFG_PATH, area_items=items,
                                     area_footprints=fps, sheet_names=SHEETS,
                                     narrowed=True)
        assert plan.added == [], plan.warnings
        assert plan.missing == []
        after = apply_reread_plan(cfg, plan)
        assert after.net_traces[0].uuid == cfg.net_traces[0].uuid
        assert after.net_traces[0].name == "rec"


# ── и: the control — a whole-board pass does not change ─────────────────

def test_a_whole_board_pass_is_untouched_by_the_context(monkeypatch):
    """Cell и (control): with no cell copper, a whole-board classification is
    the same classification as before — every unit kept, nothing subtracted,
    nothing context-only."""
    board, fps, _cell, _free = _two_pads_board()
    cfg = _one_bridge_cfg()
    _own(monkeypatch)                            # no cell copper at all

    whole = _classify(board, cfg, [*board.get_tracks(), *board.get_vias()], fps)
    assert len(whole.units) == 1
    assert whole.subtracted == 0 and whole.cell_only == 0 and whole.context_only == 0
    doors = _select(board, cfg, [*board.get_tracks(), *board.get_vias()], fps)
    assert _uuids(p for u in doors for p in (*u.tracks, *u.vias)) == \
        _uuids(p for u in whole.units for p in (*u.tracks, *u.vias))


# ── к: the context IS the proven map — both routes, and nothing more ────

def test_the_context_is_exactly_the_proven_cell_copper(monkeypatch):
    """Cell к: the context carries every proven piece (a registry key and a
    PLACE slot end in the same map) and NO unproven one; with no profile the
    board is not read at all."""
    board, fps, cell, free = _two_pads_board()
    cfg = _one_bridge_cfg()
    _own(monkeypatch, "cell-10.0")

    context = area_context(board, cfg, cfg.trees[0], CFG_PATH, [free],
                           sheet_names=SHEETS)
    assert _uuids(context.items) == ["cell-10.0"]
    assert context.selected == {"free-10.0"}
    assert _uuids(context.merged([free])) == ["cell-10.0", "free-10.0"]
    assert context.selected == {"free-10.0"}, "context never widens the area"

    reads = {"n": 0}

    class _Counting(_Board):
        def get_tracks(self):
            reads["n"] += 1
            return super().get_tracks()

    no_profile = area_context(_Counting(fps, {}, [cell]), cfg, cfg.trees[0],
                              None, [free], sheet_names=SHEETS)
    assert no_profile.items == [] and reads["n"] == 0


# ── the integration: BOTH real doors, to the records of the plan ────────

def test_the_select_then_reread_path_reaches_the_same_existing_record(monkeypatch):
    """The plan's integration requirement: the selection comes from the REAL
    Select door (`internode_units`) and is handed to the REAL plan
    (`plan_internode_reread`, narrowed) — the existing record is found by its
    full signature, not re-created."""
    board, fps, cell, free = _two_pads_board()
    cfg = _one_bridge_cfg()
    cfg = dataclasses.replace(
        cfg, net_traces=[_record("rec")],
        trees=[_tree("t", [_node("e_a"), _node("e_b"), _node("rec", "net_trace")])])
    _own(monkeypatch, "cell-10.0")
    reads = {"n": 0}

    class _Counting(_Board):
        def get_tracks(self):
            reads["n"] += 1
            return super().get_tracks()

    board = _Counting(fps, {"R1": board._pads["R1"], "R2": board._pads["R2"]},
                      [cell, free])
    selected = _select(board, cfg, [cell, free], fps)
    items = [p for unit in selected for p in (*unit.tracks, *unit.vias)]
    reads_before = reads["n"]

    plan = plan_internode_reread(board, cfg, cfg.trees[0], config_path=CFG_PATH,
                                 area_items=items, area_footprints=fps,
                                 sheet_names=SHEETS, narrowed=True)

    assert plan.added == [], plan.warnings
    assert plan.missing == []
    assert reads["n"] - reads_before == 1, "ONE board read for the whole re-read"
