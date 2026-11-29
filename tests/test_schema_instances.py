# tests/test_schema_instances.py
"""Т1 of plan_2026_11_29_import_trees_with_sheet_map: the offline instance index
moved from `gui/schema_model.py` into the Qt-free `kicadstamp/schema_instances.py`.

Two halves of the move are pinned here: the full-path index is IDENTICAL to the
one the GUI delegate still returns on the SAME schematics, and the new
`instance_rows` reader gives every symbol its Role/Cluster AND its instance
ADDRESS (a root-sheet symbol -> "/", a child sheet -> that sheet's name) — the
unit the Import page's sheet map matches on, computed without a board.
"""
from tests.fakes.schematic_text import sch_file, sheet_block, symbol_block


def _schematics(tmp_path):
    child = tmp_path / "child.kicad_sch"
    child.write_text(sch_file(symbol_block(
        ["C1"], role="C_A", cluster="CL_A", symbol_uuid="C1-U",
        instance_paths=[("C1", "/root-uuid/inst-A/SHEET-1")])), encoding="utf-8")
    root = tmp_path / "root.kicad_sch"
    root.write_text(sch_file(
        symbol_block(["R1"], role="R_A", cluster="CL_R", symbol_uuid="R1-U",
                     instance_paths=[("R1", "/root-uuid")]),
        sheet_block("child.kicad_sch", sheetname="Arm")), encoding="utf-8")
    return root, child


def test_the_moved_index_equals_the_gui_delegate_on_the_same_schematics(tmp_path):
    """The same walk through the old door (`load_schematic_instances`) and the
    new owner must give the same dict — keys, refs, roles, clusters, files."""
    from kicadstamp.schema_instances import instances_by_key
    from kicadstamp.schematic_discovery import load_schematic_tree
    from gui.schema_model import load_schematic_instances

    root, _child = _schematics(tmp_path)
    _files, texts, blocks = load_schematic_tree(str(root))
    moved = instances_by_key(texts, blocks)
    assert moved == load_schematic_instances(str(root))
    assert set(moved) == {("R1-U",), ("inst-A", "SHEET-1", "C1-U")}


def test_instance_rows_carry_role_cluster_and_the_instance_address(tmp_path):
    """п.1: `(ref, Role, Cluster, адрес экземпляра)` for EVERY symbol — the root
    symbol's address is the root marker and a child sheet's is the sheet name."""
    from kicadstamp.schema_instances import instance_rows

    root, _child = _schematics(tmp_path)
    rows = {row["ref"]: row for row in
            instance_rows(str(root), {"SHEET-1": "Arm", "inst-A": "Arm"})}
    assert set(rows) == {"R1", "C1"}
    assert (rows["R1"]["role"], rows["R1"]["cluster"],
            rows["R1"]["address"]) == ("R_A", "CL_R", "/")
    assert (rows["C1"]["role"], rows["C1"]["cluster"],
            rows["C1"]["address"]) == ("C_A", "CL_A", "Arm")


def _named_sheet(name: str, sheetfile: str, sheet_uuid: str) -> str:
    """ONE `(sheet ...)` block carrying its uuid AND the two naming properties —
    what `sheet_names._parse_sheet_blocks_uncached` reads for the hierarchy."""
    return ("\t(sheet\n"
            f'\t\t(uuid "{sheet_uuid}")\n'
            f'\t\t(property "Sheetname" "{name}")\n'
            f'\t\t(property "Sheetfile" "{sheetfile}")\n'
            "\t)\n")


def test_instance_rows_follow_the_hierarchy_of_cloned_sheets(tmp_path):
    """Т1a (acceptance of `906376c9`): the HP-ISO shape — `ISO In` holds TWO
    sheet blocks (`Signal In A`, `Signal In B`) pointing at the SAME file, so
    the shortest UNIQUE prefix is the whole two-segment address. A plain dict
    would stop at the first segment; the LAZY MAP with `root_sheet` must not.
    Mutation Т1a (`instance_rows` takes the first segment instead of
    `instance_sheet_of`) dies here."""
    from kicadstamp.schema_instances import instance_rows
    from kicadstamp.sheet_names import LazySheetNameMap

    signal = tmp_path / "signal.kicad_sch"
    signal.write_text(sch_file(symbol_block(
        ["R1", "R2"], role="R_A", symbol_uuid="SYM",
        instance_paths=[("R1", "/ROOT/ISO/A1"),
                        ("R2", "/ROOT/ISO/B1")])), encoding="utf-8")
    iso = tmp_path / "iso_in.kicad_sch"
    iso.write_text(sch_file(
        _named_sheet("Signal In A", "signal.kicad_sch", "A1"),
        _named_sheet("Signal In B", "signal.kicad_sch", "B1")), encoding="utf-8")
    root = tmp_path / "root.kicad_sch"
    root.write_text(sch_file(
        _named_sheet("ISO In", "iso_in.kicad_sch", "ISO")), encoding="utf-8")

    sheet_names = LazySheetNameMap(
        str(tmp_path / "profile.sexp"), None,
        [str(root), str(iso), str(signal)], str(root))
    rows = {row["ref"]: row for row in instance_rows(str(root), sheet_names)}
    assert rows["R1"]["address"] == "ISO In/Signal In A"
    assert rows["R2"]["address"] == "ISO In/Signal In B"
    # the plain dict has no hierarchy and may only say the first segment — the
    # map is what turns that into the instance address
    flat = instance_rows(str(root), {"ISO": "ISO In", "A1": "Signal In A",
                                    "B1": "Signal In B"})
    assert {row["address"] for row in flat} == {"ISO In"}


def test_the_gui_module_reexports_the_moved_names(tmp_path):
    """Existing callers import `SchematicInstance`/`_full_key`/`_instances_from`
    from `gui.schema_model` — the delegate keeps them as the SAME objects."""
    from kicadstamp.schema_instances import (SchematicInstance, full_key,
                                             instances_by_key)
    from gui.schema_model import (SchematicInstance as GuiInstance,
                                  _full_key, _instances_from)

    assert GuiInstance is SchematicInstance
    assert _full_key is full_key
    assert _instances_from is instances_by_key
