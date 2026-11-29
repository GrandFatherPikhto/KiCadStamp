# kicadstamp/diagnostics/run_internode_context_mutations_2026_11_29.py
"""Mutation rows for И1 — «Select → ReRead keeps the bridge through a cell's
copper» (plan_2026_11_29_internode_select_reread_context).

The contract the rows attack: a re-read over a SELECTION that has already lost
the cell copper (Select subtracted it) must restore that copper as CONNECTIVITY
CONTEXT — the path is whole again, the record keeps its full signature, and only
the SELECTED pieces become its geometry. An unselected free bridge is never
context, and unproven copper is never declared a cell's.

  М01а the cell copper is not passed as context          (cell а: the bridge is lost)
  М01б … through a cell via and a layer change            (cell б)
  М01в … on the branch to the other node                  (cell в)
  М02  the subtraction is skipped (the context stays in
       the record's geometry)                              (cell а: cell copper in a record)
  М03  every live piece is passed as context               (cell к: unproven copper claimed)
  K    cosmetic control (a comment must change nothing)

Safeguards as in every harness here (rule 38): a template that does not match
exactly once is a MISS; a row that reddens nothing is a MISS; the control must
survive; every file is restored in `finally`, verified by text, and the guard set
is re-run GREEN after every restore. Each red row prints its file, replacement,
the cells it expects, the exit code and the assertion fragment.

Run: `.venv/bin/python -m kicadstamp.diagnostics.run_internode_context_mutations_2026_11_29`
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

IMPORT = "kicadstamp/internode_capture.py"
CELL_COPPER = "kicadstamp/internode_cell_copper.py"
CELLS = "tests/net/test_internode_select_reread_context.py"


def _only(expr: str) -> str:
    """A per-row guard: the new cells file and ONE cell expression."""
    return f"{CELLS} -k {expr}"


MUTATIONS = [
    ("М01а the cell copper is not passed as context", IMPORT,
     "    units, unit_warnings = find_copper_units(adapter, context.merged(area_items),\n",
     "    units, unit_warnings = find_copper_units(adapter, list(area_items),  # MUTATION\n",
     ["test_a_cell_track_keeps_the_bridge_when_the_selection_lost_it"],
     _only("a_cell_track_keeps_the_bridge")),

    ("М01б … through a cell via and a layer change", IMPORT,
     "    units, unit_warnings = find_copper_units(adapter, context.merged(area_items),\n",
     "    units, unit_warnings = find_copper_units(adapter, list(area_items),  # MUTATION\n",
     ["test_a_cell_via_restores_the_path_and_never_enters_the_record"],
     _only("a_cell_via_restores_the_path")),

    ("М01в … on the branch to the other node", IMPORT,
     "    units, unit_warnings = find_copper_units(adapter, context.merged(area_items),\n",
     "    units, unit_warnings = find_copper_units(adapter, list(area_items),  # MUTATION\n",
     ["test_a_free_branch_stays_inter_node_when_the_context_reaches_the_other_node"],
     _only("a_free_branch_stays_inter_node")),

    # М02 targets the SUBTRACTION, not the trim: the two defend the same property on purpose
    # (the trim narrows to the selection, the subtraction gives owned pieces back), so removing
    # only one of them is an EQUIVALENT mutant — measured while writing this rig.
    ("М02 the subtraction is skipped", CELL_COPPER,
     "    kept, used, given, whole, lines, dropped = subtract_units(\n",
     "    kept, used, given, whole, lines, dropped = list(units), None, 0, 0, [], []  # MUTATION\n"
     "    _unused = subtract_units(\n",
     ["test_a_cell_track_keeps_the_bridge_when_the_selection_lost_it"],
     _only("a_cell_track_keeps_the_bridge")),

    ("М03 every live piece is passed as context", CELL_COPPER,
     "    items = [item for kind in (\"track\", \"via\")\n"
     "             for item in (live.get(kind) or ())\n"
     "             if getattr(item, \"uuid\", None) in mapping.uuids]\n",
     "    items = [item for kind in (\"track\", \"via\")     # MUTATION: unproven copper\n"
     "             for item in (live.get(kind) or ())]\n",
     ["test_the_context_is_exactly_the_proven_cell_copper"],
     _only("the_context_is_exactly_the_proven_cell_copper")),

    ("K cosmetic control", CELL_COPPER,
     "def cut_unselected(unit, keep: Iterable[str]):\n",
     "# a comment changes nothing\ndef cut_unselected(unit, keep: Iterable[str]):\n",
     []),
]


def _run(guards: str) -> tuple[int, str]:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1",
               KICAD_API_SOCKET="ipc:///tmp/claude-nonexistent.sock")
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", *guards.split(), "-x", "-q",
         "--no-header", "-p", "no:randomly"],
        cwd=str(ROOT), env=env, capture_output=True, text=True)
    return proc.returncode, proc.stdout + proc.stderr


def _fragment(out: str) -> str:
    """The first line that shows WHY the run went red."""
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
        guards = row[5] if len(row) > 5 else CELLS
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
