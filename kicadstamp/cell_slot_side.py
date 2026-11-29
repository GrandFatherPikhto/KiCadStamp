# kicadstamp/cell_slot_side.py
"""The SIDE of one cell component slot — normalized in the CELL's frame (С1 of
plan_2026_11_29_refresh_existing_component_sides).

A `components:` slot may carry `layer:` when the part stands on the side OTHER
than the cell's own; no `layer:` means «the cell's side». Re-reading geometry
used to recompute offsets/angle only, so a slot whose part had moved F→B kept
saying F, and every clone put the part back on F (live: HP-Channel-v099,
DESAT/SWITCH after the parts were moved to B.Cu).

The rule already exists — `CellFrame.layer_to_cell` (the accepted 19.11 mirror
plan) — and this module applies it to NEW and EXISTING slots alike:

  * `component_geo` returns a slot's geometry in the cell's frame, its side
    included, and writes no side at all when the cell's own layer is unknown
    (an unknown side must never become a known one);
  * `apply_component_update` writes one such update onto its record: `layer:`
    survives ONLY when the side differs from the cell's own — an equal side is
    REMOVED rather than overwritten, so the stale override cannot linger;
  * `apply_component_updates` is the GUI's ONE door for a refresh plan's
    component records (CellDock._apply_refresh_plan), returning the count the
    Log reports.

Deliberately NOT here: which part maps to which slot (that is the refresh
planner's role pass), and anything about vias/tracks — their `layer:` is copper,
not a side, and keeps its own matching rule.
"""
from __future__ import annotations

from typing import Any

from .utils.layers import layer_to_str

__all__ = ["apply_component_update", "apply_component_updates", "component_geo"]


def component_geo(fp: Any, frame: Any, cell_layer: str | None = None) -> dict:
    """The slot's geometry in the cell's frame — offsets through the inverse
    transform, the angle as (live angle - theta, mirrored rule), and the SIDE.

    `layer` is `frame.layer_to_cell(layer_to_str(fp.layer))` — the same
    normalization the extractor and the mirror plan use, so a fully mirrored
    instance is handled by the frame instead of being invented — and it is
    written ONLY when the side differs from the cell's own. Equal means «no
    override», so the update stays exactly the old shape for a part on the
    cell's side and every consumer of the plan dict is unaffected. With
    `cell_layer` unknown no side is written at all."""
    along, across = frame.point_to_cell(fp.position.x / 1_000_000,
                                        fp.position.y / 1_000_000)
    geo = {
        "offset_along_mm": round(along, 4),
        "offset_across_mm": round(across, 4),
        "angle_deg": frame.angle_to_cell(fp.angle_deg),
    }
    if cell_layer is not None:
        side = frame.layer_to_cell(layer_to_str(fp.layer))
        if side != cell_layer:
            geo["layer"] = side
    return geo


def apply_component_update(record: dict, update: dict,
                           cell_layer: str | None) -> None:
    """Write ONE component update onto its record — GEOMETRY **and SIDE**.

    `update` comes from `component_geo`. With `cell_layer` known, an update that
    carries NO side means «the cell's own side» (`component_geo` writes the key
    only when it differs), so a stale override is REMOVED rather than left at
    its old value; a differing side is written. With `cell_layer` unknown the
    side is not judged at all: an existing override stays, none is invented."""
    side = update.get("layer")
    record.update({key: value for key, value in update.items() if key != "layer"})
    if cell_layer is None:
        return
    if side is None or side == cell_layer:
        record.pop("layer", None)
    else:
        record["layer"] = side


def apply_component_updates(plan: Any) -> int:
    """The GUI's application protocol for a plan's COMPONENT records — one place,
    so the side can never be applied by a second path. Returns the count the
    Log reports."""
    for record, update in plan.component_updates:
        apply_component_update(record, update, getattr(plan, "cell_layer", None))
    return len(plan.component_updates)
