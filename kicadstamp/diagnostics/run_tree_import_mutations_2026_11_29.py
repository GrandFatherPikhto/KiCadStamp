# kicadstamp/diagnostics/run_tree_import_mutations_2026_11_29.py
"""Mutation rows for «import a tree with its closure» — plan_2026_11_29_import_
trees_with_sheet_map, Т2 (the plan's rows 10, 11, 12, 18 plus the Т1a row the
Т1 acceptance moved here).

The contract the rows attack (`kicadstamp/tree_import.py` + `schema_instances.py`):

  * a tree's CLOSURE is complete: `module` pulls the named tree, an instance name
    pulls the DECLARATION and its TEMPLATE (and the template's `root` entity),
    entities pull their Cells with nested Cells, and anchors pull their Points;
  * a refusal writes NOTHING — the target file is byte-identical afterwards;
  * Д1 — an overwrite takes the source CONTENT but keeps the TARGET uuid, so a
    tree of the target that references that record still loads;
  * `instance_rows` addresses an instance by `instance_sheet_of` on the LAZY map
    (the Т1a mutant the acceptance left alive: it took the first segment, which
    a flat dict cannot tell apart from the real rule).

  Т1a `instance_rows` takes the first sheet segment instead of `instance_sheet_of`
  М10  the closure loses the instance's template
  М11  the closure loses the tree a `module` node names
  М12  the placed-by-target refusal is skipped (the target gets a partial write)
  М18  an overwrite takes the SOURCE uuid (Д1 broken)
  М19  the preflight reads the destination file instead of the whole target graph
  М20  an overwrite is written to the destination, not to the record's own file
  М21  the future state is validated after the overlay was thrown away
  М22  an anchor POINT counts as a placement (two trees may not share it)
  М23  a loader refusal leaves the staged overlay behind
  М24  `restore` keeps the graph cached over the discarded overlay
  М25  a missing root disables the checks and imports anyway (Н5 again)
  K    cosmetic control (a comment must change nothing)

М21's anchor moved with Т2а-7: the loader call is now UNCONDITIONAL (a missing
root is refused before staging), so the row keeps its property — «validated after
the overlay was thrown away» — on the new line instead of the old `if`.
М25 attacks the Н5 fix itself: it puts back `if graph_files and …` together with
the removed guard, which is exactly the walk that skipped the membership check,
the UUID/namespace checks and the loader on a missing root.

Safeguards as in every harness here (rule 38): a template that does not match
exactly once is a MISS; a row that reddens nothing is a MISS; the control must
survive; every file is restored in `finally`, verified by text, and the guard set
is re-run GREEN after every restore (a red restore run fails the rig, never
«killed by a broken build»); every row carries its own `-k`, so `-x` cannot stop
the run on a neighbour cell. Each red row prints its file, replacement, the cells
it expects, the exit code and the assertion fragment that went red.

Run: `.venv/bin/python -m kicadstamp.diagnostics.run_tree_import_mutations_2026_11_29`
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

INSTANCES = "kicadstamp/schema_instances.py"
IMPORT = "kicadstamp/tree_import.py"
WORKING = "kicadstamp/config_working_set.py"

SCHEMA_CELLS = "tests/test_schema_instances.py"
IMPORT_CELLS = "tests/tree_import/test_tree_import.py"
WORKING_CELLS = "tests/config/test_config_working_set.py"

GUARDS = f"{SCHEMA_CELLS} {IMPORT_CELLS} {WORKING_CELLS}"


def _only(expr: str, files: str = IMPORT_CELLS) -> str:
    """A per-row guard: ONE file and ONE cell expression (see the docstring)."""
    return f"{files} -k {expr}"


MUTATIONS = [
    ("Т1a instance_rows takes the first sheet segment", INSTANCES,
     "        address = instance_sheet_of(\n"
     "            SimpleNamespace(sheet_path_uuids=tuple(key)), sheet_names)\n",
     "        address = sheet_names.get(tuple(key)[0])   # MUTATION: first segment\n",
     ["test_instance_rows_follow_the_hierarchy_of_cloned_sheets"],
     _only("instance_rows_follow_the_hierarchy", SCHEMA_CELLS)),

    ("М10 the closure loses the instance's template", IMPORT,
     "        template = declaration.get(\"template\")\n"
     "        if template:\n"
     "            add_tree(template)\n",
     "        template = declaration.get(\"template\")\n"
     "        if template:\n"
     "            pass                       # MUTATION: the template is not pulled\n",
     ["test_zh_the_closure_is_the_tree_its_instances_its_template_and_no_more"],
     _only("zh_the_closure_is_the_tree")),

    ("М11 the closure loses the tree a module names", IMPORT,
     "                if ref in instances:\n"
     "                    add_instance(ref)\n"
     "                else:\n"
     "                    add_tree(ref)\n",
     "                if ref in instances:\n"
     "                    add_instance(ref)\n"
     "                else:\n"
     "                    pass               # MUTATION: the module tree is lost\n",
     ["test_zh_the_closure_is_the_tree_its_instances_its_template_and_no_more"],
     _only("zh_the_closure_is_the_tree")),

    ("М12 the placed-by-target refusal is skipped", IMPORT,
     "            owner = placed.get((section, identity))\n"
     "            if owner is not None and owner != tree_name:\n",
     "            owner = placed.get((section, identity))\n"
     "            if False:                  # MUTATION: partial write on refusal\n",
     ["test_z_a_record_the_target_already_places_refuses_the_tree"],
     _only("a_record_the_target_already_places")),

    ("М18 the overwrite takes the source uuid", IMPORT,
     "                kept = _uuid_of(target[section][name])\n"
     "                if kept:\n"
     "                    record[\"uuid\"] = kept         # Д1: identity stays the target's\n",
     "                kept = _uuid_of(target[section][name])\n"
     "                if kept:\n"
     "                    pass                   # MUTATION: the source uuid wins\n",
     ["test_z2_overwrite_keeps_the_uuid_so_the_target_tree_still_loads"],
     _only("z2_overwrite_keeps_the_uuid")),

    ("М19 the preflight reads only the destination file", IMPORT,
     "    target_data = _read_target(root)\n",
     "    target_data = _read_target(destination)   # MUTATION: Н2 again\n",
     ["test_a_root_owned_collision_is_seen_when_the_destination_is_an_included_file"],
     _only("a_root_owned_collision_is_seen")),

    ("М20 the overwrite is written to the destination", IMPORT,
     "            path = owner or destination\n",
     "            path = destination                     # MUTATION: Н2 again\n",
     ["test_an_overwrite_updates_the_record_where_the_target_defines_it"],
     _only("updates_the_record_where_the_target_defines_it")),

    ("М21 the future state is validated after the discard", IMPORT,
     "            load_config(str(root))   # the REAL loader over the overlay\n",
     "            WORKING_SET.restore(snapshot)   # MUTATION: validate the disk\n"
     "            load_config(str(root))\n",
     ["test_an_import_into_an_open_project_stays_unsaved_but_visible"],
     _only("stays_unsaved_but_visible")),

    ("М22 an anchor point counts as a placement", IMPORT,
     "    walk(tree.get(\"nodes\"))\n"
     "    return refs\n",
     "    walk(tree.get(\"nodes\"))\n"
     "    _anchor = tree.get(\"anchor\")\n"
     "    if isinstance(_anchor, dict) and _anchor.get(\"point\"):\n"
     "        refs.append((\"points\", _anchor[\"point\"]))   # MUTATION: Н4 again\n"
     "    return refs\n",
     ["test_two_trees_may_share_an_anchor_point"],
     _only("two_trees_may_share_an_anchor_point")),

    ("М23 a loader refusal leaves the overlay behind", IMPORT,
     "    except Exception as error:  # noqa: BLE001 — any refusal undoes everything\n"
     "        WORKING_SET.restore(snapshot)\n",
     "    except Exception as error:  # noqa: BLE001 — any refusal undoes everything\n"
     "        pass                          # MUTATION: the overlay stays\n",
     ["test_a_loader_refusal_after_staging_undoes_the_overlay_too"],
     _only("loader_refusal_after_staging")),

    ("М24 restore keeps the graph cached over the overlay", WORKING,
     "        for resolved in changed:\n"
     "            path = Path(resolved)\n"
     "            invalidate_path(path)\n"
     "            invalidate_graph_path(path)\n",
     "        for resolved in changed:\n"
     "            path = Path(resolved)\n"
     "            invalidate_path(path)          # MUTATION: the graph cache stays\n",
     ["test_restore_drops_the_graph_cached_over_the_discarded_overlay"],
     _only("restore_drops_the_graph_cached", WORKING_CELLS)),

    ("М25 a missing root disables the checks and imports anyway", IMPORT,
     "    if not _target_root_present(root):\n"
     "        raise _fatal(\n"
     "            _(\"cannot import into {root}: the target profile's root does not exist\")\n"
     "            .format(root=root),\n"
     "            _(\"a profile is imported into an EXISTING graph — open the target \"\n"
     "              \"profile first, or point the import at a file of that graph\"))\n"
     "    graph_files = _graph_files(root)\n"
     "    if destination.resolve() not in graph_files:\n",
     "    graph_files = _graph_files(root)   # MUTATION: a missing root checks nothing\n"
     "    if graph_files and destination.resolve() not in graph_files:\n",
     ["test_a_missing_root_is_refused_before_anything_is_staged"],
     _only("a_missing_root_is_refused_before_anything_is_staged")),

    ("K cosmetic control", IMPORT,
     "def record_identity(record: dict) -> Optional[str]:\n",
     "# a comment changes nothing\ndef record_identity(record: dict) -> Optional[str]:\n",
     []),
]


def _run(guards: str = GUARDS) -> tuple[int, str]:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1",
               KICAD_API_SOCKET="ipc:///tmp/claude-nonexistent.sock")
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", *guards.split(), "-x", "-q",
         "--no-header", "-p", "no:randomly"],
        cwd=str(ROOT), env=env, capture_output=True, text=True)
    return proc.returncode, proc.stdout + proc.stderr


def _fragment(out: str) -> str:
    """The first line that shows WHY the run went red — the assertion/refusal a
    reviewer can compare with the row, never just «failed»."""
    for line in out.splitlines():
        stripped = line.strip()
        if stripped.startswith(("E   ", "E   assert", "ValidationError")):
            return stripped[:160]
    for line in out.splitlines():
        if line.startswith("FAILED ") or "AssertionError" in line:
            return line.strip()[:160]
    return "(no assertion line found)"


def main() -> int:
    red = 0
    misses = []
    for row in MUTATIONS:
        name, rel, old, new, expected = row[:5]
        guards = row[5] if len(row) > 5 else GUARDS
        path = ROOT / rel
        text = path.read_text(encoding="utf-8")
        hits = text.count(old)
        if hits != 1:
            print(f"[SKIP/MISS] {name}: matches {hits} times — template must "
                  f"match exactly once")
            misses.append(name)
            continue
        path.write_text(text.replace(old, new, 1), encoding="utf-8")
        try:
            code, out = _run(guards)
        finally:
            path.write_text(text, encoding="utf-8")
            restored = path.read_text(encoding="utf-8") == text
        if not restored:
            print(f"[FAIL] {name}: the file was NOT restored")
            return 2
        # The plan's rule: after EVERY restore the guard set must be green again.
        green_code, _green_out = _run(guards)
        if green_code != 0:
            print(f"[FAIL] {name}: the guard set is NOT green after restore "
                  f"(exit {green_code})")
            return 2
        if expected:
            failed = [cell for cell in expected if f"FAILED {cell}" not in out
                      and f"::{cell}" not in out]
            if failed or code == 0:
                print(f"[MISS] {name}: nothing went red "
                      f"({failed or 'whole run green'})")
                misses.append(name)
                continue
            red += 1
            print(f"[red] {name}")
            print(f"      file: {rel}")
            print(f"      replacement: {new.strip()[:110]}")
            print(f"      nodes: {', '.join(expected)}")
            print(f"      exit: {code}")
            print(f"      fragment: {_fragment(out)}")
        else:
            if code == 0:
                print(f"[control survives] {name}  (exit 0, restore green)")
            else:
                print(f"[MISS] {name}: the cosmetic control reddened the run")
                misses.append(name)
    print(f"\nverdict: {red} as expected, {len(misses)} miss(es)")
    for miss in misses:
        print(f"  - {miss}")
    return 0 if not misses else 1


if __name__ == "__main__":
    raise SystemExit(main())
