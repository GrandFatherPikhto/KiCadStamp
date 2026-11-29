# kicadstamp/diagnostics/run_refresh_slot_side_mutations_2026_11_29.py
"""Mutation rows for С1 — «a re-read keeps every existing role's side»
(plan_2026_11_29_refresh_existing_component_sides).

The contract the rows attack: updating an EXISTING component slot normalizes its
side in the cell's frame (`CellFrame.layer_to_cell`), keeps `layer:` only when it
differs from the cell's own and REMOVES a stale one — so the clone planner puts
every part back on the side it is on.

  М01 the side is never written onto an existing slot      (cells а/б)
  М02 the normalization bypasses `frame.layer_to_cell`     (cell г)
  М03 the stale override is not removed                    (cell б)
  K   cosmetic control (a comment must change nothing)

Safeguards as in every harness here (rule 38): a template that does not match
exactly once is a MISS; a row that reddens nothing is a MISS; the control must
survive; every file is restored in `finally`, verified by text, and the guard set
is re-run GREEN after every restore. Each red row prints its file, replacement,
the cells it expects, the exit code and the assertion fragment.

Run: `.venv/bin/python -m kicadstamp.diagnostics.run_refresh_slot_side_mutations_2026_11_29`
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

CORE = "kicadstamp/cell_slot_side.py"
CELLS = "tests/trees/test_refresh_slot_side.py"


def _only(expr: str) -> str:
    return f"{CELLS} -k {expr}"


MUTATIONS = [
    ("М01 the side is never written onto an existing slot", CORE,
     "    side = update.get(\"layer\")\n",
     "    side = None                            # MUTATION: no side on an update\n",
     ["test_an_existing_slot_follows_its_part_from_front_to_back"],
     _only("follows_its_part_from_front_to_back")),

    ("М02 the normalization bypasses the cell frame", CORE,
     "        side = frame.layer_to_cell(layer_to_str(fp.layer))\n",
     "        side = layer_to_str(fp.layer)   # MUTATION: raw live side\n",
     ["test_a_mirrored_instance_normalizes_every_slot_in_its_own_frame"],
     _only("mirrored_instance_normalizes_every_slot")),

    ("М03 the stale override is not removed", CORE,
     "    if side is None or side == cell_layer:\n"
     "        record.pop(\"layer\", None)\n",
     "    if side is None or side == cell_layer:\n"
     "        pass                               # MUTATION: the old side stays\n",
     ["test_a_stale_side_override_is_removed_when_the_part_returns"],
     _only("stale_side_override_is_removed")),

    ("K cosmetic control", CORE,
     "def apply_component_update(record: dict, update: dict,\n",
     "# a comment changes nothing\ndef apply_component_update(record: dict, update: dict,\n",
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
