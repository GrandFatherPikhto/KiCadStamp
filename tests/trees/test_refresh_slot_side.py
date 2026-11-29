# tests/trees/test_refresh_slot_side.py
"""Cells а–ж of plan_2026_11_29_refresh_existing_component_sides (С1).

A cell slot's component record may carry `layer:` when the part stands on the
side OTHER than the cell's own; no `layer:` means «the cell's side». Re-reading
geometry used to update offsets/angle only, so a slot whose part moved F→B kept
saying F and every clone placed it on F again. The side is now normalized by the
SAME rule the new-role branch and the 19.11 mirror plan use
(`CellFrame.layer_to_cell`) and applied through the SAME door the GUI uses
(`cell_geometry_refresh.apply_component_update`).

Every cell drives the real `build_refresh_plan` → the GUI's application protocol
→ `load_cell` → `ClonePositionCalculator` (the clone's own layer choice), so the
assertions are about the final placement, not about the plan's dictionary.

Test names describe the PROPERTY (rule §37); each docstring names its plan cell.
"""
from contextlib import nullcontext
from unittest.mock import patch

from kicadstamp.cell_geometry_refresh import build_refresh_plan
from kicadstamp.cell_slot_side import apply_component_update
from kicadstamp.config import ClonePlacement, Config, load_cell
from kicadstamp.config.sexp_format import dict_to_sexp, sexp_to_dict
from kicadstamp.domain.board import BoardLayer
from kicadstamp.placement.services.clone_position_calculator import ClonePositionCalculator
from kicadstamp.utils.layers import layer_to_str

from tests.trees.test_cell_geometry_refresh import _FakeAdapter, _fp

FRONT = BoardLayer.BL_F_Cu
BACK = BoardLayer.BL_B_Cu


# ── the team of doubles: adapter, plan, application, final sides ───────────

class _Adapter(_FakeAdapter):
    def temporarily_ignore_selection(self, _ignore):
        return nullcontext()


def _board(*pairs):
    """[(ref, role, x, layer)] -> (footprints, adapter, role_to_ref)."""
    fps = []
    roles = {}
    for ref, role, x, layer in pairs:
        fp = _fp(ref, role, x, 10)
        fp.layer = layer
        fps.append(fp)
        roles[ref] = role
    return fps, _Adapter(roles=roles), {role: ref for ref, role in roles.items()}


def _plan(records, fps, adapter, *, cell_layer="F.Cu", reconcile=False):
    return build_refresh_plan(records, [], [], fps, [], [], adapter,
                              cell_layer=cell_layer, origin_role="A",
                              reconcile_components=reconcile)


def _apply(plan, records):
    """THE product's application protocol (CellDock._apply_refresh_plan)."""
    for record, update in plan.component_updates:
        apply_component_update(record, update, plan.cell_layer)
    records.extend(plan.new_component_records)


def _clone_sides(records, adapter, role_to_ref, *, cell_layer="F.Cu"):
    """Where a clone of the cell lands — the clone planner's OWN layer choice."""
    cell = load_cell("sample", {"uuid": "cell-sample", "layer": cell_layer,
                                "components": records})
    calculator = ClonePositionCalculator(adapter, Config(cells={"sample": cell}))
    clone = ClonePlacement(name="copy", uuid="copy-uuid", cluster="SAMPLE",
                           cell="sample", xy=(100, 100))
    with patch.object(calculator, "_resolve_roles", return_value=role_to_ref):
        components, _vias, _tracks = calculator.compute_raw_positions([clone])
    return {comp.ref: layer_to_str(comp.layer) for comp in components}


def _slots(records):
    return {record["role"]: record for record in records}


# ── а: an existing slot follows its part to the other side ────────────────

def test_an_existing_slot_follows_its_part_from_front_to_back():
    """Cell а: reference stays on the cell's side, the other part moves F→B; the
    slot must SAY B — and the clone must land there."""
    records = [{"role": "A"}, {"role": "B", "offset_along_mm": 10.0}]
    fps, adapter, role_to_ref = _board(("R1", "A", 0, FRONT), ("R2", "B", 10, BACK))

    _apply(_plan(records, fps, adapter), records)

    assert _slots(records)["B"]["layer"] == "B.Cu"
    assert "layer" not in _slots(records)["A"]
    assert _clone_sides(records, adapter, role_to_ref) == {"R1": "F.Cu", "R2": "B.Cu"}


# ── б: a stale override is REMOVED when the side comes back ───────────────

def test_a_stale_side_override_is_removed_when_the_part_returns():
    """Cell б: the slot used to say B, the part is on F — the override is dropped,
    not left behind at its old value."""
    records = [{"role": "A"}, {"role": "B", "offset_along_mm": 10.0,
                               "layer": "B.Cu"}]
    fps, adapter, role_to_ref = _board(("R1", "A", 0, FRONT), ("R2", "B", 10, FRONT))

    _apply(_plan(records, fps, adapter), records)

    assert "layer" not in _slots(records)["B"], "the stale override must go"
    assert _clone_sides(records, adapter, role_to_ref) == {"R1": "F.Cu", "R2": "F.Cu"}


# ── в: the same rule on a BACK-sided cell — no F default ──────────────────

def test_a_back_sided_cell_uses_its_own_side_as_the_default():
    """Cell в: cell layer B; a part moving B→F gets `F.Cu`, and one staying on B
    carries no override — the rule is symmetric, nothing hard-codes F."""
    records = [{"role": "A"}, {"role": "B", "offset_along_mm": 10.0},
               {"role": "C", "offset_along_mm": 20.0, "layer": "B.Cu"}]
    fps, adapter, role_to_ref = _board(("R1", "A", 0, BACK), ("R2", "B", 10, FRONT),
                                       ("R3", "C", 20, BACK))

    _apply(_plan(records, fps, adapter, cell_layer="B.Cu"), records)

    slots = _slots(records)
    assert slots["B"]["layer"] == "F.Cu"
    assert "layer" not in slots["C"], "back is the cell's own side here"
    assert "layer" not in slots["A"]
    assert _clone_sides(records, adapter, role_to_ref, cell_layer="B.Cu") == {
        "R1": "B.Cu", "R2": "F.Cu", "R3": "B.Cu"}


# ── г: a fully mirrored instance, and a mixed side inside it ──────────────

def test_a_mirrored_instance_normalizes_every_slot_in_its_own_frame():
    """Cell г: the whole instance stands on B (the cell is F), and ONE part sits
    on F — its side is the OTHER side of the frame. The cell's canonical layer
    never moves."""
    records = [{"role": "A"}, {"role": "B", "offset_along_mm": 10.0}]
    # Reference A on the instance's own side (B); B on the opposite (F).
    fps, adapter, role_to_ref = _board(("R1", "A", 0, BACK), ("R2", "B", 10, FRONT))

    _apply(_plan(records, fps, adapter), records)

    slots = _slots(records)
    assert "layer" not in slots["A"], "the reference is on the instance's side"
    assert slots["B"]["layer"] == "B.Cu", "the mixed part keeps the cell's own side"
    assert _clone_sides(records, adapter, role_to_ref) == {"R1": "F.Cu", "R2": "B.Cu"}


# ── д: a side-only change reaches the SAVED config ────────────────────────

def test_a_side_only_change_is_written_and_read_back():
    """Cell д: geometry identical, ONLY the side changed — the plan carries work,
    and the serialized-then-loaded cell shows the new side."""
    records = [{"role": "A"}, {"role": "B", "offset_along_mm": 10.0}]
    fps, adapter, _roles = _board(("R1", "A", 0, FRONT), ("R2", "B", 10, BACK))
    plan = _plan(records, fps, adapter)
    assert plan.component_updates, "a side change IS a change"

    _apply(plan, records)

    text = dict_to_sexp({"cells": {"sample": {"uuid": "cell-sample",
                                              "layer": "F.Cu",
                                              "components": records}}},
                        format_number=2)
    loaded = load_cell("sample", sexp_to_dict(text)["cells"]["sample"])
    by_role = {slot.role: slot.layer for slot in loaded.components}
    assert by_role["B"] == "B.Cu", "the serialized config carries the new side"
    assert by_role["A"] is None, "the cell's own side is not written as an override"


# ── е: the controls — new role on B, and an unknown cell side ─────────────

def test_a_new_role_on_the_back_and_an_unknown_cell_side_keep_the_old_rule():
    """Cell е (controls): a NEW role on B gets `B.Cu` as before; with the cell's
    side unknown no `layer` is invented and an existing override stays."""
    records = [{"role": "A"}, {"role": "B", "offset_along_mm": 10.0}]
    fps, adapter, _roles = _board(("R1", "A", 0, FRONT), ("R2", "B", 10, BACK),
                                  ("R3", "C", 20, BACK))

    plan = _plan(records, fps, adapter, reconcile=True)
    _apply(plan, records)
    assert _slots(records)["C"]["layer"] == "B.Cu"

    unknown = [{"role": "A"}, {"role": "B", "offset_along_mm": 10.0,
                               "layer": "B.Cu"}]
    two, two_adapter, _two_roles = _board(("R1", "A", 0, FRONT),
                                          ("R2", "B", 10, FRONT))
    before = [dict(record) for record in unknown]
    _apply(_plan(unknown, two, two_adapter, cell_layer=None), unknown)
    assert [r.get("layer") for r in unknown] == [r.get("layer") for r in before], \
        "an unknown cell side must not rewrite or invent a slot side"


# ── ж: a second instance of the same cell keeps every side ────────────────

def test_a_second_instance_of_the_cell_keeps_the_anchor_and_the_mixed_sides():
    """Cell ж: after the refresh the cell says «A on the cell's side, B on the
    other side»; a SECOND clone (what a tree_instance materializes) keeps that —
    the anchor on F and the other part on B, never all-front."""
    records = [{"role": "A"}, {"role": "B", "offset_along_mm": 10.0},
               {"role": "C", "offset_along_mm": 20.0},
               {"role": "D", "offset_along_mm": 30.0},
               {"role": "E", "offset_along_mm": 40.0}]
    fps, adapter, role_to_ref = _board(
        ("R1", "A", 0, FRONT), ("R2", "B", 10, BACK), ("R3", "C", 20, BACK),
        ("R4", "D", 30, BACK), ("R5", "E", 40, BACK))

    _apply(_plan(records, fps, adapter), records)

    sides = _clone_sides(records, adapter, role_to_ref)
    assert sides == {"R1": "F.Cu", "R2": "B.Cu", "R3": "B.Cu", "R4": "B.Cu",
                     "R5": "B.Cu"}
