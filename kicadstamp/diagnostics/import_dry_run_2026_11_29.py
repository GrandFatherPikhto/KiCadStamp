# kicadstamp/diagnostics/import_dry_run_2026_11_29.py
"""Ч0.7 of plan_2026_11_29_import_trees_with_sheet_map — a READ-ONLY dry run.

The live case: HP-Channel-v099 -> Anode-HalfBridge (the sheets differ, the
clusters do not). This probe answers, WITHOUT touching either real profile:

  * which distinct sheet values the source profile carries (Entity.sheet,
    CellPlacement.sheet, NetTrace.anchor_sheet, Point.anchor_sheet,
    TreeInstance.sheet, mount anchors) and with which clusters;
  * what the sheet map would auto-pick on the target (by the clusters standing
    with that sheet), per Р1..Р4 of the plan's §3;
  * which nets would be rewritten: local `/S/...` prefixes and the
    `Net-(REF-PAD)` auto-names (REF translated through role/cluster/address);
  * the cell-role vs cluster-role lines (§6).

How it stays read-only:
  * BOTH profiles and BOTH schematic trees are copied into a temp mirror whose
    DEPTH matches the real layout (`../../../../KiCad/HiPIMS/<name>` resolves
    inside the mirror), so the relative `root_sheet`/`schematic_files` keys keep
    working and the originals are only ever opened for READING (by `shutil`);
  * the profiles are read with `profile_copy._load_source` (raw, include-
    resolved) — NEVER `load_config` — and lifted IN MEMORY
    (`format_version.lift_loaded_dict`, which lifts at parse time);
  * the schematics are read with `LazySheetNameMap` + `instance_sheet_of`
    (the offline instance address), no board, no KiCad.

Run: `.venv/bin/python -m kicadstamp.diagnostics.import_dry_run_2026_11_29`
"""
from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
SOURCE = "HP-Channel-v099"
TARGET = "Anode-HalfBridge"
SCHEMATICS = Path("/home/denis/Projects/KiCad/HiPIMS")


def _mirror(tmp: Path) -> None:
    """Copy both profiles and both schematic trees into `tmp`, keeping the exact
    DEPTH the profiles' relative paths assume (`../../../../KiCad/HiPIMS/<name>`)."""
    projects = tmp / "Projects"
    profiles = projects / "Python" / "KiCadStamp" / "profiles"
    schematics = projects / "KiCad" / "HiPIMS"
    profiles.mkdir(parents=True, exist_ok=True)
    schematics.mkdir(parents=True, exist_ok=True)
    for name in (SOURCE, TARGET):
        shutil.copytree(ROOT / "profiles" / name, profiles / name)
        shutil.copytree(SCHEMATICS / name, schematics / name)
    return profiles


def _sheet_values(data: dict) -> dict[str, set[str]]:
    """`sheet value -> clusters standing with it` over EVERY address carrier the
    plan's §3 lists (the fields, not the tables)."""
    out: dict[str, set[str]] = {}

    def add(sheet, cluster) -> None:
        if isinstance(sheet, str) and sheet:
            out.setdefault(sheet, set())
            if isinstance(cluster, str) and cluster:
                out[sheet].add(cluster)

    for entity in data.get("entities") or []:
        if isinstance(entity, dict):
            add(entity.get("sheet"), entity.get("cluster"))
    for cell in (data.get("cells") or {}).values():
        for placement in (cell or {}).get("clone_placements") or []:
            if isinstance(placement, dict):
                add(placement.get("sheet"), placement.get("cluster"))
    for record in data.get("net_traces") or []:
        if isinstance(record, dict):
            add(record.get("anchor_sheet"), record.get("anchor_cluster"))
    for point in (data.get("points") or {}).values():
        if isinstance(point, dict):
            add(point.get("anchor_sheet"), point.get("anchor_cluster"))
    for declaration in data.get("tree_instances") or []:
        if isinstance(declaration, dict):
            add(declaration.get("sheet"), None)

    def walk(nodes) -> None:
        for node in nodes or []:
            if not isinstance(node, dict):
                continue
            anchor = node.get("anchor")
            if node.get("kind") == "mount" and isinstance(anchor, dict):
                add(anchor.get("sheet"), anchor.get("cluster"))
            if node.get("kind") == "component" and isinstance(anchor, dict):
                add(anchor.get("sheet"), anchor.get("cluster"))
            walk(node.get("children"))

    for tree in data.get("trees") or []:
        anchor = tree.get("anchor") if isinstance(tree, dict) else None
        if isinstance(anchor, dict):
            add(anchor.get("sheet"), anchor.get("cluster"))
        walk(tree.get("nodes") if isinstance(tree, dict) else None)
    return out


def _instance_rows(config_path: Path, data: dict) -> list[dict]:
    """Every schematic instance of ONE profile as {ref, role, cluster, address} —
    the offline index Ч0 п.1 asks for, built here from the REAL modules the move
    will formalise (`LazySheetNameMap` + `instance_sheet_of`)."""
    from kicadstamp.sheet_names import LazySheetNameMap, instance_sheet_of

    root_sheet = data.get("root_sheet")
    if not root_sheet:
        return []
    # the map's own resolution is CWD-relative for `root_sheet`, so hand it the
    # ABSOLUTE path inside the mirror (the keys in the profile stay relative)
    absolute_root = str((config_path.parent / root_sheet).resolve())
    sheet_names = LazySheetNameMap(
        str(config_path), data.get("schematic_dir"),
        list(data.get("schematic_files") or []), absolute_root)
    from kicadstamp.schematic_discovery import load_schematic_tree
    from gui.schema_model import _instances_from

    files, texts, blocks = load_schematic_tree(str(config_path.parent / root_sheet))
    index = _instances_from(texts, blocks)
    rows = []
    for key, inst in index.items():
        address = instance_sheet_of(SimpleNamespace(sheet_path_uuids=tuple(key)),
                                    sheet_names)
        rows.append({"ref": inst.ref, "role": inst.role, "cluster": inst.cluster,
                     "address": address, "file": inst.file})
    return rows


def _auto_pick(clusters: set[str], target_rows: list[dict]) -> list[str]:
    """The plan's §3 auto-pick: every target address where THOSE clusters live."""
    address: dict[str, set[str]] = {}
    for row in target_rows:
        if row["cluster"] in clusters and row["address"]:
            address.setdefault(row["address"], set()).add(row["cluster"])
    return sorted(address)


def _resolve_by_name(candidates: list[str], source: str) -> str | None:
    """Р3: of several addresses (clones), the one matching `source` by the whole
    name or by its last segment; anything else stays unresolved."""
    for candidate in candidates:
        if candidate == source:
            return candidate
    for candidate in candidates:
        if candidate.split("/")[-1] == source.split("/")[-1]:
            return candidate
    return None


_NET_AUTO = re.compile(r"^Net-\(([^)-]+)-([^)]+)\)$")


def _rewritten_nets(source_data: dict, source_rows: list[dict],
                    target_rows: list[dict], mapping: dict[str, str | None]) -> list[str]:
    """Local `/S/...` prefixes and `Net-(REF-PAD)` auto-names, as the plan's §5
    asks — REF translated source->target through (role, cluster, address)."""
    by_ref = {row["ref"]: row for row in source_rows}
    target_by_key: dict[tuple, list[dict]] = {}
    for row in target_rows:
        target_by_key.setdefault((row["role"], row["cluster"], row["address"]),
                                 []).append(row)

    def translate_prefix(net: str) -> str | None:
        """`/S/name` -> `/T/name` ONLY when S is a known SOURCE SHEET. A root-local
        net (`/RST_B`: the first part is the net's own name) is global — untouched."""
        if not net.startswith("/"):
            return None
        parts = net.split("/")
        if parts[1] not in mapping:
            return net                     # a global net, "rewritten" to itself
        target = mapping[parts[1]]
        if target is None:
            return None
        return "/" + "/".join([target, *parts[2:]])

    def translate_auto(net: str) -> str | None:
        match = _NET_AUTO.match(net)
        if match is None:
            return None
        ref, pad = match.group(1), match.group(2)
        row = by_ref.get(ref)
        if row is None:
            return None
        candidates = target_by_key.get(
            (row["role"], row["cluster"], mapping.get(row["address"]))
            if mapping.get(row["address"]) else
            (row["role"], row["cluster"], row["address"]), [])
        if len(candidates) != 1:
            return None
        return f"Net-({candidates[0]['ref']}-{pad})"

    lines: list[str] = []
    # §5 also covers the cell components' `net_template:` — the live case's
    # `Net-(D4-K)` lives exactly there, not in a net_traces record.
    for cell_name, cell in (source_data.get("cells") or {}).items():
        for component in (cell or {}).get("components") or []:
            if not isinstance(component, dict):
                continue
            template = component.get("net_template")
            if not isinstance(template, str):
                continue
            new = translate_prefix(template)
            if new is None and _NET_AUTO.match(template):
                new = translate_auto(template)
            if new is None:
                if template.startswith("/") or _NET_AUTO.match(template):
                    lines.append(f"cell {cell_name}: {template} -> (НЕ ПЕРЕВЕДЕНО)")
            elif new != template:
                lines.append(f"cell {cell_name}: {template} -> {new}")
    for record in source_data.get("net_traces") or []:
        if not isinstance(record, dict):
            continue
        name = record.get("name") or record.get("net")
        items = list(record.get("tracks") or []) + list(record.get("vias") or [])
        tracked = [record.get("net")] + [item.get("net") for item in items
                                         if isinstance(item, dict)]
        for net in tracked:
            if not isinstance(net, str):
                continue
            new = translate_prefix(net)
            if new is None and _NET_AUTO.match(net):
                new = translate_auto(net)
            if new is None:
                if net.startswith("/") or _NET_AUTO.match(net):
                    lines.append(f"{name}: {net} -> (НЕ ПЕРЕВЕДЕНО)")
                continue
            if new != net:
                lines.append(f"{name}: {net} -> {new}")
    return lines


def _role_lines(source_data: dict, target_rows: list[dict]) -> list[str]:
    """§6: a cell whose own roles are not the roles its CLUSTER has on the target
    (the cluster is the one the source's own Entities address that cell by)."""
    lines: list[str] = []
    target_roles: dict[str, set[str]] = {}
    for row in target_rows:
        if row["cluster"] and row["role"]:
            target_roles.setdefault(row["cluster"], set()).add(row["role"])
    cell_clusters: dict[str, set[str]] = {}
    for entity in source_data.get("entities") or []:
        if isinstance(entity, dict) and entity.get("cell") and entity.get("cluster"):
            cell_clusters.setdefault(entity["cell"], set()).add(entity["cluster"])
    for cell_name, cell in (source_data.get("cells") or {}).items():
        own = {c.get("role") for c in (cell or {}).get("components") or []
               if isinstance(c, dict) and c.get("role")}
        if not own:
            continue
        for cluster in sorted(cell_clusters.get(cell_name, set())):
            present = target_roles.get(cluster)
            if not present or present == own:
                continue
            missing = sorted(own - present)
            extra = sorted(present - own)
            lines.append(
                f"cell {cell_name}: on target cluster {cluster} has "
                f"{', '.join(extra) or '—'}, not {', '.join(missing) or '—'}")
    return lines


def main() -> int:
    from kicadstamp.config.format_version import lift_loaded_dict
    from kicadstamp.config.profile_copy import _load_source

    # TemporaryDirectory, not mkdtemp: the mirror (two profiles + two schematic
    # trees) is removed when the probe ends.
    mirror = tempfile.TemporaryDirectory(prefix="import_dry_run_")
    tmp = Path(mirror.name)
    profiles = _mirror(tmp)
    out: list[str] = [f"mirror: {tmp}"]

    def load(name: str) -> tuple[Path, dict]:
        path = profiles / name / f"{name}.sexp"
        try:
            return path, lift_loaded_dict(_load_source(path), str(path))
        except Exception as error:           # noqa: BLE001 — a probe prints
            out.append(f"{name}: lift refused: {error}")
            return path, _load_source(path)

    source_path, source_data = load(SOURCE)
    target_path, target_data = load(TARGET)
    source_sheets = _sheet_values(source_data)
    target_sheets = _sheet_values(target_data)
    source_rows = _instance_rows(source_path, source_data)
    target_rows = _instance_rows(target_path, target_data)

    out.append("")
    out.append(f"== {SOURCE}: sheet values (clusters standing with them)")
    for sheet in sorted(source_sheets):
        out.append(f"  {sheet!r}: {', '.join(sorted(source_sheets[sheet])) or '—'}")
    out.append("")
    out.append(f"== {TARGET}: sheet values on the target")
    for sheet in sorted(target_sheets):
        out.append(f"  {sheet!r}: {', '.join(sorted(target_sheets[sheet])) or '—'}")

    mapping: dict[str, str | None] = {}
    out.append("")
    out.append("== sheet map (source -> target)")
    for sheet in sorted(source_sheets):
        if sheet == "/":
            mapping[sheet] = "/"
            out.append("  '/': '/' (root)")
            continue
        candidates = _auto_pick(source_sheets[sheet], target_rows)
        if len(candidates) == 1:
            mapping[sheet] = candidates[0]
            out.append(f"  {sheet!r}: {candidates[0]!r} (кластер)")
            continue
        if len(candidates) > 1:
            chosen = _resolve_by_name(candidates, sheet)
            mapping[sheet] = chosen
            out.append(f"  {sheet!r}: {candidates} -> {chosen!r} "
                       f"({'имя' if chosen else 'НЕ РЕШЕНО'})")
            continue
        mapping[sheet] = None
        out.append(f"  {sheet!r}: кластера на цели нет -> оставить как есть")

    out.append("")
    out.append("== rewritten nets")
    lines = _rewritten_nets(source_data, source_rows, target_rows, mapping)
    out.extend(f"  {line}" for line in lines) if lines else out.append("  (нет)")

    out.append("")
    out.append("== role lines")
    roles = _role_lines(source_data, target_rows)
    if roles:
        out.extend(f"  {line}" for line in roles)
    else:
        out.append("  (нет)")

    out.append("")
    out.append(f"instances: source {len(source_rows)}, target {len(target_rows)}")
    mirror.cleanup()
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
