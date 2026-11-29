# kicadstamp/config_working_set.py
"""
ConfigWorkingSet — in-memory staged overlay of the config graph
(2026-09-01, plan techdocs/handoff/deepseek/plan_2026_09_01_project_save_model.md).

"Полный staging": every GUI dock edit lands in the working set instead of on
disk. Every reader that goes through cached_file_read() (config/includes
._load_config_file, config_writer._read_data, gui/config_io.load_data — the
single raw-read chokepoint) sees the staged content for a dirty file, so the
config tree, the name collectors, load_config and Redraw/Apply all reflect
the working state immediately ("сработало"), while the final files stay
untouched until the global Save flushes the working set to disk.

The working set is a process-global singleton (like the file cache) and OFF
by default (`enabled`): CLI runs and pre-existing unit tests never enable it,
so every write helper falls straight through to its physical write exactly as
before. The GUI enables it when a project root is set and clears it on
root-change/close (with the same unsaved-changes guard the tree already has).

NOT to be confused with the retired PendingRegistry (gui/docks/pending.py) —
that staged BOARD edits; this is the config graph in memory.

Flush order (plan step 5 — validated BEFORE any write, so a cross-file
inconsistency aborts with nothing written):
  1. validate the staged graph via load_config(root) — with the read
     interception it reads the staged graph and catches cross-file
     inconsistencies (e.g. an Entity renamed in file A while file B still
     references the old name);
  2. backup every existing dirty file into .history/ (next to the root config);
  3. write each dirty file to a temp sibling + os.replace() in one pass
     (per-file atomic); __new__ files are created, __deleted__ files removed;
  4. invalidate caches and clear the working set.
"""
import copy
import logging
import os
import shutil
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, Iterator, List, Optional

from .utils.file_cache import invalidate_graph_path, invalidate_path

logger = logging.getLogger(__name__)

# Sentinel values stored in a staged dict to mark a whole-file lifecycle state.
# They can never collide with a real config key: real config files are dicts of
# top-level section names; a lone sentinel key inside the staged overlay is a
# structural marker, not part of the file's content.
_NEW = "__kicadstamp_new__"        # file does not exist on disk yet; create on flush
_DELETED = "__kicadstamp_deleted__"  # delete the physical file on flush


class ConfigWorkingSet:
    """The staged overlay. See the module docstring for the model.

    Callbacks (`add_listener`) are plain zero-arg callables — this module is
    core and must not depend on Qt; the GUI subscribes (debounced refresh +
    dirty indicator).
    """

    def __init__(self) -> None:
        # resolved path string -> full staged dict (the file's ENTIRE content,
        # already merged; read-merge-write against it accumulates naturally).
        self._staged: Dict[str, dict] = {}
        # resolved path string -> True when the file doesn't exist on disk yet.
        self._new: set = set()
        # resolved path string -> True when the physical file is to be deleted.
        self._deleted: set = set()
        # Whether staging is active. OFF by default — CLI and pre-existing unit
        # tests never turn it on, so helpers write physically as before.
        self.enabled: bool = False
        # kinds whose "skipped" INFO line was already reported in the CURRENT
        # dirty epoch (see note_skip_report) — reset by clear(), never by a
        # plain stage_write, so Save/Discard re-arm it.
        self._skip_reported: set = set()
        self._listeners: List[Callable[[], None]] = []

    # ── read side (used by cached_file_read / _read_data) ─────────────────

    def is_staged(self, resolved: str) -> bool:
        return resolved in self._staged

    def staged_content(self, resolved: str) -> Optional[dict]:
        """The staged dict for `resolved` (the file's whole content), or None
        when the file is not staged. The caller must deepcopy before mutating
        (same contract as the file cache's shared objects)."""
        return self._staged.get(resolved)

    def is_new(self, resolved: str) -> bool:
        return resolved in self._new

    # ── snapshot / forced staging (the tree import, 29.11) ────────────────

    def capture(self) -> dict:
        """An opaque snapshot of the staged state — for a caller that stages its
        own writes and must be able to put the set back EXACTLY as it was (a
        refused tree import, plan_2026_11_29_import_trees_with_sheet_map, Т2а).
        The user's own unsaved edits are part of that snapshot and survive.

        Shallow on purpose: `stage_write` deep-copies a dict on the way IN and
        nothing mutates a staged dict in place, so holding the same objects costs
        nothing and cannot observe a later write."""
        return {"staged": dict(self._staged), "new": set(self._new),
                "deleted": set(self._deleted)}

    def restore(self, snapshot: dict) -> None:
        """Put the set back to `snapshot` (see `capture`).

        Every path whose staged state DIFFERS from the snapshot gets its graph
        cache dropped: a `load_config` that ran over the overlay cached the
        FUTURE graph, and without the invalidation the next read would keep
        showing the state we just discarded — a refusal would look like a
        successful import. Listeners are notified, so the docks redraw what is
        really staged (Д3: the import's success path is what makes the GUI see
        it)."""
        before = self._staged
        after = snapshot["staged"]
        changed = {p for p in set(before) | set(after)
                   if before.get(p) != after.get(p)}
        changed |= set(self._new) ^ set(snapshot["new"])
        changed |= set(self._deleted) ^ set(snapshot["deleted"])
        self._staged = dict(after)
        self._new = set(snapshot["new"])
        self._deleted = set(snapshot["deleted"])
        for resolved in changed:
            path = Path(resolved)
            invalidate_path(path)
            invalidate_graph_path(path)
        if changed:
            self._notify()

    @contextmanager
    def forced(self) -> Iterator[None]:
        """Stage even when the set is OFF, for the duration of the block, and put
        `enabled` back exactly as found — even on an exception.

        A caller that must validate a future state needs its overlay to be
        VISIBLE to every reader: `cached_file_read` honours staged content only
        while `enabled`. `stage_write` itself never checks the flag, so turning
        it on is enough; content staged inside the block STAYS staged after it
        (only the flag is restored) — the GUI commits it with the user's Save,
        while a caller that started with the set off publishes it itself."""
        previous = self.enabled
        self.enabled = True
        try:
            yield
        finally:
            self.enabled = previous

    # ── write side ───────────────────────────────────────────────────────

    def stage_write(self, path: Path, data: dict) -> None:
        """Stage a whole-file write: `data` becomes the file's entire staged
        content (the write helpers already read-merged it). Marks the file
        dirty, records it as a to-be-created file when it doesn't exist on
        disk, drops any pending delete, invalidates the graph cache (otherwise
        a stale cached Config would shadow the staged state) and notifies
        listeners."""
        resolved = str(path.resolve())
        if not path.exists():
            self._new.add(resolved)
        self._deleted.discard(resolved)
        self._staged[resolved] = copy.deepcopy(data)
        invalidate_graph_path(path)
        self._notify()

    def stage_delete(self, path: Path) -> None:
        """Stage a whole-file delete (carried out by flush). Marks the file
        deleted and drops any staged content/new marker for it."""
        resolved = str(path.resolve())
        self._deleted.add(resolved)
        self._staged.pop(resolved, None)
        self._new.discard(resolved)
        invalidate_graph_path(path)
        self._notify()

    def dirty_paths(self) -> List[Path]:
        """Every staged file (including staged-deleted ones) as a Path, in
        stage order. New/deleted markers are resolved by flush from
        _new/_deleted."""
        return [Path(p) for p in (set(self._staged) | set(self._deleted))]

    def is_dirty(self) -> bool:
        return bool(self._staged or self._deleted)

    def note_skip_report(self, kind: str) -> bool:
        """True only the FIRST time this `kind` is reported while the working
        set is dirty; every later call in the SAME dirty epoch gets False.

        Д2′ (2026-10-08): the two upgrade sweeps stand down with an INFO line
        whenever the working set holds unsaved changes — once per `load_config`
        call, i.e. 16 times per «Update from selection» (the live 32 lines). The
        line is WANTED, but once per ACTION: the caller logs INFO on the first
        True and DEBUG afterwards, so `msgid` and text never change. The state
        lives HERE, next to the epoch its meaning depends on: `clear()` (Save via
        flush, Discard, a root switch/close) resets it, while `stage_write`
        deliberately does NOT — so the whole dirty epoch reports once. Not gated
        on `enabled`: only the dirty path asks at all (a clean set takes the warm
        `os.stat` path and never reaches here)."""
        if kind in self._skip_reported:
            return False
        self._skip_reported.add(kind)
        return True

    def clear(self) -> None:
        """Drop the whole working set (Discard, or a root switch/close). Does
        NOT touch disk; cache invalidation is done by the next physical read
        (or explicitly by the caller via reload-from-disk)."""
        changed = bool(self._staged or self._new or self._deleted)
        self._staged.clear()
        self._new.clear()
        self._deleted.clear()
        # A new dirty epoch: the "skipped" line must be reportable again.
        self._skip_reported.clear()
        if changed:
            self._notify()

    # ── listeners (GUI subscribes for debounced refresh + dirty ●) ────────

    def add_listener(self, fn: Callable[[], None]) -> None:
        self._listeners.append(fn)

    def remove_listener(self, fn: Callable[[], None]) -> None:
        if fn in self._listeners:
            self._listeners.remove(fn)

    def _notify(self) -> None:
        for fn in list(self._listeners):
            try:
                fn()
            except Exception:  # a listener must never break staging
                logger.exception("ConfigWorkingSet listener failed")

    # ── flush (the global Save) ───────────────────────────────────────────

    def flush(self, root: Path) -> List[str]:
        """Commit the working set to disk in the plan's atomic order. Returns a
        list of human-readable error messages (empty on success).

        This is the MAIN write path in the GUI: with a project open every dock
        edit is staged, and this is what puts it on disk (dock_hub enables the
        working set). It therefore owes the same contract as the one writer,
        write_config_file — which is what it uses (§Д4 of the Т3 acceptance).

        1. validate the STAGED graph first via load_config(root) — nothing is
           written on a cross-file inconsistency;
        2. refuse to touch a file that has become NEWER on disk (another machine
           lifted it and Syncthing delivered it): our content is older, so
           writing would destroy what we do not know. Step 1 cannot see this —
           it reads the staged OVERLAY, not the disk;
        3. backup every existing dirty file into .history/ (project root) — a
           dated copy of the PREVIOUS bytes, taken before the write. That copy
           IS the `.bak` this path needs, so the writer is asked for no second
           one; a file whose copy does not come off is not written at all;
        4. write each dirty file through write_config_file(backup=False) —
           atomic write, format stamp, cache invalidation: one writer owns them;
           create __new__ files, remove __deleted__ files;
        5. clear the working set.
        """
        errors: List[str] = []
        dirty = sorted(set(self._staged) | set(self._deleted))
        if not dirty:
            return errors

        # 1. Validate BEFORE any write. load_config reads through the staged
        #    overlay (cached_file_read interception), so this validates the
        #    exact state that is about to be committed.
        from .config.loader import load_config  # lazy — avoids import cycles
        try:
            load_config(str(root))
        except Exception as e:  # noqa: BLE001 — any failure aborts the flush
            errors.append(str(e))
            return errors

        root_dir = root.resolve().parent if root else None

        # 2. Format guard BEFORE any write. read_version REFUSES a file newer
        #    than this build (refuse_newer), so one such file stops the WHOLE
        #    flush with the refusal's own message and nothing is written.
        from .config.format_version import read_version  # lazy
        for resolved in dirty:
            if resolved in self._new:
                continue  # no file on disk yet: nothing to compare against
            path = Path(resolved)
            if not path.exists():
                continue
            try:
                read_version(path)
            except Exception as e:  # noqa: BLE001 — unreadable aborts too
                errors.append(str(e))
        if errors:
            return errors

        # 3. Backup existing dirty files into .history/ (project root).
        backup_failed: set = set()
        for resolved in dirty:
            path = Path(resolved)
            if path.exists():
                try:
                    backup_to_history(path, root_dir)
                except OSError as e:
                    errors.append(
                        "history backup failed for {path}: {error} — that file "
                        "was NOT written".format(path=path, error=e))
                    backup_failed.add(resolved)

        # 4. Write all dirty files through the ONE writer, create new, delete.
        from .config_writer import write_config_file  # lazy — avoids cycles
        self.enabled = False  # physical writes must not re-stage
        try:
            for resolved in dirty:
                path = Path(resolved)
                if resolved in backup_failed:
                    continue  # its copy did not come off — do not write it
                try:
                    if resolved in self._deleted:
                        if path.exists():
                            path.unlink()
                    else:
                        if resolved in self._new:
                            path.parent.mkdir(parents=True, exist_ok=True)
                        # backup=False: the .history/ copy above is the copy of
                        # the previous bytes; write_config_file still refuses a
                        # file that became newer and still writes atomically.
                        write_config_file(path, self._staged[resolved],
                                          backup=False)
                except OSError as e:
                    errors.append("write failed for {path}: {error}".format(
                        path=path, error=e))
                    continue
        finally:
            self.enabled = True  # staging resumes (re-enabled even on failure)

        # 5. Clear the working set (successful or not — the written files are
        #    now authoritative; anything left staged is reported by errors).
        self.clear()
        return errors


# Process-global singleton — the GUI enables it when a project root is set.
WORKING_SET = ConfigWorkingSet()


# ── the ACTIVE config-graph root (format-3 writer stamp, У4.1) ─────────────
# The ONE place the writer stamp learns WHICH graph it is writing into. Set
# where the profile is opened (gui/dock_hub's root_changed, next to the working
# set) and by the CLI (--config); visible from worker threads exactly like
# WORKING_SET (a plain module singleton). A write into a FOREIGN graph (the
# entity_export case) says so EXPLICITLY with `with graph_root(...)`, never by
# silently swapping the process-wide value.
_active_graph_root: Optional[Path] = None
# profile_copy copies a whole profile VERBATIM (UUIDs preserved, Денис 03.10);
# stamping a partially-written new graph would false-refuse references to files
# not copied yet, so it turns the stamp off for the duration — explicitly, by
# name, at its own call site.
_stamp_disabled: bool = False


def active_graph_root() -> Optional[Path]:
    """The root config file of the graph a writer is currently writing into, or
    None when no profile is open (CLI without --config, unit tests)."""
    return _active_graph_root


def set_active_graph_root(root) -> None:
    """Set (or clear, with None) the process-wide active graph root. Called by
    gui/dock_hub on root_changed and by the CLI entry point."""
    global _active_graph_root
    _active_graph_root = Path(root) if root is not None else None


@contextmanager
def graph_root(root) -> Iterator[None]:
    """Temporarily write into a DIFFERENT graph (a foreign profile), then restore
    the previous root. Used by entity_export when the target's root is known."""
    global _active_graph_root
    previous = _active_graph_root
    _active_graph_root = Path(root) if root is not None else None
    try:
        yield
    finally:
        _active_graph_root = previous


def is_stamp_disabled() -> bool:
    return _stamp_disabled


@contextmanager
def format3_stamp_disabled() -> Iterator[None]:
    """Turn the format-3 writer stamp OFF for the duration — the profile_copy
    case (a verbatim copy of a whole graph, UUIDs preserved)."""
    global _stamp_disabled
    previous = _stamp_disabled
    _stamp_disabled = True
    try:
        yield
    finally:
        _stamp_disabled = previous


def _history_dir(root_dir: Optional[Path]) -> Path:
    """The project's .history/ directory — created automatically next to the
    root config file (the project root), exactly once, lazily."""
    base = (root_dir or Path(".")).resolve()
    d = base / ".history"
    d.mkdir(parents=True, exist_ok=True)
    return d


def backup_to_history(path: Path, root_dir: Optional[Path] = None) -> Path:
    """Timestamped copy of `path` into the project's .history/ directory.

    .history/ lives next to the root config file (the project root) and is
    created automatically. The backup name encodes the file's path RELATIVE to
    the root (so two files that share a stem never collide), plus a sortable
    timestamp; an existing backup is never overwritten (a collision adds a
    counter suffix). Only existing files are backed up — a to-be-created
    (__new__) file has nothing to copy.
    """
    resolved = path.resolve()
    hdir = _history_dir(root_dir)
    try:
        rel = resolved.relative_to(root_dir.resolve() if root_dir else Path(".").resolve())
        rel_part = str(rel).replace(os.sep, "__")
    except ValueError:
        rel_part = resolved.name
    stem = Path(rel_part).stem
    suffix = Path(rel_part).suffix or path.suffix or ""
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    target = hdir / "{stem}_{stamp}{suffix}".format(stem=stem, stamp=stamp, suffix=suffix)
    n = 1
    while target.exists():
        target = hdir / "{stem}_{stamp}_{n}{suffix}".format(
            stem=stem, stamp=stamp, n=n, suffix=suffix)
        n += 1
    shutil.copy2(resolved, target)
    return target
