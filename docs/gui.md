# PyQt6 GUI

A persistent window meant to stay open alongside KiCad while you work — not a one-shot script like
the CLI. Wraps `kicadstamp.explore`/`kicadstamp.author`/`KiCadBoardAdapter`/`ApplyPipeline`
directly; nothing new is reimplemented here that the CLI doesn't already do. For the underlying
extraction/placement mechanics themselves, see [docs/config.md](config.md) (`.sexp` shape) and
[docs/commands.md](commands.md) (CLI equivalents of every action below).

## Launching

```bash
python kicadstamp_gui.py [--timeout-ms 5000] [--verbose]
```

`--timeout-ms` sets the IPC timeout for THIS run and overrides the value saved in
Settings → KiCad whenever it is passed; without it the saved setting is used, and
`DEFAULT_TIMEOUT_MS` (5000 ms) is the fallback. `--verbose` seeds the Log dock's Verbose checkbox
(see below) so DEBUG-level detail is visible from the first run instead of having to turn it on
after something goes wrong.

## Layout

Top-level docks plus a status bar (2026-09-05: the right-hand **fieldstool** dock
and the bottom **Pending changes** dock were folded into the Components
master-detail; 2026-10-01: the bottom area gained the **Copper duplicates** panel,
tabified with the Log):

- **Left** (group tabs at the bottom of the group): **Components**, **Config**,
  **Trees** — each a master-detail dock:
  - **Components** — since 2026-09-05 a splitter: left a tab widget whose tabs
    sit ON TOP — **Components** (the Role/Cluster tree) and **Pending changes**
    (the schematic-vs-board diff) — and the embedded **fieldstool** window as
    the right pane.
  - **Config** — the include-graph tree (left) + its context QView (right).
  - **Trees** — one tab per tree, each a tree | form-panel splitter (ONE panel
    that follows the selection — no Anchor/Node tabs).
- **Bottom**: **Log**, with the **Copper duplicates** panel (2026-10-01) as a
  second tab next to it.
- **Status bar**: the **connection badge**, the **KiCad response** latency readout
  (median of the selection-poll round trip, e.g. `KiCad: 1.2 ms`; empty while
  disconnected), the busy indicator while a long operation runs, Reconnect/Refresh
  button, Always on top / Tray icon (Settings), Open fieldstool button, KiCad
  processes... button.

The **connection badge** is the status bar's persistent pill (2026-10-14, plan
`plan_2026_10_14_connection_badge`, `gui/connection_badge.py`) — the ONE home of "is KiCad
connected": a rounded green fill with the board's name and the component count
(`3CH-AWG-TIA-v103 · 73 components`; the counter sits after a colon so no plural forms are
needed), or a red fill reading **Not connected**, with the poll's error text in its tooltip.
One failure is NAMED instead of echoed (2026-10-15, Ч3): while KiCad is up with no PCB editor
open, every connect attempt fails with the IPC text "no handler available … GetOpenDocuments", and
the tooltip reads **KiCad is running, but no PCB editor is open — open the board in KiCad (PCB
Editor)**. The Log gets ONE line per failure series, not one per ~5 s tick, and the "Connected to
KiCad" line and kipy's newer-than-API warning are written once per (KiCad, kipy API) version pair
with repeats at DEBUG — nothing is silenced, the file log keeps every tick.
The count is the snapshot's size **as of the last board read** — the same honest qualifier the
old sentence in the left label carried: the automatic tick never refreshes a connected board, so
"now" would be a promise nothing keeps. The badge turns red on whichever poll tick lost KiCad
(the ≤ 400 ms selection tick usually notices first) and green again only after a successful SLOW
poll. Two deliberate exclusions: a momentary, intentional disconnect that no poll saw
(fieldstool's *Apply* drops the shared connection while it writes the schematic) is NOT mirrored
— if KiCad is really gone, the next tick (≤ 5 s, the reconnect interval) turns the badge red;
and the one-off messages (`Project saved`, `Nothing to save`, "unsaved config changes
discarded") live in the stretchable LEFT label and never touch the badge. That label used to
carry the connection state as well, which is exactly why saving the project erased it.

The **KiCad processes...** button opens a picker listing every running `kicad.exe` (PID, Windows
"Not Responding"/"Running" status, window title) — a shortcut for "look in Task Manager, pick the
stuck one, force-close it by hand" (added after a crashed/frozen KiCad process, left running
alongside a fresh one, blocked the fresh one's IPC connection). Deliberately never automatic: kipy
has no way to check any KiCad process for unsaved changes, so closing one is always something a
human picks and confirms here, never a heuristic decision the tool makes on its own (see
`gui/kicad_processes_dialog.py`).

Nothing here pushes updates from KiCad — kipy 0.7.1 has no selection/board-change events, so
"live" means polled: a slow timer (~2s) reconnects while disconnected and, while CONNECTED, asks
KiCad exactly one cheap question — which BOARD has it open (`gui/board_switch_watch.py`, В of
plan_2026_10_15_honest_live_read). A board switched inside KiCad is otherwise invisible: the
connection holds the descriptor captured at connect, so the badge, the snapshot and every live
read would keep describing the previous board. The tick re-reads the board ONLY when that name
changed (measured 20.10.2026 on 3CH-AWG-TIA-v103, 336 footprints: the identity request is 0.127 ms
median, a refresh plus the board read it forces is ~30 ms). It never rebuilds the tree on an
unchanged board — an earlier version refreshed on every tick, and the visible flicker on an idle
board was worse than useless. Rebuilding the full snapshot otherwise happens only on an explicit
action — the status-bar button (**Reconnect** while disconnected, **Refresh** while connected). A
fast timer (~400ms) tracks the board's own selection and reflects it back into the tree.

**A cluster that is not a rigid copy of its cell is REFUSED, in the Log** (2026-10-20,
plan_2026_10_15_honest_live_read Ч1-А): every consumer that would WRITE a frame into the config —
"Read current position" on a tree node, the node form's read button, the mount-anchor marker read,
tree-from-selection — checks the fitted frame against the EXISTING `RIGID_TOLERANCE_MM` and refuses
when the cluster on the board is not a rigid copy of the cell. The text names the cluster and the
cell, the worst deviation, the 2–3 worst roles with their refdes, and both exits ("put the
component(s) back onto the cell's places (Redraw)" — or, if the board is right now, "re-read the
cell from the selection"). The refusal is a **Log line at ERROR level, never a modal**
(`NonRigidClusterError`, `gui/docks/live_position.py`); a node whose non-rigid PARENT diverged is
refused naming the parent. The drawing consumers (the overlay bbox/marker workers) stay non-strict
and keep drawing what is on the board — the value of a non-rigid frame is a guess by definition,
which is exactly why writing it is no longer allowed.

**DRC markers in the selection are not a lost connection** (2026-10-15): KiCad sends every
`PCB_MARKER` in `GetSelection` as an EMPTY `google.protobuf.Any`, which kipy's own selection
reader cannot unpack. Selecting a group that contains DRC markers therefore used to look like a
dead connection to the fast tick. The adapter now skips such items (and any type kipy does not
know), keeps the readable ones, and logs the skipped count once per change — the badge stays
green and the tree keeps tracking the selection.

**A snapshot is a cache, never an authority** (2026-10-20, Ч1-Б of the same plan): a MISS in a
non-empty `connection.snapshot` — no (Role, Cluster) row, a bare Role missing, or a row naming a ref
the live board no longer has — is answered by the LIVE board, once. Before this, a snapshot built
from the board open at connect time said "cluster X is not on the live board" about a cluster
standing in front of the user right after a board switch (the bad case of the same family as В: the
snapshot described a board nobody had open). A HIT is still free — it is the miss that costs one
sweep, and only the live board may answer "not there" (`_role_candidates`,
`resolve_footprint_by_cluster_role`).

The window has a **menu bar** with two top-level menus built by FUNCTION, not per dock: **File**
(Open/New/**Save**/**Discard unsaved changes...**/Recent/Close/Quit — see
[docs/hotkeys.md](hotkeys.md)) and **View** (2026-08-27, one checkable entry per top-level dock, so a
closed dock can be brought back without restarting).

## Busy indicator (2026-09-12)

**While a board operation runs, the status bar says so — and says which one.** Every operation the
USER starts (Extract/Redraw, an imprint Record/Re-source/Reread, the inter-node copper re-read,
a node's *Reread current position* from the node context menu, "Whose copper is this?", the snapshot
rebuild in front of an Extract dialog, …) shows a short word in the status bar for its whole
duration:

    Working with the board: placing

The word comes from the `start_long_op` call site (`busy_text=...`, already translated); an operation
that does not name itself shows the generic *Working with the board…* instead. The label is cleared
the moment the operation finishes — **on success and on error alike** — and the application-wide wait
cursor is set for the same interval. A hung operation (KiCad not answering) keeps the label up on
purpose: that is the truth, and there is nothing to time out here.

The indicator is driven by `LongOpController` alone — through the module-level
`gui.worker.set_busy_reporter` hook that `MainWindow` installs once (`_set_busy`) — and **never** by
`connection.long_op_active`: the fast ~400 ms selection poll raises that flag too
(`PollWorkerHandle.submit`), so an indicator keyed on it would blink several times a second on an
idle board. The background poll stays invisible on purpose — the user did not start it.

Where the operation has a widget of its own — a dock button, or the Tools-menu `QAction` that started
a menu-only flow (Redraw selected/whole tree, the two copper reads, Record and Re-source) — that
widget is handed to `start_long_op` as well, so it is greyed out for the
duration
and a second click on the same entry is refused instead of starting a second board read on the one
shared kipy socket. Flows started by a context-menu action built on the fly (the node's *Reread
current position*), by a page switch or by a root switch have nothing stable to disable and pass an
empty list — each such call site carries a one-line comment saying why.

**A read with no operation of its own is REFUSED while the one socket is taken** (2026-09-12, plan
`plan_2026_09_12_ui_thread_board_reads`): the ~400 ms selection poll raises `long_op_active` for its
own in-flight REQ transaction, and a read that went straight to the shared adapter during that window
is exactly what produces `Error receiving reply from KiCad: Operation canceled`. `gui.worker.
socket_busy(connection)` is the single check every such read now carries — the Placer's **Select on
board**, the node form's **Read current position**, the node context menu's **Reread current
position**, the anchor form's board-frame base read and the first-run copper heads-up in front of a
redraw. A refused action does nothing at all (nothing is written, nothing is highlighted, the fields
keep their values) and is simply repeated: the tick holds the socket for milliseconds. The same plan
moved the one flow whose read could genuinely take seconds — the node's **Reread current position** —
onto a worker under `start_long_op`, so it no longer freezes the window either.

**Every path that only READS the board refuses with the READ-ONLY footer** (2026-10-20, plan
`plan_2026_10_15_extract_and_read_paths_cleanup` Ч2): "Nothing was placed or modified on the board — this
was a read-only check." instead of "Placement stopped, board not modified. Fix the config and run again."
The ordinary footer is true only where the run really stops a placement (CLI apply, MCP, config
validation) and stays there. The read paths that carry the honest one are: Extract from the selection and
its origin resolution, the net-trace Extract, Select cell / Fill from selection, Place marker / Read
position of the anchor page, the Refs tab's Take selection, the imprint capture, and — through a `verdict`
parameter passed by its two READING callers — the node form's **Read current position** and the node
context menu's **Reread current position**. The SAME tree helper's write-side callers (the rehang read of
*Move to…*, the mount rebase) pass nothing and keep the ordinary footer, because there a config edit
really is being prepared. Two write paths are deliberately out of scope and named so: `gui/board_overlay.py`
(the overlay layer is drawn and erased there) and `gui/docks/entity_export.py` (a profile import/export,
not a board read at all).

The tree-anchor base read of the now-removed (13.10, plan_2026_10_13_trees_menus_cleanup) **Instantiate
from Cell…** dialog left that refused list on 2026-09-14 (plan_2026_09_14_ui_thread_offenders): it cost
1x `get_footprints` plus one field read PER footprint (138.6 ms measured on a 325-footprint board), so it
ran on a worker under `start_long_op` and a busy socket got ONE deferred retry (120 ms) before the same
manual answer. The cell-anchor page's Role narrowing left the board entirely in the same change: it is a
HINT and reads the board snapshot the GUI already holds, so it costs no IPC at all.

## Worker teardown (2026-09-18)

**The worker of a long operation is destroyed on the UI thread, and never by
`finished.connect(worker.deleteLater)`.** That line is what froze the GUI for good on 2026-09-18: `finished`
is emitted INSIDE the worker thread (Qt's own `QThreadPrivate::finish`), so the connection is a direct call —
`deleteLater` posts its DeferredDelete event into the WORKER's queue, and `finish` drains exactly that queue
right after. The Python-subclassed `QObject` was therefore destroyed on a foreign thread, where sip takes the
GIL, while the UI thread held the GIL and waited for a Qt signal/slot mutex (`QBasicMutex::lockInternal` in
`diagnostics/freeze_2026_09_18_boundary_dialog_pyspy.txt`). Neither thread could move. Qt takes those mutexes
from a pool keyed by address, so unrelated objects collided — a brand-new `QComboBox` against the dying
worker — which is why it looked random and rare.

`LongOpController._on_thread_finished` drops the last Python reference; sip deletes the C++ object right
there, on the UI thread. It is connected first among the `finished` slots out of tidiness, but the order is
not what makes this work: dropping the last reference destroys the object immediately by refcount, while
`deleteLater` only posts a DeferredDelete event, so the worker is destroyed before its `QThread` whichever
way the three slots are connected (measured both ways —
`diagnostics/claude_probe_finished_slot_order_2026_09_18.py`). Deliberately NOT in `_release()`: that runs while the `succeeded`/`failed` payload is
still being delivered and `run()` can be on the worker thread's stack. Deliberately NOT `deleteLater` from the
main thread either: the event goes into the finished thread's queue and the object is simply never destroyed
(measured, `diagnostics/probe_worker_move_back.py` — which also shows Qt REFUSING the plan's other idea, moving
the object back to the main thread first: `Cannot move to target thread`, affinity unchanged, both while the
thread runs and after it finished). The neighbouring `finished -> thread.deleteLater` STAYS: a `QThread`
belongs to the thread that created it, so it was never part of the problem.

The persistent poll worker (`PollWorkerHandle`) is the opposite case by design: it is built WITH the handle,
holds no `deleteLater` connection at all and dies with the handle at shutdown, on the main thread.

Guards: `tests/gui/test_worker.py` (the worker is destroyed on the UI thread on both the success and the failure
path, the payload is delivered while the worker is still alive, the `QThread` is still deleted) and the
structural ast tripwire `tests/gui/test_no_worker_deleted_in_foreign_thread.py`. Mutations М1–М5:
`diagnostics/mutate_worker_delete_deadlock.py`. Note for whoever measures this next: when a Python-subclassed
`QObject` dies by refcount (the fixed path), PyQt does NOT call Python slots for `destroyed` — the teardown
thread is observed through a `weakref` callback instead
(`diagnostics/probe_worker_teardown_instrument.py`).

## A failed Qt action no longer ends the session (2026-09-24)

An exception escaping a Qt slot used to abort the whole process: PyQt6 calls `qFatal()` while
`sys.excepthook` is still the interpreter's default one, so the window vanished and the session was
lost. `kicadstamp/gui_main.py` now installs the hook from `gui/slot_exception_hook.py` right after
`QApplication` is built and **before** `MainWindow` — the window's own constructor is covered too.

When it fires, this is what you get — and all you get:

* **one CRITICAL line in the Log**, naming BOTH `file:line` places — the entry frame (the slot or
  filter PyQt called) and the failing frame (where the exception was raised) — plus the exception and
  the report path (see `## Log`). The deduplication identity is that PAIR of frames together with the
  exception type, so two DIFFERENT actions that die in one shared library line get two lines, not
  one; one line per identity per session, and the same identity speaks again only when its count
  crosses the next power of ten — a broken `eventFilter` fires on every event delivered to its widget
  (measured: 17 times in half a second), and the Log is a widget on the UI thread.
* **a report file** in `diagnostics/` (`slot_exception_<UTC>.txt`) with the environment and the full
  traceback. That directory is where this project's other diagnostics reports live, and it is
  gitignored.

No dialog, and no widget touched at all: the hook may be running on a worker thread, and after a
failed slot the widget state is not to be trusted. **The action that raised is NOT completed** — the
session lives, the work does not: read the Log (and check the board) before carrying on.

What it does **not** cover, measured (`diagnostics/probe_slot_excepthook.py`, one process per shape):
Qt's own `qFatal` — a `QThread` destroyed while still running, for instance — carries no Python
exception at all, so no Python hook can catch it; and an exception in a NON-Qt thread is reported by
`threading`, which already keeps the process alive. This is not "the GUI never crashes".

A diagnostic run that wants the old, loud behaviour back — a real abort instead of a Log line — only
needs `KICADSTAMP_SLOT_EXCEPTION_HOOK=0`.

## Widget height and scrolling (2026-09-12)

**A field's height is not cosmetics.** Qt computes the height of a `QComboBox`,
`QLineEdit` or `QSpinBox` from the current font, the screen DPI and the platform
style — the number you see on your own machine is not the number your users see.
Pinned to a constant it looks perfect for the author and is broken for everyone
else (clipped text, a half-visible cursor).

The rules:

- **Forbidden**: `setFixedHeight`/`setMaximumHeight` on an input field; a height
  or vertical padding for one through `setStyleSheet`; a vertical
  `Fixed`/`Maximum` size policy used to make a field smaller.
- **Allowed**, and used: height limits on widgets that scroll their own content
  — `QListWidget` (`gui/docks/entity_page.py:100`), `QPlainTextEdit`
  (`gui/docks/log_panel.py:169`), `QTableWidget` (`gui/docks/pending.py:241`) —
  and the declared maximums on the summary lists in
  `gui/fieldstool_window.py:651`/`:774` and `gui/docks/root_metadata.py:309`.
- **The main rule**: `setMinimumHeight(1)` on a container is legal only when a
  `QScrollArea` sits between it and the form's fields — or when the widget
  itself is a `QAbstractScrollArea` that scrolls its own content. Without the
  scroll area Qt stops clipping the container and starts shrinking its children
  proportionally, fields included. Measured on the real Trees dock
  (`diagnostics/probe_trees_dock_form_squeeze.py`; the container is the widget
  pinned to a minimum height of 1, as `gui/dock_hub.py:166` does):

  | container height | first combo, no wrap | fields that lost height |
  |---|---|---|
  | 800 px | 25 px | 0 of 8 |
  | 500 px | 25 px | 5 of 8 |
  | 320 px | 15 px | 8 of 8 |
  | 200 px | 0 px | 8 of 8 |
  | 120 px | 0 px | 8 of 8 |

  With the wrap (Config right pages and Trees form panels): 25 px and 0 of 8 at
  every height — the content scrolls instead of the widgets shrinking.
- `1`, never `0`: Qt treats an explicit `0` as "unset" and falls back to the
  layout's own `minimumSizeHint` (`gui/docks/log_panel.py:157`).
- **When the content does not fit: scroll the content, never squeeze the
  widgets.**

One implementation, `gui/ui_utils.wrap_in_scroll_area()` (with its
`MinHeightScrollArea`: `setWidgetResizable(True)`, minimum height 1, `NoFrame`,
as-needed bars, vertical `Ignored` + horizontal `Preferred`), is used by the
Config right pages (`ConfigTreeDock._wrap_right_page`) and by the Trees dock's
form panels.

A dialog's DESIRED height stays the desired height, but it may not exceed the
screen: `gui/ui_utils.resize_dialog_within_screen()`, used by the four fixed-size
dialogs (Cell 720x600, Project 560x620, Tools 520x560, Settings 780x540 — 620 px
plus the window frame and the task bar does not fit a laptop display at 125 %
scaling). With no screen at all (headless runs) it degrades to a plain
`resize()`.

Since 2026-09-12 (`plan_2026_09_12_node_dialog_usability` §Э3) the dialogs also
REMEMBER the size they were left at: `gui/ui_utils.remember_dialog_size()` — ONE
call that does both halves, because a half-pair fails silently
(restore-without-persist looks right for exactly one launch, then the window is
back to "slopped"). It reads `gui_state.json["dialog_size:<ClassName>"]` — the
class name, never the translated title — and stores the size on every hide/close.
Hiding is the one path every dialog has (`accept()`/`reject()` and the window X
both hide; a non-modal dialog closed with the X never emits `finished()`), hence
the event filter rather than a signal. The restored size goes through the SAME
screen cap as a constant — a size saved on a big monitor cannot hang off a
laptop. Only the SIZE is remembered; a position on another monitor layout would
put the window off-screen.

07.11 (part Б of `plan_2026_11_07_dialog_sizes_and_row_shift`): EVERY window of
`gui/` remembers its size — the node/anchor/tree dialogs, Instances… and the
instance-anchor window it opens, Cell (import preview, copy placement, layers),
Project/Create Project, Tools, Settings, Extract Cluster, Tree from selection,
the imprint Record/Re-source and Boundary-nets windows, Import from profile, the
mounts table, KiCad processes and the two fieldstool confirmations. An ANONYMOUS
`QDialog` (the instance anchor, the two confirmations) passes an explicit `key=`
— without one every anonymous window would share the single
`dialog_size:QDialog` entry. Guard: `tests/repo/test_dialog_sizes.py` reads the
BODY — a class's own methods, or the function that builds an anonymous dialog —
so a file that remembers its MAIN dialog can no longer hide an unsized one (the
exact miss that started this); a half-pair (restore without persist) and an
anonymous window without `key=` are failures, and an exemption must carry its
reason in words.

Guard: `tests/gui/test_no_widget_height_squeezing.py` — an ast tripwire over
`gui/**/*.py` for height calls on field-looking receivers, plus a behavioural
test that squeezes the real central widget to 120 px and requires every visible
field to keep its height. Probes, kept: `diagnostics/probe_min_height_squeeze.py`
(the synthetic mechanism) and `diagnostics/probe_trees_dock_form_squeeze.py`
(the real Trees dock, before/after tables).

## Save model (staging, 2026-09-01)

Every config edit in the GUI lands in an in-memory **working set** first
(`kicadstamp/config_working_set.py`) — the config tree, the name collectors, `load_config` and
Redraw all read the staged state immediately ("it worked"), but **nothing is written to the config
files until File > Save (Ctrl+S) commits the whole project**. This closes the old gap where the
Trees editor had a controlled Save+backup flow while every other dock wrote its config files in
real time.

- **File > Save (Ctrl+S)** flushes the working set to disk atomically: it validates the staged graph
  (`load_config`) BEFORE writing anything, so a cross-file inconsistency aborts with nothing written;
  backs each existing dirty file into `.history/` (next to the root config, timestamped, never
  overwritten); writes each file via a temp + `os.replace()`; then invalidates caches and refreshes
  the docks.
- **File > Discard unsaved changes...** drops the working set and reloads every dock from disk.
  Deliberately does NOT roll back Redraw steps already applied to the live board (that is what
  KiCad's own Ctrl+Z / the operation-log Undo button are for).
- A **●** in the status bar (and on the File > Save item) marks the project as having unsaved
  config changes. Switching or closing the project with a dirty working set asks
  Save/Discard/Cancel first.
- **Leaving the program** asks that SAME Save/Discard/Cancel question, from the same guard (one
  wording, one dialog): the title-bar X with the tray disabled, and **&Quit** — the File menu's
  entry and the tray menu's — ask it BEFORE the "Put back and quit" of the exploded clusters.
  Cancel of either question cancels the quit, and a Save that FAILED keeps the program open.
  Two deliberate exceptions: the X with the tray ENABLED asks nothing, because it only hides the
  window to the tray — the process lives on and no staged edit is lost; and a session shutdown
  while the tray is enabled hides the window the same way, with no question at all (a known gap,
  named here rather than fixed).
- The per-dock Save buttons are GONE (2026-09-01, step 6): every dock auto-stages its record on the
  form's commit points — a field's blur/Enter, a combo pick, a checkbox toggle, an Add/Update/Remove
  row action, or a Trees structural edit. The Placer auto-stages too, with a **silent-skip**: an
  invalid partial placement is never staged (so the working set never holds an invalid record and
  the global Save's graph validation stays intact) and no error is spammed on every blur — the
  record stages as soon as its fields are complete.

## Components tree

Two data sources, one tree, toggled by the **Not yet applied** checkbox:

- **Unchecked (default) — live board.** Groups the live footprint snapshot by **Role** (flat) or
  **Cluster** (hierarchical, split on `/` — `Channel_1/PI_FILTER` nests under `Channel_1`, matching
  the segment-prefix matching used throughout the config system). Click a leaf (one component) or a
  group (everything under it) to select it **on the real board**; the reverse also works — selecting
  something in KiCad's own PCB editor highlights it here. Clicking a **Cluster group node** (only in
  Cluster grouping, only a group — not a leaf) also fills the Placer dock's Cluster field. Since
  2026-08-13 a leaf in **Cluster** grouping shows its role next to the ref — `C1 (C_IN)` (Denis:
  "в дереве Components дописывать кроме Рефа — роль (если есть)"): the role isn't visible anywhere
  else in that mode, while in **Role** grouping it's already the parent group, so it isn't repeated.
- **Checked — not yet applied (schematic).** Same tree, same grouping/filter UI, but the data comes
  from the [fieldstool tab](#fieldstool-tab)'s own already-parsed `.kicad_sch` component list — and,
  since 2026-08-03, only the refs that currently have an actual Role/Cluster discrepancy between the
  schematic and the live board (the same diff Pending changes shows). A component whose schematic and
  board values already agree — including right after a successful Apply — no longer shows up here at
  all (found live: components used to stay listed even with nothing left to apply, which read as a
  bug once Pending changes existed alongside this view). A component never seen on the live board this
  session (no live snapshot entry to compare against) is also not shown, even if it's genuinely on the
  schematic — there's nothing to diff it against. Divergent multi-unit refs (units disagreeing on
  Role/Cluster within the schematic itself) get a ⚠ marker. Clicking a leaf or group here stages that
  target into fieldstool (same as clicking used to inside fieldstool's own, now-retired, internal
  tree) and brings the fieldstool tab to front. Refreshes automatically whenever fieldstool's own
  Rescan runs, or the schematic-vs-board diff changes (a rebuilt board snapshot — the main GUI's
  manual Refresh, or the Rescan itself, which rebuilds it first; the automatic ~2s tick only checks
  which board is open (never a snapshot rebuild)
  once connected — or a Stage/Clear all write).

The grouping choice and the live/schematic toggle are both remembered across restarts. **Filter**
matches ref/role/cluster in either mode; **regex** switches from substring to a case-insensitive
regex (an invalid pattern just flags the field red, it doesn't crash or hide everything).

**Writing Role/Cluster from the Components tree (live mode only — the write row is disabled in the
"Not yet applied" schematic mode, which has no real footprint to write to).** Between the tree and
the mode checkbox sit three controls, and since 2026-09-18 (`plan_2026_09_18_field_overrides_store`
Т5б) they no longer all have the same address.

**Tag selected** (2026-09-08, plan role_cluster_selection_tagging) RECORDS into the project's
**override store** — authoring, the same act the cell editor's Refs tab performs: type a Role and/or
a Cluster value (two editable combo boxes, either independently optional — an empty field means
"don't touch it", NOT "erase it"; if both are empty the button does nothing) and every component in
the current tree selection gets it, recorded under its symbol uuid. A target the last board read
cannot key is refused **by name** and the rest is still recorded. The record is what the resolver
acts on at once (our value outranks the board) and it survives an F8; putting the values ONTO the
board is Т5а's separate action. No connection is needed — only a project, because the store is a
file next to its profile config, and all Tag takes from the board is the LAST READ (where the keys
come from).

**Delete selected** and **Clear all** (2026-08-03) blank out Role AND Cluster on the board
footprints — Delete selected on whatever the tree currently has selected (a leaf or a whole group),
Clear all on every footprint in the live snapshot behind a confirmation dialog (its blast radius is
the whole board). Both fields in one click become ONE commit, so KiCad's Ctrl+Z undoes the whole
batch; a footprint missing a field you're actually writing is skipped and reported, it never rolls
back the batch. Since Т5б they ALSO **drop our stored records** for the same components — blanking
the board alone would be a lie, because our value outranks the board and a leftover record brings
the erased Role straight back ("удалил, а оно есть"), which is worse than "не удалилось". The record
goes for the skipped footprints too: those are exactly the ones a leftover record would resurrect.

Since 2026-09-18 (Т5г of the same plan) the board snapshot this tree, the pickers and Pending changes
all read is built **through the override layer**, that is, WITH the project's store — which is the only
reason a Role that exists in KiCadStamp alone can be chosen at all: a picker can offer nothing beyond
what its snapshot holds. The tree itself is a **showcase**, not a picker, so it must not silently
display a value the board does not carry: a row whose value came from the store is marked
`(from the store)`. That mark is precisely "the value in force ≠ the physical one", and BOTH come out
of one snapshot row — a second read for the physical value was rejected on correctness, not on cost:
the board can move between two passes (a nudged component, KiCad's redraw, an autosave), and Pending
would then show a picture that existed at no single moment. Pending changes' **Board** column is that
physical value. The GUI's own poll adapter follows the project: `root_changed` **rebinds** its store
(`bind_store` — the very call the MCP server makes for its per-call profiles; no reconnect, the socket
is never touched), and the project path is remembered for the next connect, so a root restored at
launch is bound from the first attempt. A **write** by any of the GUI's own panes (the Refs tab,
fieldstool's Stage, the Components tree's Tag/Delete, Pending's "forget") is announced once and reaches
every holder of that store — this adapter included: it re-reads the file from the bound store's own
path and rebinds the layer. The board is deliberately NOT re-read by that event — it did not change,
and spending a socket round-trip on a board nobody changed is exactly what the poll's per-tick
budget forbids (one cheap identity request while connected, never a board re-read).

The combo boxes offer as suggestions the sorted unique Role/Cluster values already present in the
live snapshot — there is no separate fixed vocabulary, the board is its own source of known values,
and a value you just recorded stays in the suggestions. Those
suggestion lists (every dock's Role/Cluster combos, the working-context Cluster combo, the tree
dialog candidates) are re-read from a board snapshot REBUILT on the worker thread at the point of use
— switching a Config right-QView page, or opening a Tree node/anchor dialog (2026-09-11,
plan_2026_09_11_stale_snapshot_role_lists.md) — instead of freezing at connect time (the automatic
poll tick only checks which board is open and never rebuilds the snapshot); the components TREE rows
themselves and the status-bar counter
still update only on the manual Refresh. That rebuild shares the one KiCad socket with the ~400 ms
selection-poll tick, which holds it ~16 % of the time, so a click can meet a busy socket: the rebuild
then makes ONE deferred retry (~120 ms) and, if that is refused too, the lists come from the CACHED
snapshot with a WARN line in the Log — the click always opens its dialog (since 2026-09-14,
plan_2026_09_14_snapshot_refusal_dead_end.md). A live KiCad connection is what feeds them; offline they are
simply empty and every combo stays a free-text picker. Since 2026-09-12 that distribution is also
ORDERED so a list refresh can never sit on the path of an unrelated click: `on_ready` (the Tree node
dialog) runs FIRST and the eight docks are repopulated after it (2026-09-12,
plan_2026_09_12_combo_refresh_deadlock.md). The same fix constrains any combo repopulation:
`set_combo_items` exits early when the list did not change, and silences not only the combo but also
its INTERNAL line edit — `blockSignals` on an editable combo never covered the QLineEdit inside it,
and Qt's own record insertion (`insertItems` → `rowsInserted` → `setCurrentIndex` → that line edit's
`textChanged`) leaked a Python slot call out of a refresh, which re-entered Qt on a non-recursive
signal mutex and froze the whole GUI. That does NOT mean "never touch a combo's internal line edit":
`currentTextChanged`/`currentIndexChanged` never fire for text typed by hand that is not in the item
list, so the internal line edit's `editingFinished` is the ONLY signal that reaches a dock's
autostage for a hand-typed role/cluster (measured 2026-09-12: 0 `currentIndexChanged` emissions for
free-typed text, `diagnostics/probe_combo_line_edit_signals.py`). The rule is about WHICH signal, not
whether: on a combo's internal line edit connect only user-driven signals (`editingFinished`,
`returnPressed`); never connect `textChanged`, which Qt also emits while it rebuilds the model. Both
halves live in code as `own_line_edits()` (any signal, `textChanged` included) and
`combo_line_edits()` (user-driven only) in `gui/docks/_common.py`, with a guard test that fails if a
raw `findChildren(QLineEdit)` scan appears anywhere else in `gui/`. This
covers "one Cluster for a whole group" (Role left empty), "a narrowed subgroup, one Role" (Cluster
left empty), or both at once — authoring Role/Cluster no longer requires the offline
fieldstool/.kicad_sch round-trip.

Since 2026-09-05 (plan components_fieldstool_master_detail) the Components dock is a
**master-detail**: the tree (and the shared **Pending changes** view) live in a left tab widget with
the tabs **on top**, and the embedded [fieldstool pane](#fieldstool-tab) is the right half of a
splitter. Selecting a component — clicking a tree leaf/group in either mode, or a **Pending
changes** row — switches the fieldstool pane to that component (its target + Role/Cluster
prefills).

Since 2026-09-17 (`plan_2026_09_17_spoke_s3_roles_reminder`) that tab's own **title** carries the
reminder that Role/Cluster values currently live on the BOARD only: it reads **Pending changes (N)**,
N being the Role/Cluster values Apply would carry into the schematic (mismatched "Refdes/symbol
mismatch" rows are excluded — Apply drops them). A clean state reads plain **Pending changes**, with
no brackets. The Log gets **one** line when N appears or grows (never one per poll tick), saying to
run Pending changes → **Apply** before the next F8 (Update PCB from Schematic), which would overwrite
those values from the schematic; a separate one-off line reports the Refdes/symbol mismatch rows,
which Apply cannot carry at all. Both the count and both lines come from the diff the tab was already
fed — no extra board or schematic read.

Since 2026-09-18 (`plan_2026_09_18_field_overrides_store`, Т4) the diff has a **third side**: **Ours** —
the value stored for this project (`overrides/<profile>.fields.json`, see
[config.md](config.md)); its resolver priority is the subject of that plan, this tab only SHOWS it.
The table reads **Ref | Field | Schematic | Ours | Board**, and the **Ours** column is always there,
empty store or not: a column hidden "while the store is empty" would need a guard of its own and
raises the question where it went. A row now appears for one more reason than before — when the
schematic still disagrees with OUR stored value, because **Apply would change the schematic** and
that must be visible. Apply writes OUR value where we have one (the board's otherwise, exactly as
before), and a row where **the board has moved away** from both the schematic and our value is tinted
apart, with a tooltip saying that ours still wins: that is a heads-up, not a refusal — the same
symbol is on all three sides, so Apply carries it (unlike the red "Refdes/symbol mismatch" rows,
which stay dropped). For the same reason the reminder line was reworded: its count is no longer
"values on the board but not in the schematic", but "values that would change in the schematic".
The store is pushed in by `FieldsToolDock.set_root_path` — the same `root_changed` that re-points
`root_sheet` — so a project switch can never keep the previous project's overrides.

## Cells tab

A flat list of Cell names read from whatever file is assigned the **Cells** role in Files (see
below). Click one to feed the **Placer** dock's Cell field.

## fieldstool tab

Since 2026-09-05 (plan components_fieldstool_master_detail) fieldstool is the **right pane of the
Components master-detail dock** — there is no separate right-hand dock anymore, and no second
process/window (this is the only way fieldstool runs; a standalone `fieldstool_gui.py` entry point
existed until 2026-08-02, retired as pure duplication). The whole [fieldstool](fieldstool.md) GUI
window (`gui/fieldstool_window.py::MainWindow`) is embedded as-is — `gui/docks/fieldstool_dock.py`
is now only a thin non-dock facade over that window. Its **Pending changes** view (2026-08-03: the
schematic-vs-board Role/Cluster diff — see [fieldstool.md](fieldstool.md#2-apply-kicad-must-be-closed))
is the Components dock's second LEFT tab (the shared single instance, no longer a bottom dock next
to Log). Clicking a Pending row shows that component in the fieldstool pane and reveals it in the
Components tree. It shares this GUI's own `BoardConnection` and single 2s/400ms poll (one kipy
client, one REQ socket — a second independent timer on the same connection would interleave
requests mid-flight). It has no Components tree of its own — the main
[Components tree](#components-tree)'s "Not yet applied" mode covers that job when embedded here
(fieldstool's own tree, `fieldstool/gui/tree.py`, was retired 2026-08-01).

This replaced **Bulk edit** (also retired 2026-08-01), which used to set Role/Cluster directly over
live PCB IPC from this tab's slot with no further persistence step — that write was PCB-only and got
silently reverted by KiCad's own "Update PCB from Schematic", since `Role`/`Cluster` actually
originate in the schematic symbol. fieldstool's own Stage button (and the main Components tree's
Clear all/Delete selected) write over the same kind of live IPC today too, but Apply's schematic
diff is what actually persists the change into `.kicad_sch` — the missing step Bulk edit never had.
fieldstool edits `.kicad_sch` directly instead, which survives that resync — see
[fieldstool.md](fieldstool.md) for the full design and why it needs KiCad closed to Apply. Since
2026-09-18 **Stage does not touch the board at all**: it RECORDS into the project's override store
(Т5 of `plan_2026_09_18_field_overrides_store`), which is where the resolver looks first, and it works
with KiCad closed — writing the values ONTO the board is again its own explicit action.

## Files

A file tree (default root: `boards/`, changeable) for picking `.sexp`/JSON config files, plus two
named **roles** other docks read their target file from:

| Role | Consumed by | What goes there |
|---|---|---|
| **Cells** | Extract (writes), Placer/Cells tab (reads) | `extract`'s output goes into this file's `cells:` key. |
| **Extractor** | Extract | The structured root config `extract_profiles:` entries get written into. |

To assign a role: click a file in the tree, then **"Use selected"** on the role's row.

**Both roles can share one file** — both are the same "structured root config" shape
(`extract_profiles:`/`cells:`/`include:` as sibling keys, since `cells_file:`/
`cell_files:` were folded into `include:` on 2026-08-02 — see [docs/config.md](config.md)). A
dedicated file per role is just the default habit, not a requirement enforced anywhere.

## Config tree

A tree mirroring the actual `include:` file graph from a single root config file — pick it via
**Open Root file...**/**Create Project...**/the **Recent project** menu. **Open** picks the config
FILE, and since 2026-09-24 only a `*.sexp` is accepted as a root; **Create Project...** (since
2026-09-24) asks for a NAME and a FOLDER and makes
`<folder>/<name>/<name>.sexp` plus the project's five infrastructure directories, so a project is
created as a directory and opened as a file, exactly as KiCad does; a folder that already holds that
project is refused with a warning rather than overwritten. Every
file node shows its own
sections (Cells/Clone placements/Thermal via arrays/Points/Extract profiles/Clone profiles)
and its own included files, recursively.

Since 2026-09-03 (plan tree_ui_state_persistence) the branches you manually COLLAPSE are remembered:
every refresh (a Save anywhere in the app rebuilds the tree) re-expands everything by default — a new
entry is always visible — and then re-collapses exactly the branches you had collapsed; the same
state survives app restarts (stored as deviations in `gui_state.json`).

The **Chains** category — a nested anchor → chain → pad tree whose clicks drove the spoke/chain
editor pages, the chains-navigation QView and the chains-specific context actions — was REMOVED on
2026-10-11 with the `chains:` section itself (see the short note further down).

Since 2026-08-30 (Entity/Placement split, phase 5.6) each file node also shows a **Trees** category
(navigation-only — editing lives in the Trees dock). Since 2026-10-08 (plan
`plan_2026_10_05_entities_under_cells`) an Entity is **no longer a leaf of a top-level Entities
category**: it is shown as a **child of the cell (`cell_uuid`) or imprint (`imprint_uuid`) it
references**, after that cell's nested placements, sorted by name. The link is matched by UUID,
never by the name in `cell:`/`imprint:`, so a renamed cell keeps its entities. A single click on
such a leaf opens the Config right-QView **Entity page** — a "Справка" tab (Name read-only, Comment
editable, the **Cell COMBOBOX** — picking a cell goes through the one `change_cell_flow` writer; Sheet
/ Cluster read-only) plus a clickable placements list, and the board-touching tabs **Explode**,
**Refs** and **Anchor** (steps 1–4 of plan `plan_2026_10_09_entity_page`). An **orphan** (a cell
nowhere in the graph, or an instance the board does not carry) or an **unsaved** entity opens the page
READ-ONLY: those three tabs are off while the Cell combobox stays usable (step 5, Т5-4). Both the
combobox's list and that read-only rule follow the LAST board snapshot the page is handed — every
push re-judges them, not only the open (Д1), so plugging KiCad in and refreshing revives the tabs
without re-opening the entity; the page itself never reads the board. A
**double click** opens the non-modal "Edit template" dialog (its electrical fields, see the
[Tools](#tools) section).

The file's own **Entities** category survives ONLY for **orphans** — an entity whose target is
nowhere in the graph (a broken file; nothing explains it better, see the paragraph on a cell
without an entity below). The orphan leaf carries a hint naming the missing record plus, when one is
close enough, the loader's own `did you mean ...?` suggestion. Since step 5 the CELL orphan's item is
**Change cell...** — the same ONE item a healthy cell entity carries (part 2: `change_cell_flow`, one
writer shared with the page's Cell combobox) — while an IMPRINT entity keeps **Point to imprint...**;
one item is never two. Either writes `cell`/`cell_uuid` or `imprint`/`imprint_uuid` into the entity's
OWN file, then the entity moves under the target. The menu also offers **Delete entity**.

Since 2026-10-08 (часть 3 of the same plan) the **board actions live only where their address is
visible**. The ENTITY leaf carries them — **Update from selection...**, **Add selected copper...**,
**Subtract selected copper...** and both **(choose layers)** legs, next to Edit cell / Select cell
components / Select cell / Select enclosed copper / Explode — and every item names ITS entity
(`(cell, None, cluster, sheet, entity name)`); the door resolves the name into the entity's own
`refs`/cluster/sheet and hands that address to the action as an ARGUMENT, so nothing reads the
"remembered" instance behind the user's back. The write still lands in the CELL's file (the record
every entity of that cell stands on) and the Log says so («applies to every entity»).

A **cell leaf carries no board item at all** — no "if there is only one entity" exception: a cell
name is not an instance. Its menu keeps Edit cell, Cell anchor, Copy placement from cell…, plus
Rename/Delete, and the entityless cell keeps Create entity. **CellDock is a map editor**: the six
board buttons (Refresh geometry, Add copper, Subtract copper, Select cell components, Select cell,
Explode) are gone with their connection gate — the same workers are driven from the entity leaf and
from the ENTITY page (its Cell combobox and its Explode / Refs / Anchor tabs), where the instance is on
screen. Tools → Config →
"Update cell from selection..." / "Add selected copper..." act on the selected ENTITY leaf; on a cell
leaf they log «pick an entity of cell '...'» and read nothing.

**Select cell components / Select cell and the cell overlay refuse a DUPLICATED refdes** (2026-10-20,
plan `plan_2026_10_15_extract_and_read_paths_cleanup` Ч4): all three address a footprint by its bare
refdes, and `get_footprint(ref)` silently returns the FIRST copy — exactly the ambiguity the apply
pipeline refuses. When an identified refdes stands on the live board more than once, NOTHING is selected
and NO overlay frame is drawn: the Log gets the duplicate guard's own lines (two copies with uuid and
position, which one is not linked to the schematic, and "delete the orphan … or re-annotate"), and the
message is never re-worded as "stale" (the fix is deleting the extra copy, not identifying the instance
again). The rule lives ONCE, in `kicadstamp/refdes_duplicates.duplicate_refusal_lines`, so the reading
doors and the write door can never describe a duplicate differently. An ORPHAN WITHOUT a duplicate keeps
working as before — one footprint is unambiguous.

Right-click any entry for:
- **Rename...** — renames the entry; for Cells/Points, also rewrites every reference to it
  (`cell:`/`anchor_point:`) anywhere in the whole include: graph, not just the file it's declared in.
  `F2` on a leaf does the same (see [docs/hotkeys.md](hotkeys.md)).
- **Delete...** — removes the entry, after backing up the whole file it lived in (timestamped, next
  to the original — a repeated delete never overwrites an earlier backup). For Cells/Points, the
  whole include: graph is scanned for references first; if any are found, the confirmation lists
  them and asks whether to delete those referencing entries too (declining cancels the delete
  entirely rather than leaving a dangling reference).
- **Export.../Export selected...** — select one or more entries (multi-select is enabled just for
  this) and copy them into a separate file via a Save dialog. The originals are left untouched. If
  the target file already has content, you're asked whether to merge the exported entries into it
  or overwrite the whole file. **Under format 3 the export refuses for now** (the Save dialog cannot
  tell it the target profile's root, which the write needs to resolve UUIDs): you get a Log error and
  no file. This returns in a later stage.

Right-click a file node for **Add cell.../Add point.../Add chain.../Add placer.../Add thermal via
pad.../Add included file...**, plus **Remove this file** (soft-disables its `include:` entry,
doesn't delete the file) when it's not the root. Since 2026-08-13 the "Add ..." block is
**section-aware**: right-clicking a category or a leaf shows only THAT section's own Add action
(cells → Add cell, chains → Add chain, ...); Clone profiles and Extract profiles show none (no
dedicated Add form — profiles are a CLI/config-only section since the Extract dock was removed in
Phase F, 2026-09-01); a file header still shows all of them (Denis's decision — otherwise a fresh
file with no sections yet couldn't create its first entity). Since 2026-09-01 the single capture
entry point is the Tools menu's **Extract tree...** (see below): it auto-derives the `cells:` records
from the fully-selected clusters and captures inter-cluster copper as `net_traces:`, so the old
standalone Extract dialog / **New Extract...** entry points are gone.

Since 2026-09-20 a **cells:** or **imprints:** LEAF also carries **Create entity...** — the one action
that gives an ALREADY EXISTING cell or imprint record its `entities:` entry. Before it an Entity
could only be born together with a cell, inside **Extract cluster.../Extract tree...**, so a cell
made by "Convert to cell" had nothing to place it into (a tree node references an Entity, not a
cell). The record is written to the SAME file the source lives in, so the source and its entity
travel between profiles together.

For a **cell** the form offers ONE editable **Instance** combobox spelling the whole `CLUSTER — sheet`
pair (since 2026-10-09, part 3) — two independent fields could spell a pair the board does not carry.
The rows are the board's instances of that cell, filtered by the project's ONE fit rule
(`gui/docks/instance_candidates`): the **free fitting** instances on top; a fitting instance that is
already an entity is shown GREYED and NOT selectable, as "already: <entity>"; a **non-fitting**
instance is not a row at all — it is counted in one grey line under the box ("K other instances lack
roles", reasons in the tooltip). When exactly one free instance fits, it is preselected. The box is
editable: type a pair by hand, and a pair that is not on the board raises a YELLOW "not on the board —
fit not checked" line — a warning, never a refusal. The candidates are read from the snapshot the DOOR
just rebuilt in the worker (the dialog never reads the board on the UI thread); **with KiCad closed
the form still opens** — an Entity is legitimately made without a board — the box stays empty and
editable, and the yellow line says "no board snapshot — fit not checked".

An **imprint** has no Cluster field at all (a `cluster:` on an imprint-based Entity is fatal at load —
the record is a snapshot and already carries literal refs and nets); its Sheet is an editable
dropdown over the project's own sheet names.

The form carries **no QMessageBox** (rule 43): an empty or already-used entity name paints a RED line
inside the dialog and disables OK. The **default name follows the chosen instance** — the Cluster tag
lower-cased, plus the sheet when the same cluster stands on several sheets — until the user edits the
field; once edited it is never overwritten again (an imprint keeps its record's own name).

**Duplicates are never spawned, and the key is a PAIR:** `(cell, cluster)` for a cell, `(imprint,
sheet)` for an imprint. When an Entity for that key already exists it WINS: nothing is created and
the Log line names the one that was found. That is why the check runs AFTER the form — the second
field is known only from it — and why one cell on two clusters, or one imprint on two twin sheets,
are two legitimate Entities. A **blank** second field narrows nothing at all: any Entity on that
source counts as the one already there. Deliberately strict — an untagged second record could not be
told apart from the first afterwards; want a second one, give it a cluster or a sheet. Creating an
Entity is config-only: no board is read (it works with KiCad closed) and no tree node is placed
(placing is a tree-only action).

**A cell without any entity is a second kind of orphan (2026-10-08).** When NOTHING places it
either, it is a **drawing**: shown with a warning mark and, in the context menu, ONLY **Create
entity** and **Delete...**; a single click opens the CELL's MAP (CellDock — it reads no board). The
read-only page is the ENTITY page: an orphan or unsaved entity disables Explode / Refs / Anchor while
the "Справка" tab (with the Cell combobox) stays usable (step 5 of plan `plan_2026_10_09_entity_page`).
A cell that is placed WITHOUT
an entity (a `clone_placements:` record, a nested `CellPlacement`) keeps the today behaviour on
purpose — it is marked "placed by ..." but stays editable. A cell WITH an entity is unmarked and
unchanged.

Clicking a file/category switches the Detail dock to that node's own panel (a Cells leaf → Placer,
...; a plain file click no longer jumps to a Project page since 2026-09-01 — the Project tab moved
into a dialog). Since 2026-08-21 the entity docks no longer ask **which file to write
to** — every new record (ClonePlacement/CoordinatePlacement/ThermalViaArray/Point/Cell/
ExtractProfile/NetTrace) is written to the project's ONE root file (the file shown in the Project
panel), with no file picker in the form. The `include:` graph is still fully supported for READING:
the Config tree and every dock's autocomplete/list show entries from ANY included file. To move a
piece of config into a separate file, use the tree's context-menu **Export...** (see below).

Since 2026-08-15 every dock's file/name combos stay live: a file added/removed via the tree's
"Add included file..."/"Remove this file", an entry renamed/deleted there, OR a brand-new entity
created by an entity dock's own Save (e.g. CellDock's "Add cell..." + Save) is immediately visible
in every other dock's combo — no root reassignment, no GUI restart (a `graph_changed` broadcast,
see plan_2026_08_15_graph_changed_broadcast.md).

## Trees

The **Trees** tab (tabbed with the Config tree, same left group) is a hand-authored editor for the
OPTIONAL `trees:` section of the ROOT config. One tab per tree, each a nested node list
relative to the tree's own anchor. Since 2026-09-03 (plan plan_2026_09_03_trees_menu_tools.md) the
dock has NO whole-tree action toolbar — every whole-tree action lives in the top-level menu
**Tools → Trees**: **Extract tree…** (a new tree from the board selection), **Create tree…** (an empty
manual tree — the old dock "Add tree…"), **Rename tree…** / **Delete tree…** (the whole-tree
counterpart of a node's "Delete node", confirmed with Yes/No — No by default), a **Copper ▸** submenu,
**Redraw selected** / **Redraw whole tree**, and **Instances…** (Denis, 13.10,
plan_2026_10_13_trees_menus_cleanup: **Extract cluster…** moved to Tools → Config, while **Anchor
position**, **Full redraw (all trees and modules)…** and **Instantiate from Cell…** were removed). The
dock keeps the tabs, the checkbox subtree selection and the read-only status row (unsaved-changes ●).
Structural editing happens through each node's
context menu (Add child / Add sibling / Reread current position / Edit node… / **Delete node** /
Rename… / Move to…); **Delete node** acts on the WHOLE selection — the item reads **Delete N nodes**
when several rows are selected, and the **Delete** key does the same from the tree (see "Deleting
several nodes" below); **Reread current position** re-resolves the node against the LIVE board and
rewrites its
`xy`/rotation in place, with no confirmation (not saving is the undo) — since 2026-09-12 that read runs
on a worker (the status bar names it, the window stays responsive) and it is refused rather than
interleaved while another owner holds the one shared kipy socket. Its REFUSAL is a Log line, not a modal
(2026-10-20, the same Ч2): the node keeps every number it had, and the Log shows the reason itself — the
fatal box and the footer line never reach it (that is `strip_fatal_block`'s own rule, and in the GUI
there is nothing to "run again"). The tree ROOT row's context menu is
the FULL tree menu (2026-10-13, plan_2026_10_13_trees_menus_cleanup Ч2): **Add node**, **Set anchor…**
(a shortcut that selects that root row), then **Redraw selected** / **Redraw whole tree** / **Reread
inter-node copper**, then **Instances…** / **Rename tree…** / **Delete tree…**. Every item acts on THIS
tree — the one whose root was clicked — not on "the active tab": the whole-tree items run through the
SAME DockHub delegates the Tools → Trees menu uses (one implementation, one busy-guard — a socket-
holding run greys both menus), and **Instances…** opens the dialog with THIS tree preselected as its
template. Delete works for an UNSAVED tree too (the deletion is staged until Save). Since 2026-09-04
(plan plan_2026_09_04_trees_dock_master_detail.md) every real-tree tab
is a **master-detail** splitter: the node list on the LEFT, ONE form panel on the RIGHT. **UPDATED
2026-09-11 (plan_2026_09_11_trees_dock_single_panel.md):** that panel used to be a FIXED two-tab widget
(**Anchor** / **Node**); the tab strip is gone because it read as "this node's anchor". The panel now
FOLLOWS THE SELECTION: select the tree's ROOT row (its anchor — now SELECTABLE) or clear the selection
to edit the tree ANCHOR; select a REAL node (any kind, `mount` included) to edit that node. A single
click loads an editor, the panel's rows are **Apply** / **Redraw** (no OK/Cancel — it stays open).
Editing a generated INSTANCE tree shows the same read-only notice as its context menu instead of an
editor. **UPDATED 2026-10-14 (plan_2026_10_14_tree_group_move_and_mount_rebase Ч1 п.1):** the node list
is a MULTI-select tree — Ctrl/Shift select several rows, the same `ExtendedSelection` the Config tree
turned on for its Export. A GROUP of selected REAL nodes has no editor by construction: the panel shows
**"{n} nodes selected"** (no form, no **Apply** row, so a group cannot be written by accident) and the
status row shows the same count. Every entry that means ONE node collapses the group onto its own row —
double-click, **Edit node…**, **Set anchor…**, and the "whose copper is this?" highlight — and a
right-click OUTSIDE the current selection replaces it with the clicked row (the standard tree
behaviour, which keeps a single right-click on one row behaving exactly as it did before); a
right-click INSIDE it keeps the group on purpose, because that is how group actions (see the group
"Move to…" below) are reached from any row of the group.

**Move to… on a GROUP** (2026-10-14, same plan, Ч1 п.2–п.8): with two or more
nodes selected, ONE parent picker runs for the whole group, inside the same tree,
and every node's stored `xy`/`polar`/`rotation` is re-expressed so that it does NOT
move on the board — by the recalculation when that is possible, and, when it is not
(typically the OLD base is gone from the board, which is why the node is being
moved at all), by READING the node's current place off the board relative to the
new parent; the Log names the source, because the board and the config may
disagree. If one node can be neither recalculated nor read, NOTHING moves: one Log
line names the nodes and the reason (no dialog — refusals are Log lines here). A
copper node in the selection cannot ride with the group (its copper is offset from
its own anchor pad) and is named in the Log. The moved nodes keep their mutual
document order under the new parent, and the whole group is ONE structural change
(one rebuild, one "modified" mark). A single selected node keeps the original flow
and its own question ("re-hang WITHOUT recalculating?"), which is now asked only
after the board read has failed too.

**Dragging a selection onto a node** (2026-10-14, same plan, Ч3): drag the selected rows and drop them
ON another node — that is the same group "Move to…" with the parent chosen by the drop, and nothing is
offered that the picker would not offer (the same candidate rules, one implementation). Only a drop ON a
row and on the empty space below the rows count; the empty space means "(top level)". A drop BETWEEN rows
would mean "reorder", which is what "Move up / Move down" is for, so it is not accepted. An impossible
target (the node itself, its own subtree, a copper row, a mount that would pin the tree's `pivot-ref`) is
refused by the cursor, and the Log stays empty; a drop that cannot hold the group still says so in the Log
and changes nothing. A drag does not even start for a copper row or an empty selection. **A dropped node
is never asked anything** — the "re-hang WITHOUT recalculating?" question belongs to the "Move to…" menu
entry only, because a modal question in the middle of a drag is the wrong gesture. Qt never moves the rows
itself: the widget is rebuilt from the model, so the view can never disagree with the config.

**Change anchor from selection… on a mount node** (2026-10-14, same plan, Ч2): the context menu of a
mount node offers one new action, and it is the reason the group move above exists — a mount's point of
reference can be re-seated on ANOTHER support without deleting the node. Select on the board EXACTLY
one footprint or exactly one pad (the anchor is taken as role + cluster + sheet, plus the pad when a pad
was picked; the root sheet is addressed as "/"), then choose what happens to the group hanging under the
node. **Group stays in place** keeps the mount's absolute BOARD pose — position AND angle: the stored
numbers are re-expressed through the new support's frame, so a support standing at another angle really
does change them, while the group does not turn. **Group moves to the new anchor** is a move WITHOUT a
turn: the stored offset keeps meaning the same board vector from the anchor, so the group travels with
the support by its displacement. When the OLD support is gone from the board — the case the action is
for — "stays in place" has nothing to hold the group with, so the row is not offered at all: the
mount's numbers stay as they are, its axes become the new support's (the Log says so, because the
numbers do not show it) and every DIRECT child is re-read off the board against the node's new pose (a
child-mount is skipped — its frame is its own anchor). One child the board cannot answer for removes
the row as well, with the reason in the Log, and a child whose read failed halfway is never written: a
partly re-read group does not exist. Ambiguity and cycles are the LOADER's own verdicts, named in the
Log by the same resolver that would refuse the config at the next load. Nothing is written to the
board: the config is marked modified, the form shows the new anchor, and Redraw is what reaches the
board.

The anchor editor covers all six anchor modes:
**Origin (board 0,0)**, **Config record** (a name
from the config, resolved at Save; a **Kind** filter narrows the ref list to one section —
Entity/Coordinate/Point/Clone/All — a picker aid only, the anchor grammar has no kind),
**External refdes** (a live-board component outside the config), **Self (component this tree places)**
(RENAMED 2026-09-11 from the old "Auto (derive from Entity's own cell)", same combo index — plan
tree_self_anchor, task Д.7: an optional **Node** = one of this tree's `kind "placement"` nodes (else the
single top-level one), plus an optional **Pad**; the base is read LIVE from that component),
**Role** (role + optional sheet/cluster/pad) and **Point** (a `points:` entry name). The external
choice is stored with an explicit `external` marker so it is NEVER resolved against a config record
name: a refdes that happens to match a config record (e.g. a stale `coordinate_placement` named
`"fpga"`) cannot hijack the anchor (2026-08-28). Because a ref anchor pointing at the tree's OWN root
Entity can never resolve (a guaranteed self-reference), the Config-record list excludes that Entity
whenever the tree already roots it with its single top-level `kind="placement"` node (2026-08-31) —
and if that exclusion empties the Entity section, a hint points to the Self mode instead of a bare
empty combo. Save also guards the paths the dialog cannot see (an anchor set while the tree was still
empty and the root node added/edited in afterwards, or a hand-edited `.sexp`): the same self-reference
is silently switched to a Self anchor with a status-bar/log notice. Editing an existing anchor is
free: the anchor form always pre-fills the current anchor's mode and fields (only **Create tree…**
still asks for an anchor in a modal — a not-yet-created tree has no tab yet), so a small
tweak (e.g. changing a role anchor's sheet) doesn't rebuild the anchor from scratch. Node
offsets are typed by hand or read from the live board via **Read current position** in the
Add/Edit-node dialog — a passive live-board read that never validates the whole tree's FORK-1
invariant, so an unrelated existing node with a conflicting inline anchor does not block it. An Entity
parent (a `kind="placement"` node) resolves its live position/rotation from the tree that places it —
the same recursive anchor-base + node-path composition the Apply-time materializer uses — so the
offset preview works for a resolvable Entity parent too. An Entity that no tree places (yet) falls
back to its own cell's single zero-offset (local 0,0) component's role (the same derivation as the
self-anchor), so "Read current position" for e.g. fpga_flash works even BEFORE the node that places
it is saved; only an Entity with NEITHER a placement node NOR a readable zero-offset component (or
one placed twice / in a cycle) warns with the materializer's own fatal text (2026-08-31).

**Read current position** is offered for every positioned kind, including **kind = component**
(2026-09-19, plan_2026_09_18_component_node_redraw_and_read_position.md Часть B): such a node's ref
is a LOCAL NAME and the component it places is named by its own nested `(anchor ...)` ADDRESS, so the
read resolves that address through the SAME resolver the Apply-time materializer uses
(`component_address.resolve_component_footprint`) — never by probing the config for a record whose
name is a node name. The node keeps its ordinary parent frame as its base (unlike a mount node, whose
base IS its own anchor), a missing address warns with the picker's own message, and a mirrored live
component is refused (the trees layer stores no mirror). The node context menu's **Reread current
position** works on a component node the same way, taking the address from the node itself. Nothing
reaches the disk until **Save**, which replaces the whole root `trees:` section through the single
config_writer chokepoint (a fresh `.bak` is made first); linking/validation runs at Save via
`kicadstamp.link_trees`.

**UPDATE 2026-11-09 (plan `plan_2026_11_09_node_redraw_from_live_parent.md`):** a node's **Redraw**
now places it against its parent **read LIVE from the board** — the inverse of **Read current
position**: the base comes from the shared resolver (`gui/docks/trees_base_pose.py`,
`redraw_target`), the node's stored `xy`/`rotation` are carried into the board frame with the one
frame pair (`local_offset_to_board_mm` / `local_rotation_to_board_deg`), and the result travels into
the same `ApplyPipeline(only=[ref])` as a `PositionOverride`. Read followed by Redraw therefore no
longer moves the part, and neither the Grid Origin nor the tree anchor can reach a CHILD node (live
HP-Power: `conn_out_sw_a` read 69.994, 8.014 and Redraw used to lay it out from the tree, putting
the pads below the board). A parent that cannot be read (missing, non-rigid, **mirrored**) is a
REFUSAL: one Log line naming the node and the parent, the pipeline is never built, and there is NO
fallback to the tree layout — that fallback *was* the defect. Two refusals live in the dock, because
only it knows the trees: a node in no loaded tree, and the TOP node of a tree a `module` node embeds
(that one is placed through its module, `place it through that module, not from this tab`; today such
a Redraw would park IC1 in the corner of the board). A mount parent still contributes its POINT and
a `module` node still activates its content.

On a tree a **module PLACES**, every tree-level door that used to lay it out from its own anchor (the
Grid Origin) now REFUSES with that same sentence: a single node's Redraw refuses the tree's TOP node,
and **Redraw whole tree** / **Redraw selected** refuse the whole run on such a tab. The measurement
that made the selection a refusal too: a `placement` parent's frame comes from the TREE
(`resolve_entity_live_position`), so on the live board even a CHILD-ONLY selection re-projects onto
the Grid Origin — `conn_out_sw_a` alone moved (−32.000, +35.000) mm, exactly like the top node
(−32.006, +35.514). A tree nobody embeds (`main`) still redraws exactly as before, and the anchor
form's Apply now says "the whole-tree redraw was refused (see the Log)" instead of claiming it
started.

**UPDATE 2026-11-10 (§4 of the same plan):** the FOURTH door is closed, and the two forms now say what
actually happened. A node whose Redraw is a **curated subtree** run (`mount` / `copper` / `point` /
`external` WITH children) was still reaching that worker from a module-placed tree's tab — on the
live `switch_a` every child of such a node drifted by the module's (−32.000, +35.000) mm (8 such
nodes in that tree alone). It is now REFUSED with the same sentence; a node with NO children still
starts nothing and says nothing (there is no position on the board for its edit to move). The
refusal is HANDLED rather than ignored: `gui/docks/trees_accept.py` `redraw_node` answers "was a
worker started?" (True/False), and both forms read that answer — a refused redraw says "the node's
redraw was refused (see the Log)" instead of the old unconditional "Redraw started". The refusal
sentence names the NODE, the module and the owning tree, and the reverse scan
(`gui/docks/trees_embedding.py`) walks the WHOLE owner tree at any depth and EVERY tree in the list,
so a module nested under another node — or an owner that is not the first tree — is found too.

**UPDATE 2026-10-13 (plan `plan_2026_10_13_single_slot_rotation.md`):** the read — and the re-read
frame behind "Refresh geometry from selection" — derives a cell's rotation by FITTING the stored offsets
against the live deltas of every matched role; a cell with fewer than TWO usable slots had no pair at
all, so the frame fell back to 0° SILENTLY (Denis: "угол поворота детали не считывается
(conn_lcd_mcu), 270° пришлось прописать руками"). Such a cell now recovers the rotation from its ONE
component's live angle through the SAME inverse of the placement formula the Redraw uses
(`cell_frame.single_slot_rotation` → `clone_geometry.clone_rotation_from_component`), with the side from
the layer rule — so Redraw → Read current position gives the node's own rotation back (the project's
(-180, 180] convention, so a 270° instance reads as -90°). When the angle cannot be taken (no live
footprint, or the board side is unknown) the frame keeps 0° and the Log SAYS so. Two or more parts keep
the fit unchanged.

**UPDATE 2026-11-20 (plan `plan_2026_11_19_mirrored_reread_copper_layer`): the copper LAYER follows the
geometry into the cell's frame.** A re-read of a MIRRORED instance un-mirrors the offsets and the angles
into the cell's own frame (`CellFrame.point_to_cell` / `angle_to_cell`) but compared the live copper
layer with the record's AS THEY ARE — so on HP-Channel-v099 the three F.Cu records of `spoke_pwr` looked
"missing" (and were deleted) while the live B.Cu tracks looked "new" (and were imported with
`layer B.Cu`). The side now travels the same way the geometry does — `CellFrame.layer_to_cell` (one
rule, `utils.layers.mirror_layer`, an inner layer unchanged) — and all three readers use it: the copper
matcher's grouping key, the imported track record and the new component record. A mirrored instance is
therefore read exactly like an unmirrored one: the same records pair, nothing is deleted, nothing is
imported, and a track on the cell's own side carries no `layer` at all.

**UPDATE 2026-10-08 (plan `plan_2026_10_08_tree_node_ref_apply.md`, «Решение по п.3»):** a node's
**Apply** checks, BEFORE touching anything, everything the next config LOAD (and the writer stamp)
would refuse, and refuses with the LOADER's own text in the Log plus a red line under the form —
never a modal, and the node keeps its ref:

* the node's `ref_uuid` must be the uuid of the record its **new** `ref` names (resolved in the
  cfg the dock already holds, so a record created in this very session resolves too); a ref naming
  NO record of its section refuses the Apply — under format 3 the writer stamp would otherwise roll
  the old name back on the very write, and the edit would be silently undone;
* a kind that references no record at all (`mount` / `module` / `copper` / `component`, `external`,
  an unset kind) CLEARS the uuid instead: the loader fatals on a `ref_uuid` beside a local kind, so
  leaving a stale one would write an unreadable config;
* the WHOLE forest is run through the loader's OWN rules (`trees.tree_from_dict`) with ONE shared
  "already has a node" set, so a ref another tree already carries is refused too — the ref combo
  offers free-typed text, so its "(used)" hints are a hint, not a guard;
* a Ref edit moves the tree's **pivot-ref** and **(self) anchor** with the renamed node (one INFO
  line in the Log): they name a NODE of the tree, and refusing there would punish an ordinary
  rename.

The node's row is re-keyed and repainted in place in the same Apply, so the tree text follows
immediately instead of after a GUI restart, and the form's own "already used" set is refreshed (the
edit just freed one ref and took another).

**UPDATE 2026-09-11 (plan_2026_09_11_tree_settings_form):** the root row's form is now the TREE
SETTINGS form — the anchor editor PLUS a **Tree settings** group carrying the tree's own inner point
(the "suspension point") and its own angle. The suspension point is a 3-way choice: **Tree origin
(0,0)** (the default), a **Coordinate (xy/polar)** in the tree's own frame, or a **Node of this
tree** (`pivot-ref`). The node list offers ONLY nodes that follow the tree — never `mount`,
`module`, `external`, or a node hanging under a mount node — so it can be legitimately EMPTY (every
positioned node pinned to a live component, as in `ch0_dac_buf`); the form then says so in place
and points at the coordinate, which stays fully usable. Coordinate and node are mutually exclusive.
Like a node's offset, the settings are shown in the PCB Editor frame (design §3.9): the **Angle
(board deg)** field is the ABSOLUTE plate angle (anchor angle + the stored dovоrот) and the
coordinate is a board-frame millimetre vector, while the config keeps only the dovоrот and the
tree-frame coordinate. Changing the angle re-expresses the coordinate DISPLAY without touching the
stored value, and typing a coordinate converts it with the angle in force at that moment (no cached
base — the `9887468` class of bug). When the anchor does not resolve live the settings fields are
disabled with a reason and Apply writes nothing. The node serving as the handle is marked in the
tree list with a blue accent and a `(handle)` tag (never a second column), and the mark follows the
`pivot-ref` when it changes.

**UPDATE 2026-09-11 (Б3.1, plan_2026_09_11_external_point_materialization):** the anchor block also
carries the anchor's OWN **Shift X/Y** — stored in LOCAL mm of the base and shown in the PCB Editor frame
(board mm), converted at the ANCHOR's angle (the shift lives in the base frame, before the tree's
dovоrот; never a cached angle), and disabled with a reason when the anchor does not resolve. A
`(point ...)` anchor now APPLIES, not only reads; at a point/origin anchor the tree's own angle is the
sole source of content rotation.

**UPDATE 2026-09-12 (plan_2026_09_12_tree_point_markers, З):** the tree-settings form carries ONE
**Show tree markers / Hide tree markers** toggle. Pressed, it draws two circles on the board overlay
(the layer/colour from Settings → Board overlay) for the tree SELECTED right now: the **anchor** (where
the tree hangs — the point it is moved and rotated by) and the **base** (the origin of the tree's own
local frame, from which every node's `xy` is measured and which used to be invisible). The vector
between the two circles IS the rotated suspension point made visible, which is how a `pivot-xy` number
can finally be checked against the board. With a zero suspension point at a zero angle the two positions
coincide and only the anchor circle is drawn. Both positions are LIVE reads, so the whole operation runs
on a worker, and the button's label is read from the overlay owner's key map (not from a widget flag that
could drift). The circles belong to ONE tree at a time — switching to another tree (or renaming/deleting
it, or loading a different root config) takes the previous tree's circles down. No board, or an anchor
that does not resolve, is one line in the Log and nothing else — never a dialog; circles are pure
visualisation and are never written to the config. The suspension point itself has NO separate circle: by
construction it always lands exactly on the anchor (`resolve_module_effective_base` inverts the pivot onto
the marker), so a second circle there would sit on top of the anchor.

**UPDATE 2026-11-16 (plan_2026_11_16_tree_anchor_read_current_position):** the anchor block's **Shift
X/Y** row carries a **Read current position** button — the SAME label the node form's read uses. It
measures where the tree's top-level nodes really stand and corrects the shift, so that after the read a
**Redraw moves nothing**: this is the cure for a board whose Grid Origin was moved AFTER the tree was
laid out (the anchor then resolves to the new Origin while the routed content still stands where the old
one put it). Only the shift changes — node `xy`s, the anchor's point and the tree's angle are never
touched, the answer lands in the form's own fields (buffer only: Apply/Save stay the user's actions) and
NOTHING is written to the board. The arithmetic: lay the tree out from the CURRENT anchor (the predicted
poses), read the LIVE pose of every top-level `placement`/`component` node on ONE snapshot, and take
Δ = live − predicted; if every Δ agrees within 0.005 mm, the new shift is the old one plus Δ converted at
the ANCHOR's angle (the shift is stored in the config frame). Refusals are ONE Log line with the fields
untouched: the deltas disagree (each ref with its `(dx, dy)` in mm, ordered by distance from the first —
no majority vote, because which node was moved by hand is the user's call), a node was turned by more than
0.01° (its ref and angle — a shift cannot express a rotation), nothing voted, the tree is placed by a
module (the existing `refuse_embedded_tree` says which one, in which parent), no live connection or the
socket is busy. **Children, `mount`, `module`, `copper`, `point` and `external` nodes never vote**: a child
is relative to its parent, a mount's base is a LIVE role, and the rest place no record of their own. A
self (live) anchor disables the button with the reason in its tooltip, since it already follows the board.
The read is synchronous — one snapshot and one live pose per voting node, like a node read — and the
arithmetic lives in `kicadstamp/tree_anchor_read.py` (Qt-free), the wiring in
`gui/docks/trees_anchor_read.py`.

**UPDATE 2026-11-16, §1 of the same plan (the first acceptance's two holes):** a top-level **`module`
node now votes by its CONTENTS** — the top-level `placement`/`component` nodes of the tree it
references, recursively through nested modules, each labelled `module/ref` (`fpga/fpga_fpga`). That is
what the first version got wrong: on a `main` of `mh` plus three modules it measured `mh` alone, where
Δ = 0, and would have answered "the shift is unchanged" while the next Redraw dragged all three modules
2.99 mm along with the routing. Two refusals came with it: a `module` node whose ref names NO tree of the
config (its content cannot be measured, so silence would be a lie) and two voting nodes with the SAME ref
(a `component` node's ref is a LOCAL name, so an embedded tree may reuse its host's and the layout's pose
map — keyed by ref — could not tell them apart). The live pose is now read **ABSOLUTELY**
(`trees_base_pose.child_live_pose`, the same reader the offset read subtracts a base from) and the angle
is compared absolute against absolute with `relative_rotation_deg`, i.e. modulo 360: a part standing at
180°/270°, or a turned ANCHOR, no longer refuses falsely. The tree's own anchor is still resolved — for
its ANGLE only, which is the frame the shift is stored in; **no embedded tree's anchor is resolved** (the
layout does not use it, it may not resolve, and it must not affect the answer). Finally, the read has ONE
kind of answer: a tree placed by a module gets the button DISABLED with the module and the owner in its
tooltip, and if the read is reached anyway it logs its OWN line ("Read current position: tree 'power' is
placed by module 'power' in tree 'main' — its own anchor is not used; read on 'main'"), never the
Redraw wording, and never the `(None, None)` pair that crashed the slot on 16.11 18:13.

**UPDATE 2026-11-16 (plan_2026_11_16_reread_forest_from_board, commit 1):** **Tools → Trees → Reread
positions from board…** reads the WHOLE forest from the live board ONCE and then shows a table of what
that read would rewrite — the manual repair for a routed board whose Grid Origin was moved after the
trees were laid out (which is what tore hand routing apart on 16.11: a Redraw of one module moved four
cells by 3.08 mm). The read is ONE pass in a worker under `start_long_op`; the table is built from that
pass and nothing else, so the switch at its top — **Origin moved — absorb in anchors** / **Blocks moved
by hand — keep anchors** — and each tree's **anchor follows** box re-decide the SAME read and cannot see
two different boards. What the table shows: one row per tree ANCHOR (was → now, with the vote count), one
per node that will be written (in the node's OWN shape — a Polar node stays «r ∠ φ», a turned node
carries its angle), one per embedded tree whose own anchor is synced to its module, and one per SKIP with
its reason. Apply writes the CONFIG BUFFER only — an anchor's `shift_xy`, a node's `xy`/`polar`/`rotation`
— and marks it dirty; Save is still the user's own action, the board is never touched, and Cancel writes
NOTHING at all.

How the read decides: each standalone tree is laid out once from its own anchor (`module_bases` comes out
of that same walk, so a module's frame is what Redraw uses by construction); every voting node is read
absolutely with `child_live_pose` and the biggest group of equally shifted voters gives the tree's new
ANCHOR shift — ties leave the anchor alone and read each node (the anchor Read's own no-majority rule);
other voters are then read against the base with the NEW shift. **The module rule:** when ALL top-level
content of a module moved together, the MODULE's `xy` takes `content − anchor` and the content's `xy`s are
not written at all; when it moved every which way, the module's `xy` stays and each content node is
written. An embedded tree is synced to the marker of its module AFTER the owner's new shift and the
module's own move — in that order, or the tree lands on the module's previous place. `_kept_trees` (the
per-tree boxes) is not the field-override store; the name is deliberate. Nodes that did not move
(Δ < 0.005 mm and < 0.01°) are not rewritten, so a still board produces no rows at all and Apply is off.

**PARITY CAVEAT:** a top node is read from the RAW anchor (its angle, no pivot, no tree angle) while the
layout measures from the EFFECTIVE base; on a tree with its own `rotation` or a pivot the two diverge by
the numbers measured in `done_2026_11_16_tree_anchor_read_s1.md`, and reconciling them is a separate task.
The arithmetic is `kicadstamp/forest_reread.py` (Qt-free, celled without a board), the read and the plan
`gui/docks/trees_reread_board.py`, the table `gui/docks/trees_reread_dialog.py`, and the menu entry
`gui/docks/trees_menu_actions.py` (built there because `gui/main_window.py` sits at its Rule-45 ceiling).

**UPDATE 2026-11-17 (acceptance of `622e47bc`, Ф1–Ф5):** who ABSORBS a moved base follows the READER,
not the nesting. A CHILD is measured from its live parent and a `mount` from its own live role, so
neither absorbs the tree anchor's shift or a module's move — before this every child of a module's
content received a false row of ≈ +3 mm (85 nodes in the live STM32 profile, i.e. exactly the routing
the flow exists to protect). A MOUNT is now read through `_live_offset` with its own anchor at ANY
level, never against a module's frame. A MODULE nested under a node or inside another module's content
has its marker on a live parent, so its content is a SKIP with the reason («nested module …», the
«moved together» rule is written for top modules only), and a tree placed by TWO module nodes is not
walked twice — one skip, one module row. The whole forest is read against ONE connection snapshot
(`_connection_snapshot`, the same identity half a form's `_live_snapshot` hands to the anchor read), so
a role or parent resolve never walks the board a second time. Apply writes six-decimal numbers with
`-0.0` folded into `0.0`, and keeps a node's STORED angle when the live one equals it modulo 360 — a
node that was only MOVED is not rewritten as `180 → −180`, and the profile collects no float tails
(`-1.5031179999999997`, Ф6 of the same acceptance).

**UPDATE 2026-11-17 (commit 2 of the same plan, after К2-Ф7/Ф8/Ф9):** every GUI **Redraw** — a node,
«Redraw selected», «Redraw whole tree», a module — WRITES TO THE LOG what it is about to do: which
parts move more than **0.1 mm** or turn more than **1°**, the biggest move first, the first five refs
by name (`U1 3.080 mm`, `C1 0.000 mm 180°` — both numbers whenever both are worth naming) and, only when
something really moves, a second line saying how many copper records the run re-creates. One line (plus
that one) per run, `logger.warning`. **There is no window and no
refusal**: Denis, 17.11 — «таких предупреждений нигде, кроме как в логе быть не должно. Они жутко
тормозят работу!» — so a Redraw never stops because of a drift, and no door branches on the answer.

The numbers come from the two reads a Redraw already uses — `layout_tree_from_anchor` for where the
part will go and `child_live_pose` for where it stands — so there is no second planner. A **`module`
marker is expanded to the content it activates** (`expand_modules`), and the node index is the WHOLE
FOREST, not the door's own tree: the content of an embedded tree is not in the owner's node list, which
is exactly the 16.11 case. A part the layout does not place (a mount, a copper record) is not named, a
busy shared socket skips the measurement, and the CLI is untouched (`--dry-run` is its own preview).
One implementation, four doors: `gui/docks/redraw_drift.py` `log_redraw_drift`.

**UPDATE 2026-09-16 (plan_2026_09_16_copper_pseudo_node):** every copper node (`kind "net_trace"`) of a
tree is now drawn under ONE **"Copper (n)"** pseudo-row — the LAST row under the tree's anchor. It is a
VIEW, not data: the row holds no `TreeNode`, it is not a node for any other part of the dock, its text is
`Copper ({count})` and it is written nowhere; the copper nodes keep their own place in the file (nothing
is moved or normalized, on load or on save) and their rows are gathered by it from wherever they lie
(root, a legacy `kind "copper"` container, deeper). The row exists only when the tree HAS copper, it
starts COLLAPSED, and its expanded/collapsed state is remembered per tree under its own key (next to the
anchor's). Marking its checkbox marks every copper row, so **Redraw selected** takes exactly those
records — the pseudo-row itself is never collected. Selecting it leaves the right-hand panel EMPTY, it
has NO context menu at all and double-clicking it does nothing. A legacy `kind "copper"` container row is
not drawn any more (its children are gathered like any other copper), and **Reread inter-node copper** no
longer creates a container: fresh copper goes into an EXISTING one when the tree has it, else into the
tree root. A copper node's own context menu is down to the three things it can act on — **Select copper
on board** / **Redraw** / **Delete node**: it has no coordinates (its geometry lives in the record), no
own name and no children, and its place IN THE FILE is no longer visible, so the structural actions would
act on something the user cannot see.

**UPDATE 2026-11-10 (plan_2026_11_10_extra_copper_by_selection):** the fold tells the two OWNERS of copper
apart. A record the extra-copper door wrote (`category: extra`, see `docs/config.md`) is drawn under its own
**"Extra copper (n)"** row, right below **"Copper (n)"** — same rules for both rows: a VIEW-only marker, no
`TreeNode`, checkable (marking it marks every row of its group, so **Redraw selected** takes exactly those
records), collapsed by default under the same remembered key, no context menu of its own, and each node's own
menu is the copper menu. A tree with no extra records still shows ONE row, exactly as before.

**Deleting several nodes** (2026-10-22, plan `plan_2026_10_22_trees_group_delete_and_no_apply`): the
node menu's **Delete node** item and the **Delete** key both delete the WHOLE selection — with several
rows selected the item reads **Delete N nodes**. Only the subtree ROOTS of the selection are removed: a
selected child of a selected parent rides with its ancestor instead of being "deleted twice". A copper
node (`kind net_trace`) leaves together with its `net_traces:` record — but only when no node of any
tree in the dock still references that record: a record somebody else still uses is KEPT and named in
the Log. The record is removed from the file that OWNS it (an included file included). Deleting a
legacy `kind "copper"` container takes its copper children AND their records with it. The BOARD is
never touched — removing copper from the board is a separate command. There is no confirmation
dialog (not saving is the undo): one Log line names the deleted nodes and the records that went with
them, and a refusal (a generated instance, the "Copper" pseudo-row alone) is a Log/status line, never
a modal. A generated `tree_instances` tree stays read-only. The Delete key is a FILTER on the tree
widget, so pressing it inside a node form's field still deletes a character.

Since 2026-09-03 the node editor is a TWO-TAB form — shown in the
master-detail panel for a selected node, and inside the modal Add dialog while no node exists
yet: **General**
(everything above — Kind/Ref/Offset/Pivot/Rotation/Read current position/Name/Group) and a **Position**
tab. **UPDATE 2026-09-11 (plan_2026_09_11_tree_mount_nodes):** the Position tab used to offer a
per-node `own_anchor` ("Relative to component") — that grammar was REMOVED, because a node's base is now
ALWAYS its parent (one rule, no exceptions), which is what makes the drawn tree and the computed tree
agree. The shared `AnchorOriginWidget` picker in that tab now belongs to a **kind "mount"** node only and
is HIDDEN for every other kind: a mount node is a POINT OF REFERENCE — it places nothing itself, carries
the role anchor (**Role**, optionally narrowed by **Sheet**/**Cluster**, shifted onto a specific
**Pad**) and its children are laid from that live component's position/rotation. Pick **Kind = mount** in
the Add/Edit form to create one, or run the `convert-trees` CLI command on a config still written in the
old `own_anchor` grammar (see `docs/commands.md`). A mount node's base is live-only: with no KiCad
connection the offset/rotation fields are disabled and the raw values are shown, and a mount node WITHOUT
a Role is refused on save. Since 2026-09-10 (plan marker_frame_and_sheets J.3) the node editor's **Sheet**
combo is fed from the PROJECT's sheet map (`RuntimeContext.sheet_names`, built from the schematics),
like the anchor dialog's own Sheet field always was — NOT from the ~2s board snapshot, whose
`Selected.sheet` was empty for every footprint (measured live: 325 footprints, 72 roles, 34 clusters,
0 sheet names), which left this combo permanently blank. **Read current position** diffs against the
node's parent — the one base — and is hidden for a mount node (whose position IS its anchor).

Since 2026-09-11 (plan tree_node_live_read_and_board_frame) the editor and the STORED data speak
deliberately different frames. The **Offset** row (labeled *Offset (board frame)*) and the
**Rotation** field show BOARD-frame values — x right, y down, rotation as the ABSOLUTE board angle —
so the user never has to rotate axes in their head because the node's base (a parent node, the tree
anchor, or a "Relative to component" anchor) happens to be turned. The CONFIG keeps storing them in
the BASE's LOCAL frame (a local offset and a rotation relative to the base — see `docs/config.md`,
`trees:`), which is what makes one tree reusable by channels whose copies are rotated differently. The
conversion runs in exactly TWO places — when the form loads and when it saves — is bit-exact at
multiples of 90° (opening and closing a node never moves the config), and in Polar mode touches only
the angle (the radius is unchanged). The **Pivot (embedded tree's own frame)** row is deliberately NOT
converted: a module's pivot lives in the EMBEDDED tree's own frame, not the board frame (the label says
so). With no live connection — or a base that cannot be resolved — the form falls back to the RAW
stored values and DISABLES the offset/rotation fields with a one-line explanation, so an offline
rename + Save cannot corrupt a node. **Read current position** now reads a `kind="placement"` node from
the LIVE CLUSTER of its Entity's cell (the same reader the board overlay uses), never from the tree
node that places it — a cluster moved by hand in KiCad is read where it actually stands; a MIRRORED
instance is refused with an explicit warning (the trees layer has no mirror storage) and writes nothing.

**UPDATE 2026-09-12 (plan_2026_09_12_node_form_mount_parent_base):** a node whose PARENT is a mount node
now resolves its base through the SAME mount seam every layout walk uses (`mount_node_base`, fed the tree's
own `tree_layout_base`) instead of looking the mount's local name up as a config record — its offset and
rotation fields are editable and shown in the mount's frame again (before this fix EVERY child of every
mount node reported "No live board connection", with KiCad plainly connected). Two consequences worth
knowing: the **Position** tab is now shown ONLY for a `kind "mount"` node (that tab holds nothing else, so
an ordinary node no longer gets an empty tab at all), and a DISABLED offset/rotation now names the real
cause — the role/ref that did not resolve, also written to the Log — instead of always blaming the
connection. "No live board connection" is shown only when there really is no board.

**UPDATE 2026-10-14 (plan_2026_10_14_tree_group_move_and_mount_rebase, the mount-parent-base доделка):**
the frame a mount node's CHILDREN are measured in is the node's **POINT** — its anchor's pose composed with
the node's own `xy`/`rotation` — because that is the frame the redraw itself lays them from
(`mount_node_poses`: the ONE place a mount node's two frames are answered from one board read). **Read
current position**, the board-frame value the form shows and both **Move to…** entries used to measure
against the bare ANCHOR instead, so a child of a mount with a non-zero offset or rotation was written in one
frame and redrawn in the other (Denis's `avdd_18`: pad 18 of AD_DAC, turned 45°). Only what the dock READS
AND WRITES changed — the redraw was always right, so no saved config has to be converted. The mount node's
OWN numbers keep their anchor frame, and **Change anchor from selection…** asks both frames from that same
read; its Log line now prints the RESULTING axes — the new anchor's angle plus the node's own `rotation`,
not the bare base angle.

**UPDATE 2026-09-16 (plan_2026_09_16_mount_point_marker):** that same Position tab now carries the mount
node's own **point marker** — a mount node's offset is the one offset in the tree with nothing to drag on
the board (a clone/placement/chain node's record IS on the board, a `points:` entry has its own circle, and
the tree already has its anchor/base pair). **Show point on board** draws TWO overlay figures on the
configured overlay user layer: a CIRCLE where a save would put the node's point — the node the form would
build (`build_node`, the very validator a save runs, so unsaved field edits count) placed with
`node_position` against the form's own base pose — and a SQUARE of the marker's own diameter at the BASE it
is measured from. The square is deliberately NOT a second circle: "what moves" must never be confused with
"what it is measured against". Drag the circle in KiCad, press **Read from board** (the same wording the
Points dock uses, the same action) and the offset in the BOARD frame — the circle's centre minus the base —
lands in the Cartesian X/Y fields; the rotation is not touched, the config is not written (only Save writes
it), and both figures come down after a successful read. **Remove from board** takes both down without
reading, and so do leaving the node, a root switch, changing the mount anchor (the figures were drawn from
the OLD base, so reading them back would be a lie) and closing the node dialog. A circle the user deleted
in KiCad is one Log line and no modal (the fields keep their values); with no live base the two buttons
that need one are unavailable and the reason under the fields says why. The figures are drawn and read on
the UI thread with the same `socket_busy()` refusal every direct board read in a form uses — while another
owner holds the shared kipy socket nothing is sent, and a cleanup that arrives then leaves its keys in
place for the whole-layer sweep. The circle radius / square size and the layer come from Settings → "Board
overlay", like every other overlay figure.

Since 2026-09-11 (plan node_form_base_frame_follows_anchor) the frame FOLLOWS the selected anchor.
Changing the Position tab's base — switching **Relative to parent** <-> **Relative to component**, or
editing the anchor Role/Sheet/Cluster/Pad — re-resolves the base and re-expresses the DISPLAYED offset
through it so the NODE STAYS WHERE IT IS: the absolute position is preserved and the shown offset
changes by exactly how much the base moved. The shown **Rotation** is an ABSOLUTE board angle, so it
does not change at all on such a switch; only the RELATIVE angle the config stores changes (by the
difference of the two bases' rotations). The resolve stays cheap and lazy — the base is re-read ONCE per
committed anchor change, not per keystroke (typing only invalidates the cache; a short debounce coalesces
it). If the new anchor cannot be resolved live, the fields are disabled with an explanation and the RAW
stored values are restored, so a Save can never write board-frame numbers as a different frame.

Since 2026-09-04 a SINGLE click on a non-module tree node already loads its editor onto the
master-detail panel, so double-clicking such a node no longer opens a modal — it just makes sure the
node is selected (the panel then shows its editor); a module node / a "⇐ embedded in" /
"→ instance:" pseudo item still jumps to the referenced tree's tab.

Since 2026-10-23 (`plan_2026_10_23_node_form_without_apply`) the editor carries **ONE Apply button**
(the old Apply/Redraw pair is gone, and the button is never disabled by node kind): it writes the form
onto the node in place (marks the dock dirty, stays open — nothing reaches disk until Save) AND, when
the node has something to place, redraws it — a `placement`/`net_trace`/`component` by one background
`--only` run, a `module` by its forest-content activation, and a `mount`/`copper`/`point`/`external` by
the curated redraw of its own SUBTREE (such a node names no record of its own, so its edit shows on its
children). A node with neither a record nor children just accepts and says so. Both forms and the modal
Edit dialog behave this way; the dialog's **Close** accepts an unapplied edit too.

Edits are also **accepted on every way out of the form**: selecting another node, a structural rebuild,
a config reload, a project switch, Save, closing the dock and leaving the program all accept what the
form holds first. A form that does not validate REFUSES the leaving action where the action can still be
cancelled (a node switch keeps the selection on the node, Save writes nothing) and only reports a red
Log line naming the node where it cannot (a rebuild, the exit). **Discard unsaved changes…** is the one
door that does NOT accept: the draft goes with the working set, named in one info line.
The generic cascade "Redraw dependents" for an arbitrary node is intentionally NOT restored (design
§9.2): tree redraws stay selected / whole-tree / forest only. The ADD dialogs (Add / Add child / Add
sibling / Add node) keep their modal OK/Cancel — there is no node to apply/redraw before it exists,
and a brand-new tree may not have a tab yet.

Since 2026-09-12 (`plan_2026_09_12_node_dialog_usability`):

- **OK validates before it closes.** The node dialog's OK runs `build_node()`
  first and accepts only when it built a node — a refused Ref/offset leaves the
  window OPEN with everything typed, so one edit is enough to retry (before,
  OK was wired straight to `accept()` and validation ran after `exec()`, when the
  input was already gone). Cancel/Close stays the unconditional reject, exactly
  like the edit mode's Close.
- **X/Y start at 0** in ADD mode (an empty xy field is an error, and "the node
  sits on its base" is the common case); EDIT mode keeps the node's own values,
  and the polar pair is untouched.
- **Parent:** on the EDIT form re-hangs the node under another **mount** node of
  the same tree (or back to the top level). The offset is re-expressed through
  the new parent's base at the moment the combo changes, so the node does NOT
  move physically — the binding changed, not the place. When the new parent's
  base cannot be resolved on the live board nothing is recalculated: the Log says
  so and the move needs an explicit confirmation. A node is never offered its own
  subtree (no cycles), and a node that IS the tree's `pivot-ref` is offered no
  mount parent at all — a node under a mount ancestor has a LIVE base and cannot
  be the inner point (`_validate_tree_pivot_ref` would refuse the config at the
  next load).

Since 2026-09-12 (`plan_2026_09_12_move_to_recalculates_offset`):

- **Re-hanging a node keeps it where it is — through EITHER path.** The context menu's
  **Move to…** and the EDIT form's **Parent** combo (mount nodes only, see above) now run the
  SAME recalculation: the stored `xy`/`polar` are re-expressed in the new parent's base frame and
  the stored `rotation` follows that base's angle, so the node does NOT move on the board — the
  config can no longer change a node's place just because its binding changed. A polar node stays
  polar (only its numbers change), and the node's whole SUBTREE travels with it untouched: the
  children are stored relative to the node that moved, whose pose is unchanged.
- **An unresolvable base asks instead of moving.** When the new parent's base cannot be resolved
  on the live board (no connection, a component that is not there), nothing can be held still, so
  both paths say so in the Log and ask for an explicit confirmation ("Re-hang … WITHOUT
  recalculating its offset?"); answering **No** leaves the tree and the node exactly as they were.
  No path re-hangs silently any more.
- **Move to… never offers a config-killing parent.** Re-hanging the tree's `pivot-ref` node under
  a `mount` node — or under anything hanging from one — is not offered at all: such a node does
  not follow the tree, and the loader rejects the config at the next load
  (`_validate_tree_pivot_ref`).

Since 2026-09-03 (plan tree_ui_state_persistence) the ACTIVE tab and the per-tree expanded/collapsed
state are remembered too: a rebuild no longer resets you to the first tab or collapses every tree
back — whichever tree tab was active and which nodes were expanded are restored by name/ref, and the
whole state survives app restarts (`gui_state.json`).

The **Ref:** (Add/Edit-node) and **Set anchor…** candidate lists refresh automatically the moment the
include graph changes or an entity dock saves a new/renamed Entity/Cell/... — no app restart or
root reassignment needed (2026-08-31). The refresh only re-reads the config behind those lists; trees
you are currently editing are left completely untouched, including their unsaved edits.

The Add/Edit-node dialog's **Ref:** combo is **Kind**-filtered: choosing a concrete **Kind**
(`clone`/`chain`/`coordinate`/`point`) lists only that section's record names, while **auto** shows
all placeable names — a name unique to one section plainly, and a name shared by 2+ sections once
per section prefixed `{kind}:{name}` (e.g. `rule:X`, `clone:X`). Picking such a prefixed entry
auto-sets the **Kind** to that section and keeps the clean name — a node left in auto with a
colliding ref would be fatal at link time ("0 or 2+ matches"). **External** keeps the combo
free-text for a live-board refdes (2026-08-29,
plan_2026_08_29_trees_node_kind_filtered_combo.md).

**UPDATE 2026-10-13 (plan_2026_10_13_trees_menus_cleanup Ч3):** the **Kind** combo now offers exactly
FOUR kinds — **Entity** (`placement`, the default), **Mount**, **Tree** (`module`) and **Inter-node
copper** (`net_trace`) — and the Ref list is narrowed by that choice immediately. The other kinds
(auto, clone, coordinate, point, external, copper, component) left the MENU only: a FILE that already
contains such a node still loads, still draws and still edits — the combo shows that node's own kind
with a **"(retired)"** marker ("auto (retired)" for a node with no kind), and its kind is never changed
silently. The node labels live in ONE table (`kicadstamp/trees.NODE_KIND_TABLE`) that also feeds the
row tag, so a `net_trace` row now reads `… (Inter-node copper)`. A record that already has a node
somewhere in the file is shown **greyed** in the Ref combo, with a tooltip naming the tree and the node
("already stands in tree 'power' (node …)"), and trying to use it anyway is refused with the same
wording: *"Record … already stands in tree 'power' (node …) — a record has exactly one position
source; move the node, or embed tree 'power' as a Tree node."* The link-time hint for an unresolvable
free-text ref now suggests `(kind mount)` (the `external` kind is no longer offered).

**UPDATE 2026-11-14 (plan_2026_11_14_used_refs_by_uuid):** "already has a node" is measured by the
RECORD's uuid now — the node's `ref_uuid` against the record's own `uuid` — not by the bare name, so
two records that merely share a name (an entity and a cell, an entity and a point) no longer take
each other. A **local** name occupies nothing at all: a mount, a tree, a copper container and a
component node reference no record, and the list of those kinds has ONE owner
(`kicadstamp.trees.LOCAL_REF_KINDS`, read by the GUI instead of its own copy — that copy had drifted
and was missing `mount`, which greyed out every entity of cell `fpga_spoke` whose name matched an
FPGA mount: `fpga_vccint_5`, `fpga_vccio_17`, …). An OLD node with no `ref_uuid` still occupies
(section, name) — the section the loader resolves it in, EVERY section for a node with no kind — and
a ref that names no record at all still hits the loader's own rule 2 (one ref, one node in the
file). The greyed row's tooltip and the refusal wording are unchanged.

**§1 (same day, acceptance of `f5b02f80`):** a **local** name is checked against the tree the node
is being built FOR, in BOTH directions. If that tree already has a mount (copper container,
component node) carrying the name, the row is greyed with its OWN hint — *"this tree already has a
Mount node named 'X' — rename it"* — and Apply refuses in the LOADER's words (*"mount refs must be
distinct so a node can be named unambiguously"*). Renaming such a local node ONTO a positioned
node's ref is refused the same way. The rule and its wording live in ONE module
(`kicadstamp/trees_local_refs.py`) read by both node parsers and by the form, so the two can never
disagree; a local name of ANOTHER tree still blocks nothing.

Since 2026-08-30 (phase 5.5) the Add-node dialog auto-numbers a NEW node's ref when the typed ref is
not one of the config's placeable record names AND is already used by another node somewhere in the
trees: `_unique_ref` appends `_1`/`_2`/… so the tree never saves a duplicate ref (which would be
fatal at link time).

Adding a node whose record still carries its own inline anchor (`anchor_ref`/`anchor_role`/
`anchor_point`/`anchor_origin`) is always allowed — **Save never blocks on it** (FORK-1 no longer
runs at link/Save time). **Redraw selected** (or **Redraw whole tree**) on such a node now REDRAWS
it — with an informational, non-blocking warning: the record's own `anchor_role` keeps working for
the regular (non-tree) Apply/Redraw exactly as before, and this tree redraw moves it only TEMPORARILY
via a non-persistent override, never rewriting the record (2026-08-29,
plan_2026_08_29_fork1_rigid_redraw_override.md — REVERSES the pre-2026-08-29 chain that skipped such
nodes). So a channel's `CH0/1/2_DAC_BUF` can live in the `fpga` tree and be redrawn as a rigid group
WITHOUT stripping its `anchor_role` first.

**Redraw whole tree** (Tools → Trees) redraws every node of the current tree in one click, with no
manual checkbox marking — TOGETHER with the content of every module that tree embeds (2026-09-14,
plan_2026_09_14_tree_redraw_subtrees_and_mount_parents.md Э1): from the user's side of the screen a
module marker IS a tree node, so "the whole tree" means "together with what it embedded". It runs
through the module-aware forest machinery, scoped to this tree's OWN refs (the full trees list still
travels along, because module markers are resolved by tree name) — so a
foreign independent tree is neither redrawn nor made a layout root. On the first redraw in a profile
whose copper registry is still EMPTY while
the board already carries copper, KiCadStamp asks "adopt existing copper into the registry?" (Bug 3,
2026-09-05): the redraw registers any existing copper that matches the layout as owned, so a later
move relocates it instead of leaving leftovers. Recommended flow: run one redraw WITHOUT moving
first. (The read-only **Anchor position** indicator that used to sit next to this action went with its
menu item on 13.10 — plan_2026_10_13_trees_menus_cleanup.)

**Redraw selected is a rigid group** (2026-08-29, plan_2026_08_29_tree_live_rigid_redraw.md): a node
the tree owns (no inline anchor) is placed at its LIVE-captured offset from its parent, re-projected
into the parent's CURRENT position/rotation — so moving/rotating the anchor (or a parent node) and
redrawing the selected dependents moves them together, the offset rotating WITH the parent. The
offset is read live from the board at redraw time (not from the stored `xy`/`polar`, which remain a
fallback for a node with no live presence yet); the record's own fields are never rewritten — the
move is applied via a per-run, non-persistent position override (Option 1, see the plan's §3/§4).

A TOP-LEVEL node's "parent" is the tree's own ANCHOR, and that base is read LIVE for every anchor
mode — a (role ...)/(point ...)/(self ...) anchor is a movable binding (a component, a point, a
pivot), so the whole tree rides along when it is moved. 2026-09-19 (plan_2026_09_18_component_node_
redraw_and_read_position.md, variant В2): such a ref-less anchor used to be fed to the base resolver
as (None, None) and read as the ABSOLUTE ORIGIN, which made the captured offset equal to the node's
absolute position and the apply write it straight back — a top-level node could not follow its anchor
at all. The anchor's live base now comes from the SAME resolver the apply pipeline uses, so the
capture and the apply can never disagree again.

**Module embedding (2026-09-02, plan_2026_09_02_tree_module_embedding.md):** choosing **Kind =
module** in the Add/Edit-node dialog embeds ANOTHER tree as a rigid sub-layout. The **Ref:** list
switches to the NAMES of the other trees — excluding the current one, any tree this one already
embeds, and any tree that would close a module cycle — and the node's offset/rotation position the
embedded tree's marker. A second, module-only **Pivot (embedded tree's own frame)** offset set says
which point
INSIDE the referenced tree's own local frame must land exactly on the marker (blank = the referenced
tree's origin); **From child node...** copies an existing child-tree node's offset there. Module refs
are NEVER auto-numbered and are NOT counted as "used" record refs (the same child tree may be
embedded by several different parents; only a duplicate inside ONE parent is invalid — a config
fatal at Save). Double-clicking a module node opens the referenced tree's tab; a tree that others
embed shows one **"⇐ embedded in {parent}"** item per embedding parent (double-click navigates back).
The **Redraw selected / Redraw whole tree** items in **Tools → Trees** differ in SCOPE: **Redraw
selected** is the current tree's CHECKED nodes (a rigid group), while **Redraw whole tree** is the
current tree's own nodes PLUS the content of the modules it embeds (Э1 above) — the module-aware run,
laid out from each tree's live anchor (role/auto/origin/point/ref). (The forest-wide **Full redraw
(all trees and modules)…** item — every tree's records at once — was removed on 13.10: trees can be
different layouts of the same thing, and a whole-tree redraw already covers what is embedded into it.)

**Tree instances (`tree_instances:`, 2026-09-02, plan_2026_09_02_tree_instances.md):** a tree + its
Entity records can be declared once as a TEMPLATE and instantiated per schematic sheet by
`tree_instances:` declarations (see the config docs). Each generated instance shows here as an ordinary
tab whose nodes are a deep copy of the template — refs suffixed `__{instance.name}`, the instance's
`sheet` substituted into the copied Entities and the role anchor.
Instance tabs are **READ-ONLY**: their
node context menu offers no Add/Edit/Delete/Rename/Move (the geometry is owned by the template + the
declaration), their master-detail panel shows the same read-only notice instead of an editor, and
Rename/Delete tree refuse them — but **Redraw** works normally (instances are fully
placeable trees). An instance tab shows one top **"⇐ instance of {template} (sheet={sheet})"** item; a
template tree shows one **"→ instance: {name}"** item per instance — double-click navigates either way
(the same navigation primitive as "⇐ embedded in"). **Save never writes generated instances** as literal
`trees:` entries — the untouched `tree_instances:` section regenerates them on every load (no
duplication) — and it REBUILDS the instance tabs of every template it wrote, because the copy is
generated at LOAD: without that rebuild an edited template would leave its instance tabs showing the
geometry from BEFORE the edit (07.11 live case: a node added to `switch_a` reached the `switch_b` tab
only after Tools → Trees → Instances… → OK). **A template edit now reaches its copies without waiting for a Save at all** (2026-11-09,
plan_2026_11_09_tree_instances_follow_template): every edit this dock stages, and every `saved`
of the Entity / Cells / net_traces docks — the sections the expansion READS — nudges a
DEBOUNCED (300 ms, one config read per burst) refresh that re-reads the root config and
re-renders ONLY the generated tabs, in place: the template's page, the form open inside it and
the active tab are left exactly as they were (`_rebuild_tabs` would accept and close every
form). A refresh is not a user edit — it never marks the buffer dirty, never stages, never
writes — and a template caught mid-edit (the expansion refuses) leaves the copies as they were
with ONE yellow Log line, not the same sentence twice (the same refusal coming BACK after a good
expansion is said again: the user broke it a second time). A long socket-holding operation defers
the refresh instead of dropping it — and "is an operation running?" is asked of the CONTROLLER
(`LongOpController.running`), not of the dock's field, which it keeps after the run: with the old
test the clones stopped following the template after the FIRST Redraw and the tree menu stayed
greyed for the rest of the session (Claude's §2.2, 09.11). The refresh also MERGES even on a
CLEAN buffer: it re-renders only the clone pages, so a template row must keep the `TreeNode` the
buffer still holds — replacing the buffer wholesale left the rows pointing at nodes nobody
stages, and the next edit of such a row was silently lost (§2.1). **Every OTHER door now reaches
it too** (2026-11-10, §3): any staged write ends in `WORKING_SET.stage_write` → the hub's
debounced `refresh_from_working_set` → `_refresh_graph_dependent_choices` →
`TreesDock.refresh_ref_candidates`, and THAT method is what nudges the clone refresh. A door that
stages a section the expansion reads but never fires this dock's `_mark_dirty` or one of the
three docks' `saved` — a rename or a delete in the config tree, a cell read from the selection,
the inter-node copper re-read — used to leave the copy behind until a restart (live, 10.11). One
refusal on that path is still ONE yellow line.
 Any other external write (Extract tree…, a second window)
reaches a dock with unsaved edits the same way: the copies are replaced by the fresh expansion and one
whose declaration was deleted disappears WITH it — hand-written trees keep their unsaved edits
untouched. A copy is never written back as a literal `trees:` entry even after its declaration is gone
(its `__{name}` refs would name records that no longer exist, and the next load would be fatal).
Manage the short declarations with
**Tools → Trees → Instances…**: pick a template
(generated instances can't themselves be templates) and edit its
{name, sheet, rotation?, anchor?, root?} rows. The old **Cluster** column is GONE (format 4, Н9): an
instance changes the SHEET only — a cluster belongs to the record, and two instances of one template
are told apart by their sheets. The dialog only persists the declarations, the instances materialize on
the next load.

Two more OPTIONAL columns (2026-09-12, plan tree_instance_own_place §И.5) put the instance's OWN place
in the same table:

- **Rotation** — a plain number (degrees), blank = inherit the template's own angle. It is written to
  the declaration as a number and REPLACES the template's angle (see the config docs);
- **Anchor** — a one-line summary of the declaration's own `anchor` (written in the anchor grammar's
  own keywords, e.g. `point p_ch1`, `role AD_DAC / Channel_0`, `origin`, `—` when not set) plus a
  "…" button. The button opens the **same anchor form the tree's own Anchor tab uses**
  (`AnchorFormWidget`), so there is no second anchor editor: every mode (origin / config record /
  external refdes / self / role / point) and its optional `shift` are reachable. Its "Inherit from
  template" button drops the row's own anchor (the key is removed from the declaration, the instance
  goes back to standing where the template's anchor resolves). A blank Rotation cell and an inherited
  anchor are both OMITTED on save — never written as `null`/`""`. The form's tree-settings box
  (suspension point and angle) stays hidden here — a declaration has none of its own — but its **shift**
  row is VISIBLE and editable: a declaration's own anchor does have a `(shift x y)` axis, written in
  config (LOCAL) millimetres, and hiding it used to force a separate point record. That row is editable
  from the FIRST open and stays editable through every mode switch — the rule lives in the form
  (`AnchorFormWidget(declaration=True)`), not in a one-shot enable — and what the user typed is never
  rewritten by a board-frame refresh: a declaration has no live base to convert against, so its fields
  ARE the value.

A third column (07.11, Н6 + acceptance 8.5) chooses WHICH part of the template is copied:

- **Root** — a dropdown whose first entry is **"— whole tree —"** (no `root`, the behaviour of every
  older declaration), followed by the template's placement nodes. The chosen node and everything under
  it become the copy; picking "— whole tree —" on an existing row REMOVES the key. Only nodes the
  loader can pose are offered — a node under a mount is not, because a mount stands on a live part of
  the board and the config cannot say where such a root would end up.

**A row is PROVEN before it is written** (Н7/Н4, 07.11). OK runs the loader's own expansion IN MEMORY
over the graph "as it will be after this write": a row the next load would refuse is shown in the
dialog — in the label under the table and in the Log — and NOTHING is written. The same run produces
the Н4 WARNING lines (a sheet the project does not have, a sheet where none of the clusters the
template generates is present); warnings never block the write.

**A broken declaration does not lock the dialog** (Н8, 07.11). The dialog is opened through the
LENIENT loader, so a row the strict load refuses (a template that was renamed away, an anchor that does
not parse, a sheet that no longer exists, ...) still opens, marked **"⚠"** with its refusal in the
tooltip and in full under the table. Fixing or deleting it is an ordinary write — no File → Discard.

**Instantiate from Cell… (2026-09-03, plan instantiate_from_entity) — REMOVED (13.10,
plan_2026_10_13_trees_menus_cleanup).** The dialog added one more physical group of an existing Cell's
kind into the current tree (a placement node offset from the tree anchor), offered a second tab
"Extract new cell from selection" and an "Override origin (Role/Pad)…" picker, and was reachable from
Tools → Trees and the tree-anchor context menu. All of it — the dialog, its menu item and its
context-menu entry — is gone. Extracting a standalone Cell from a fully-selected Cluster is now the
single **Extract cluster…** dialog (**Tools → Config**, see the [Extract](#extract) section); the group
is then placed by a normal tree node or a `tree_instances:` template.

**UPDATE 2026-11-16 (plan_2026_11_14_mount_and_record_may_share_a_name):** a `mount` node and a
positioned node may carry the SAME ref — in one tree or in different ones. A mount is a point of
reference and places nothing; a positioned node PLACES a record, and the loader tells them apart by
kind and uuid, not by name (Denis, 14.11: «маунт и сущность — не одно и то же»). So the node form no
longer greys a record whose name a mount of that tree carries, Apply accepts it and `load_config`
reads the result; the loader still refuses two MOUNTS of one name in one tree, and the second check
(«a local name may not equal a positioned node's ref») stays for `copper`/`component`. The row
registry is keyed by the NODE (`trees_node_row.row_of`), so two rows of one name no longer overwrite
each other: «Edit node…» selects the row that was asked about, a ticked mount redraws the records of
its SUBTREE (its own name is not a record — «Redraw whole tree» likewise lists records only), and a
Ref edit moves nothing but the node.

**UPDATE 2026-11-19 (plan_2026_11_15_embedded_tree_redraw_through_module): an embedded tree's tab
works in its MODULE's frame.** A tree that a `module` node places no longer refuses to be redrawn
from its own tab — it is redrawn THROUGH that module, so every door of the tab puts the nodes exactly
where the module's own Redraw in the owner would:

* **Redraw whole tree** (Tools, the tree's root menu and the anchor form's Apply) sends the whole
  CHAIN of markers to the forest planner and applies everything the chain plans — what the module's
  Redraw does. With a nested host (`inner` in `mid`, `mid` in `outer`) every level is activated, so
  the frame is the outermost owner's, not the host's own anchor.
* **Redraw selected** and the node form's **Redraw** of the TOP node apply only the names that were
  asked for; a `mount`/`copper`/`point`/`external` node applies its own subtree. The positions come
  from the same 2026-11-09 live-parent rule as before — a CHILD was already correct.
* The Log says once, at the start, through what the run goes: «Redraw of tree 'power' goes through
  module 'power' in 'main'».
* **The anchor form of such a tree is read-only and shows the module's place**: every anchor field,
  the shift, the tree settings, «Read current position» and «Show tree markers» are disabled, and one
  line reads «placed by module 'power' in 'main': xy (6.000, -64.000), rotation 30.0° — edit that
  marker there». Nothing is written: the tree's own anchor stays in the file as it is, and when the
  system is edited the line follows the BUFFER without a Save. A tree placed by TWO OR MORE markers
  keeps its fields locked and the line names every marker.
* **A tree that loses its LAST marker keeps that marker's place**: deleting the marker, deleting the
  whole owner tree or editing a marker's Ref onto another name writes the place into the tree's own
  anchor (in the dock's buffer — File → Save persists it) and says so in ONE Log line with the old
  and the new numbers. No question is asked. When the two anchors cannot be reduced to one point
  without the board, the anchor is left alone and one yellow line says the tree now stands from its
  own anchor. The place follows the WHOLE chain: when the host is itself embedded, the frame comes
  from the outermost free tree, not from the host's own anchor (measured up to (−60.000, +35.000) mm
  when the outer tree is turned 90°), and a host with two markers is refused by name instead of
  guessing. A GENERATED `tree_instances` copy is the exception: nothing is written (its place lives
  in the declaration, and Save never persists a generated tree), the buffer is not dirtied, and the
  one line is YELLOW and carries the numbers to type into Tools → Trees → Instances… — followed by
  what the declaration says today.
* **Reading a top node** measures against the module too: «Read current position» and the offsets the
  node form shows are expressed in the frame the owner gives the tree, so a Read followed by a Save
  no longer moves the part by the difference of the two bases (measured (−1.000, +4.000) mm on the
  16.11 STM32 snapshot).
* **A node under a `mount` inside an embedded tree is placed AND read against the module**: a mount's
  role is placed by the tree ITSELF, so the base of everything below it is the tree's CONTENT base —
  and that base is the module's, not the tree's own anchor. With the own anchor, `spoke_p15v_switcha`
  on HP-Channel-v099 moved by 68.007 mm, exactly the marker's (40, −55). The same rule covers a mount
  nested in a mount, and two markers on the way are refused with their names.

## Add mounts… (2026-11-04, plan_2026_11_03_add_mounts_table)

**Where.** In a tree tab, right-click a **node** → **Add mounts…** and the mounts it creates become that
node's children; right-click the tree's **root row** → **Add mounts…** and they go into the tree itself.
The item is NOT offered on a `kind copper` container (it may hold only `net_trace` nodes, so mounts there
would be refused after the pads had already been ticked) and on a read-only generated instance.

**What the address is prefilled from.** A node that places a CELL RECORD ("FPGA/FPGA/FPGA" in the plan's
own words) has no anchor of its own — its sheet and cluster come from the RECORD it names, and the Role
suggestions are the roles of that record's CELL (with exactly one role the field is filled in; otherwise
pick from the list, and free text stays legal). A `mount`/`component` node prefills from its own role
anchor; anything else opens with an empty address.

**The table.** **Read pads** reads the pads of the ONE instance the address names, on a worker — the window
stays responsive, and its address fields are greyed out until the read lands. One row per PAD NUMBER that
has copper: paste-only pads are not listed, and a tab pin appears once. The columns are checkbox, pad, net,
name and **«Already there»**. The net column only SHOWS the net (nets are never edited here); the **Net
contains…** field narrows the list and does NOT touch your ticks — while something is hidden the status
line says «ticked N, M of them hidden by the filter». **Mark all visible** and **Clear** act on the visible
rows only.

**Names.** The **Name** field is a TEMPLATE, and only `{pad}` is substituted. The net name is deliberately
NOT substituted — write the meaning into the template yourself after filtering the net. A name typed by
hand survives a template change, and typing the computed name back makes the cell template-driven again.

**«Already there».** A pad that already carries a mount of THIS tree is grey, has no checkbox and shows the
existing node's ref — when it is the same pad of the SAME INSTANCE, however the anchor is written (short or
full: the board itself decides which pad an anchor names), and that mount stands right ON the pad — no
offset and no rotation (360° is 0°).

**What OK writes.** One `kind mount` node per ticked row — anchor (role, sheet, cluster, pad), zero offset,
no children — through the same staging path as **Add node**, with one dirty mark for the whole batch.
**All or nothing**: if any row is refused (a name used twice, a pad already taken, the loader's own verdict
on the new place), nothing at all is written.

**Refusals** are a line in the window AND in the Log, never a dialog, and the window stays open so the
field can be fixed. Editing the address after a read throws that read away («the address changed — read the
pads again»), because its rows described the old address. A result that arrives after the window was closed
is dropped with an `info` line in the Log — the read ran on a worker.

## Detail dock

> **2026-09-05 relayout (plan config_qview_placer_nettrace):** Placer and Net Trace are no
> longer Detail-dock pages — the Config dock is now a master-detail (tree left, context QStack
> right), and Placer / NetTrace are its right QViews, switched by the tree selection. DetailDock
> was removed. Placer's action buttons are **Redraw** and **Select on board** only (Redraw
> dependents / Redraw & Save / Undo were removed); the cell-anchor source is a set of tabs.

Placer/Net traces below all live as tabs inside one shared **Detail** dock,
not as separate docks — switching is both automatic (a Config-tree click routes to the matching tab)
and manual (click the tab bar directly). Extract
(2026-08-31), Thermal via (2026-09-01), Points (2026-09-01, plan
`plan_2026_09_01_points_dialog.md`), Tools (2026-09-01, plan
`plan_2026_09_01_tools_dialog_and_entity_roles.md`), Cells (2026-09-04, plan
`plan_2026_09_04_celldock_to_dialog.md`), and Project + Settings (2026-09-01, plan
`project_settings_dialogs`) are NOT tabs here — they moved to standalone dialogs: see the
[Extract](#extract), [Points](#points), [Tools](#tools), [Cells](#cells) and
[Project](#project) sections, and **Tools → Settings...** for the Settings dialog.
Every
automatic switch also
raises Detail to the front of its own tabified group (it shares screen space with fieldstool) and
updates its window title to name the page and, where there's a single obvious current entity, its
name too — e.g. "Detail — Net traces: GND", or just "Detail — Placer" for pages with no single
current entity (added 2026-08-06, found live — Denis: "неплохо бы подсвечивать, какой док сейчас
активен. А то вообще, не видно, кто и что" — a plain tree click used to switch the tab silently if
Detail wasn't already the visible group).

## Settings

**Settings** (2026-08-15, plan `configurator_panel`; reworked 2026-09-01, plan
`project_settings_dialogs`) is a standalone **modal dialog** — open it from the main menu's **Tools →
Settings...**. It hosts pure GUI/app settings for THIS MACHINE — a GUI facade over
[`gui/settings.py`](gui/settings.py)'s `gui_state.json`, deliberately NOT project config. The
"Project" dialog (RootMetadataDock) edits the project config in the version-controlled project file;
this dialog never touches it. Everything here is local per-machine state (the same storage
`last_root_file`/`window_geometry`/`tree_group_by` already use).

The dialog is a two-pane browser: a **category tree on the left** (General / Appearance / KiCad /
Config tree / Hotkeys / MCP server / Board overlay / Diagnostics) and the matching settings page on the right. Settings apply
**explicitly** via the **OK / Apply / Cancel** buttons — a widget change is only a draft until
**Apply** (persists and stays open) or **OK** (persists and closes) commits it; **Cancel** (or the
window X) discards the draft. Side effects (always-on-top flag, tray icon, highlight re-apply,
connection timeout, hotkey rebinding) fire only on Apply/OK.

- **Always on top** / **Tray icon** (the **General** page) — the two checkboxes that used to sit
  directly in the status bar moved to Settings (2026-08-15); the actual window-flag / tray-icon
  LOGIC is unchanged in `MainWindow` (`_set_always_on_top`/`_set_tray_enabled`) — the browser just
  re-emits their toggles from `apply()` and `DockHub` wires them back. The status bar is now the
  status label plus the Reconnect/Open fieldstool/KiCad processes... buttons only.
- **Style** (the **Appearance** page, 2026-09-03, plan `qt_style_setting`) — pick which Qt style
  name renders the whole GUI. **System default** (the first, special entry) means "never call
  `setStyle()`" — today's behaviour, the OS/Qt platform-theme integration untouched. The other
  entries are the styles available on THIS machine/Qt build (`QStyleFactory.keys()`, e.g.
  `Fusion`/`Windows`) — never a hardcoded list, so the set differs per OS. Stored as
  `gui_state.json["qt_style"]` (absent/`None` = System default) and applied BOTH at startup
  (`kicadstamp/gui_main.py`'s `apply_saved_qt_style`) AND live on Apply/OK
  (`QApplication.setStyle()`). Fatal-safe like `window_geometry`/`dock_state`: a stored name that
  does not exist on this machine (e.g. `gui_state.json` synced from another OS) is silently
  ignored and falls back to System default — never breaks. Known Qt limitation (not ours): after a
  style was switched live within one session, switching back to System default cannot reliably
  restore the very first style — the hint under the combo recommends a restart for a fully clean
  result.
- **Color scheme** (the **Appearance** page, inside the **Style** group, 2026-09-03, plan
  `color_scheme_setting`) — the second, independent knob for the same "white-on-white" Linux
  problem: a built-in **QPalette** override applied on top of the style. **None** (the first entry)
  means "no palette override" — the system/theme palette. The only built-in scheme today is **Airy**,
  the exact palette qt6ct's `airy` scheme uses (values embedded in `gui/color_schemes.py` — copied
  verbatim from `/usr/share/qt6ct/colors/airy.conf`, NOT read from disk at runtime, so it works on
  any machine/build; the same "sew into the app" principle as the icon). Stored as
  `gui_state.json["color_scheme"]` (absent/`None` = no override) and applied BOTH at startup
  (`apply_saved_color_scheme`, after the qt_style override) AND live on Apply/OK
  (`QApplication.setPalette()`). Fatal-safe like `qt_style`: a stored name that names no built-in
  scheme (e.g. `gui_state.json` synced from another machine/version) is silently ignored and falls
  back to None — never breaks. Unlike `qt_style`, a switch back to **None** DOES restore the
  original palette cleanly (the pristine palette is snapshotted as the app's `original_palette`
  property at startup, before any override). Custom colors follow a non-native palette most
  faithfully under the Fusion style (informational hint only — the style is never switched
  automatically).
- **Highlight color** (the **Appearance** page) — one highlight scheme applied to ALL THREE
  highlight places: the Detail
  dock's active tab, the Config tree's selected item, and the Components tree's selected item.
  **System palette** uses the OS theme's `palette(highlight)`; **Custom** (via **Pick color...**)
  uses a literal color. Stored as `highlight_mode` (`"system"`/`"custom"`) + `highlight_color`
  (hex) in `gui_state.json`, applied at startup and re-applied live on change. Before this, both
  trees were bare native-styled `QTreeView`s whose selection was barely visible on Windows (the
  same "еле видно" bug found during this discussion).
- **KiCad connection** (the **KiCad** page) — three things:
  - **IPC timeout** — the ONE user-facing timeout (`DEFAULT_TIMEOUT_MS`, `kicadstamp/constants.py`,
    5000 ms since 2026-09-13), editable in milliseconds. Written straight into
    `connection.timeout_ms`, which `BoardConnection` reads on every connect, so it takes effect on
    the **NEXT connection** without disturbing an open one (KiCad's socket fixes the timeout when it
    is created). The value saved in `gui_state.json` is loaded at startup; `--timeout-ms`, when
    passed, overrides it for that run. The hint under the spinbox names the MEASURED numbers (slowest
    call 287 ms, a full board read about 164 ms on a 325-footprint board) so the value is picked by
    data, not by eye. The internal protective timings (`_CONNECT_TIMEOUT_GRACE_S`, pynng-safety's
    `_CLOSE_TIMEOUT_S`, the single-instance ping) are deliberately NOT exposed — one of them
    literally just closed a live GUI freeze (see `handoff_2026_08_15_pynng_close_timeout.md`).
  - **Reconnect interval** — how often the GUI retries connecting while KiCad is closed or not
    answering (`gui_state.json["reconnect_interval_ms"]`, default 5000 ms). Applies immediately on
    Apply. Consequence (named in the hint): a KiCad started later is noticed within up to five
    seconds. The 400 ms selection-watch tick is a different quantity and is not configurable.
  - **Measured latency** — a read-only readout of the median and maximum of recent board calls: one
    window for the fast selection poll (the "response time" mirrored into the status bar) and one for
    the full board read. The durations are gathered by the poll ticks that ALREADY run (no extra board
    calls), held in two rolling windows on `BoardConnection`, and cleared when the connection drops.
    Use them to choose the IPC timeout; the full picture is captured with the tools described in
    `docs/diagnostics.md`.
- **Hotkeys** (the **Hotkeys** page, 2026-08-30, plan `dock_toolbars_menus_hotkeys` Этап 1) — one
  key-sequence editor per QAction-based hotkey (so far the Project dock's five:
  Open/New/Save/Add.../Remove — see `gui/hotkeys.py`). Rebinding writes
  `gui_state.json["hotkeys"]` as `{action_id: shortcut}` and re-applies to the live action on
  Apply/OK; an empty editor restores the code default. The full list lives in
  [docs/hotkeys.md](hotkeys.md).
- **MCP server** (the **MCP server** page) — the `kicad_raw_move_footprint` raw-write gate the
  headless MCP server reads from `gui_state.json` (see [docs/mcp.md](mcp.md)); the same effect as
  the `KICADSTAMP_MCP_ALLOW_RAW_WRITE=1` env var.
- **Board overlay** (the **Board overlay** page, 2026-09-09, Phase D of
  `plan_2026_09_09_cell_anchor_v2_declarative_and_board_overlay.md`) — the geometry of the
  cell-anchor editor's drawn bbox/marker overlay. **Overlay layer** — the KiCad USER layer the
  overlay is drawn on (default `User.Drawings`; the combo is filled LIVE from the open board's
  enabled user layers via `board_overlay.overlay_layers()` — never a hardcoded list — and shows
  the remembered value when KiCad is not connected). **Bbox line width** / **Marker radius** /
  **Marker line width** are in mm (defaults 0.15 / 0.3 / 0.1). There is deliberately NO colour
  setting: overlay graphics take their LAYER's colour (measured fact §0.6) — the page's hint
  recommends a dedicated user layer (Denis uses `User.KiCadStamp`) so colour/visibility are set
  once in KiCad and whole-layer cleanup is safe. The values persist to `gui_state.json`
  (`overlay_layer`/`overlay_bbox_stroke_mm`/`overlay_marker_radius_mm`/`overlay_marker_stroke_mm`)
  and the drawing reads them via `board_overlay.overlay_*()` — changing a value here changes the
  next drawn overlay. The same page carries the **Remove entire overlay layer** button — the
  guaranteed cleanup that sweeps EVERY graphic shape off the chosen layer (confirmed first), for
  recovering from lost overlay uuids.
- **Diagnostics** (the **Diagnostics** page, 2026-09-13, plan
  `plan_2026_09_13_diagnostics_switch`) — two independent switches over the two recorders of
  `kicadstamp/diagnostics/`: **Record board calls (durations)** (where a GUI session spends its
  time inside the adapter, per call and per thread) and **Record board reads (thread and call
  site)** (who reads the live board, from which thread and from where). Both recorders used to be
  reachable ONLY by relaunching the GUI through `run_gui_with_timing`/`run_gui_with_read_probe`;
  those launchers stay (a clean measurement from the first second), and these switches exist for
  the case they cannot serve: something looks odd NOW, and restarting the GUI would scare it away.
  Stored as `gui_state.json["diagnostics_record_board_calls"]` /
  `["diagnostics_record_board_reads"]`, so a switch found ON starts recording again at the NEXT
  startup — **and says so in the Log** (the reminder wording), so a forgotten switch is never
  silent. Each session writes JSON Lines into `<repo>/diagnostics/` (gitignored) and exactly TWO
  Log lines — start → path, stop with the call count → path; never one line per call (81 000 of
  them would drown the Log). A session stops itself at 50 MB with a Log line naming the reason.
  Reading a file: `python -m kicadstamp.diagnostics.report_board_timing` (or
  `report_board_reads`) — see [docs/diagnostics.md](diagnostics.md). While recording is OFF
  nothing at all happens: no patch, no file, no stack frame read.

## Extract

The GUI's dedicated Extract dock/dialog was removed in Phase F (2026-09-01) — its function is
absorbed by **Tools → Trees → Extract tree...** below (auto-derives `cells:` from the fully-selected
clusters and captures inter-cluster copper as `net_traces:`), and manual `cells:` editing stays in
the standalone Cell dialog (**Tools → Config → Edit Cell...**, or the Config tree's right-click
**Edit cell...** — see the [Cells](#cells) section). `extract_profiles:` remain a CLI/config-only
concept:
`kicadstamp_cli.py extract --profile` (`cli_extract.py`, `extract_writer.py`) still consumes them.

The old **Tools → Re-read selected...** was merged into **Extract tree...**: its dialog lists every
FULLY-selected cluster (all its board components in the selection, matched by Cluster tag + sheet)
with its Entity and Cell, checkboxes on by default; on OK each checked cluster is re-captured — its
current positions are re-captured into the cell using the matching extract_profiles recipe
(params/origin/net_template_role/rule_nets) when one exists, else auto. Foreign copper swept in by
the area-select is dropped by the extractor's connectivity filter (the cluster's OWN applied copper
is kept — no registry dependency). This is how the three PIF_AVDD channels (Channel_0/1/2, same
cell) are told apart: the selection's sheet picks the instance.

A cluster counts as **fully selected** only when ALL four conditions hold: every selected footprint
carries a Cluster tag; its sheet resolves; the (Cluster, sheet) pair exists in the board snapshot; and
EVERY board component of that pair is in the selection. When nothing qualifies, the message names the
real cause(s) instead of always telling you to select more — one line per dropped group: the untagged
footprints, a sheet that did not resolve, an unknown (Cluster, sheet) pair, or "selected N of M,
missing: R...". The most common cause is a config WITHOUT `schematic_dir` (`schematic_dir:` /
`schematic_files:` at the project root): without it sheet names cannot be resolved anywhere, so a
Cluster placed once per channel cannot be told apart and sheet-based narrowing is disabled
project-wide — the message says so explicitly, and the same fact is logged ONCE when such a config is
loaded with a live board. On-screen Ref lists are capped (the full list goes to the Log).

The main menu's **Tools → Trees → Extract tree...** (2026-09-01) builds a NEW tree from the current
selection — there is no "extract into tree" (the extract never writes `trees:`); this is the
selection's own tree. Select a group of clusters on the board, then run it. The fully-selected-cluster
detection reads the board snapshot REBUILT on the worker thread first (R.2.2,
plan_2026_09_11_stale_snapshot_positions.md — one shared point, also used by "Extract cluster..."): a
component added to a cluster in KiCad after connecting is honoured, so a selection that merely LOOKED
complete no longer extracts a Cell missing it. The geometry is NOT read from that snapshot — the
inter-cluster net detection and the entity/anchor positions go to the live adapter (the snapshot only
decides cluster MEMBERSHIP; corrected 2026-09-14). If the socket is busy, one deferred retry is made
and, when that is refused too, the detection runs on the CACHED snapshot — with a WARN in the Log that
names the consequence (a cluster whose components changed since that read can look fully selected, so
check the extracted tree for a missing component), because blocking the menu item would be worse.
A modal dialog has three
tabs: **Clusters** (the FULLY-selected clusters, checkboxes on by default, with a live ΔX/ΔY offset
preview once an anchor is chosen), **Anchor** (a root-cluster combo that prefills Sheet/Cluster/Role
from the cluster's own Entity — the "existing cluster anchor" — or explicit Sheet/Cluster/Role/Pad
narrowing into a `TreeAnchor`), and **Tracks and vias between clusters** (inter-node copper — the
selected copper BETWEEN PADS whose pads belong to 2+ of the checked clusters — with one row per UNIT
of copper and a "select all / deselect all" master; each row is labelled with the net and the nodes it
connects, so two bridges of one net are two visibly different rows). The rule is STRICT and geometric
(2026-09-12, plan `plan_2026_09_12_internode_copper_core`; design §4): no net-name exception (a GND
bridge between two nodes IS offered) and no "ubiquitous rail" threshold — a piece of copper is judged
by the pads it actually reaches, and a ZONE is never part of it (a pour connects by overlap, not by
routing, so it would fuse every cluster into one unit). On OK each checked cluster becomes a top-level
`kind="placement"` node with
`ref` = its Entity's name and, when the anchor's live rotation is resolved, `xy` = the offset in the
anchor's LOCAL frame and `rotation` = the Entity's own angle relative to the anchor — (live mount
angle − baked mount angle) − anchor angle (autopositioning, like "Reread current position": the tree
freezes the current geometry relative to the anchor even when the anchor is not at 0°, so a redraw no
longer double-rotates the node; without a live read the node is saved without `xy` and positions are
read live at apply). That live Entity position is measured at the cell's **MOUNT A** — the point the
tree node and the materializer put on the target position (`cell_mount_offset`: `anchor_xy`, else the
`anchor_role` component's centre, else the stored (0,0)), read through the same live-cluster frame the
per-node "Read current position" uses (2026-09-11, plan_2026_09_11_entity_live_position_mount_point) —
never at a component that merely happens to sit at the cell's stored (0,0). The checked UNITS are
captured as `net_traces:` records alongside (a `name` identity, its `pads`, and a `(role, pad)`
reference per element — the same capture the re-read uses, so a created and a re-read tree hold the
same copper), and each becomes a top-level `kind="net_trace"` node whose `ref` IS the record's
identity. The new tree
is written into the root config's `trees:` section through the same `config_writer` chokepoint
(backup + round-trip `link_trees` check); TreesDock and the Config tree refresh immediately. Rows
whose cluster has no Entity or a missing cell are marked and block OK; an empty/duplicate tree name
or a missing Role also blocks OK.

A cluster whose (role, sheet, cluster) identity equals the chosen EXPLICIT role anchor is the tree's
OWN anchor subject. REWRITTEN 2026-09-11 (plan `tree_self_anchor`, task Д.5, replacing the 2026-09-08
auto-root reparenting of plan `extract_tree_self_anchor_as_auto_root`): instead of dropping it or making
it the sole top-level auto root, "Extract tree" NAMES it as the tree's own self anchor —
`(anchor (self (ref "<entity>") [(pad ...)]))` — and it becomes an ordinary TOP-LEVEL node at
`xy=(0,0)`, `rotation=0` (it is the point its siblings are measured from). Every other checked cluster
AND every checked inter-cluster `net_trace` stays TOP-LEVEL (no reparenting), which the self anchor
allows because it NAMES its subject; all numeric offsets are unchanged (the anchor base already equalled
the subject's own live position by definition of the match, and a zero-offset root and a top-level node
compute identical children). An `anchor_pad` on the matched anchor is NO LONGER skipped — it is carried
onto the self anchor as `(self (ref ...) (pad ...))`, the cluster is included and no warning is
returned. More than one checked cluster matching the anchor is still a config conflict and blocks the
build. A self anchor is never treated as a duplicate (its subject node is the anchor source by
construction). A self-anchor duplicate that already exists in a
tree (hand-made, or from an older extract before this rule — e.g. `conn_pm5v_power` under the
CONN_PM5V anchor of the "power" tree) is highlighted in the Trees dock with a neutral background +
tooltip ("this node duplicates the tree's own anchor — safe to delete"), so it is visible without
waiting for the redraw drift on the live board.

**Tools → Trees → Copper → Reread inter-node copper** (2026-09-12, plan
`plan_2026_09_12_internode_copper_core`) re-reads the CURRENT tree's copper between pads from the live
board — for the very case the old flow could not handle at all: the copper was captured ONCE, when the
tree was built, and re-reading it meant rebuilding the tree and losing the placement. It matches fresh
copper to the stored `net_traces:` records by their **pad set** (never by geometry — that is what is
being refreshed), ADDS the units it finds that have no record yet (new top-level `kind="net_trace"`
nodes, `ref` = the new record's identity) and refreshes the geometry of the ones it does. It NEVER
deletes: a record whose copper is no longer on the board is reported in the Log and its node is marked
"no copper" in the tree (a session mark, computed on the fly, nothing written to the config) — removing
it stays a human decision, because "the copper is gone" cannot be told apart from "I pulled it out for a
minute". There is NO dialog at all: the outcome is a list in the Log, the edits land in the working set
immediately and **File → Save** persists them (the tree section and the touched records each into the
file that already owns them, so an included `net_traces:` section never migrates into the root). The
board read runs on a worker, and the AREA is the current board SELECTION when there is one, else the
WHOLE board — the tree already knows its nodes, clusters and pads, so no selection is needed for the
common case.

Three of its rules were wrong on a live board and are fixed (2026-09-15, plan
`plan_2026_09_15_internode_copper_sheets_and_nets`): a component belongs to a tree node when the node's
sheet is **ANY segment of the component's hierarchical path** — a `DAC` sub-sheet inside `Channel_0` IS
`Channel_0`, and with the old leaf-only rule a board whose ICs live one level deeper matched NO component
at all (every unit came out FOREIGN and the Log said nothing); a pad terminates and moors copper **only of
its own net** (`net_name`), so a B.Cu bypass capacitor's GND pad under an F.Cu signal track no longer cuts
that track in two and no longer claims it as a bridge end; and a NEW record's `anchor_sheet` is the
**TREE NODE's sheet** (`Channel_0`), never the component's leaf (`DAC` exists in every channel and narrows
the anchor to nothing). The report also stopped being silent about what it threw away: the Log ends with
the discarded units by verdict (`foreign`, `cluster`, `stub`, `unmoored`) and, when not one component of
the area matched a node of the tree, with a line naming the tree and the `(Cluster, sheet)` keys its nodes
wait for; two nodes of one Cluster matching one component are reported by name and left unmatched rather
than guessed.

**A cell's own copper is given BACK to the cell** (2026-10-23, plan
`plan_2026_10_23_internode_without_cell_copper`; a PLACE pass added 08.11, plan
`plan_2026_11_08_internode_cell_copper_by_place` — its §2 added the shifted key and the layer): the
classification is still pad-to-pad, and every INTERNODE piece then loses the copper a CELL's record
owns — by TWO proofs that never overlap, and the rule itself lives in one module,
`kicadstamp/cell_copper_place.py`. First the registry KEY, the same ownership «Select cell» uses. A key
is proof ON ITS OWN: the piece it found is given back whatever its layer or net — copper moved to the
other side keeps its uuid and is still the cell's. Then the PLACE, asked for every record slot that has
NO live key **or** whose keyed piece does not STAND AT the record's place: reading a cell SHIFTS the
record numbers, so a key may point at a neighbour's piece (measured on HP-Power-v099, `dcdc24p15n5` on
SW A: 15 such keys, `track|17` leading to a GND_24V piece while SOURCE lay at its own place and kept
being selected). «At the place» means the XY inside the cell frame at `RIGID_TOLERANCE_MM` **and** the
copper LAYER: the record's own `layer`, else the cell's, mirrored through the frame's own mirror
(`utils.layers.mirror_layer`: F.Cu ↔ B.Cu, an inner layer unchanged) and compared as `layer_to_str` — a
via has no layer. That mirror is never the FIT's choice: `cell_frame_from_live` is handed the cell's own
layer (`cell_layer`), so a cell of two parts — where a fit cannot tell the two sides apart — still gets
the side the instance PHYSICALLY stands on. The net gate is still the lenient `same_net` of the select
door, and a layer nobody can read on either side accuses nobody (the same leniency a missing net gets).
A slot whose keyed piece
DOES stand at the place is not asked by place at all: the key already gave that piece back, and asking
again would let it take a neighbouring piece inside the tolerance. A non-rigid (or unmeasurable) frame
gives nothing by place; the Log says so ONCE per cell, and ONLY when that cell has slots with no live
key — with every key live the place cannot be checked and there is nothing to refuse. The reason the
second pass exists was measured live (08.11): the registry writes a key only on REDRAW, so a cell that
was READ and not yet redrawn has no key at all and handed 20 of 83 pieces to the inter-node classifier —
across `dcdc24p15n5`, `driver` and `spoke_signal`. The place pass only READS: the strict Subtract door
and the registry write are untouched. Both doors — «Select inter-node copper» and the re-read — run the
SAME step, so they keep agreeing; a piece that is cell copper ENTIRELY is neither selected nor written
and is COUNTED instead. The Log line says how many tracks/vias went back to cells, how many pieces came
back by PLACE (a missing key, or a key pointing at another piece), how many pieces were cell copper
entirely, and how many record SLOTS were not given back at all — neither a live key nor a piece of their
own net and layer at their place. A slot whose place holds a piece already given to another record is
ANSWERED and is not named as missing, and the count is a set, so it can never go negative.
The copper is read from the WHOLE board even when the area is a selection, and the profile is a REQUIRED
argument now: `None` means "no profile", and then nothing is subtracted — said out loud, never silent.

**«Select cell» finds the copper of a record NO tree places** (2026-11-04, plan
`plan_2026_10_28_entity_outside_trees_in_place`; Denis, 28.10: "a cell must be read, re-read and find its
copper whether the record stands in a tree or not"): an `entities` record that no tree node places is
materialized AT ITS LIVE PLACE for the read — the pose AND the role map come from the live cluster of its
own cell (`kicadstamp/live_cluster_frame.py`), so the redraw planner produces its copper instead of the old
"the redraw planner produced no copper … registry only: 0". Two doors arm the branch, both DRY runs:
«Select cell» and «Subtract selected copper» (`ApplyPipeline(in_place_entities=True)`; the flag is refused
unless `dry_run=True`). A record a tree DOES place is decided by the tree, byte for byte. A record that
cannot be read live — no cell or cluster, a cluster that is not a rigid copy of the cell, a record whose
`mirror` disagrees with the board, or a cell that could only be identified by the user's selection — is
skipped with ONE visible Log warning naming the reason, and its neighbours still materialize. A real Apply
that would move components or write copper for such a record is a SEPARATE decision and is not part of this
branch.

**The re-read also follows `kind "module"` nodes, and a NEW record is anchored on the side it redraws
from** (2026-10-05, plan `plan_2026_10_05_tree_reread_modules`): the tree's nodes include the nodes of
every embedded module tree, a node is `(Cluster, sheet)` rather than a label (two channels reusing one
Cluster tag are two nodes), and a bridge's record anchors on the channel end — whose sheet and cluster
narrow the DAC role to one footprint — while the FPGA end resolves by its own unique role. A NEW piece
with a Role-less pad or no node-bearing pad is skipped with a Log warning, never a fatal.

**A piece between clusters that SHARE a role is captured by the anchor search's SECOND tier**
(2026-10-15, plan `plan_2026_10_15_internode_power_copper_anchor`): power copper (+5V, +3V3_STM32) between
clusters that every one of them calls `C_IN_BULK` — plus a pad of the tree's own node — used to be skipped
forever, every candidate anchor failing with "no pad of the piece anchors the record", because an element
at another cluster's `C_IN_BULK` narrows (under the anchor's own sheet and cluster) to the anchor's OWN
capacitor, never to the one the element touches. The anchor search now has a second tier, and it runs ONLY
where the first found no candidate at all: the anchor must still resolve to itself, while an element that
cannot name the footprint it touches is written with the ANCHOR's pair. That is legal because the whole
piece is ONE net — exactly how a mid-chain via has always been written — and at apply every element of the
record resolves on that one net. Everything the first tier captured before is captured byte-for-byte
identically, the mid-chain via's fallback and the "anchor on the side it redraws from" rule included; a
piece whose roles resolve nowhere stays skipped with the same Log warning. A REFRESH of a record written
by the second tier is bounded the same way: an element that cannot name its own footprint takes the
RECORD's own anchor pair — never the piece's first pad, whose role may resolve, under the record's sheet
and cluster, to a THIRD component on another net. An update can therefore never put the copper on a net
the piece does not touch (a record naming no anchor pad at all keeps the piece's own net name instead:
a pair that cannot be verified is not invented).

**Tools → Trees → Copper** (2026-10-07, plan `plan_2026_10_05_tree_reread_modules`) gathers everything
about the CURRENT tree's copper in one place: **Reread inter-node copper**, **Read extra copper from
selection** (2026-11-10, plan `plan_2026_11_10_extra_copper_by_selection` — the third owner: it turns the
pieces of the SELECTION the classifier leaves alone — a dead end from a node's pad into a pour — into
`net_traces:` records with `category: extra`; the SAME builder the re-read uses, one Log line per refused
piece naming its reason, the selection read on the worker, no board write; it writes ONLY by selection —
an EMPTY selection is one refusal line, never a board-wide sweep), **Select inter-node
copper**, **Select recorded inter-node copper** and **Whose copper is this?** (the last two moved here with
the reread; the actions themselves are unchanged). The same item sits in the tree ROOT's context menu and
acts on THAT tree, never on the active tab.

**Copper inside a module belongs to that module, and a record's name carries its channel** (2026-10-05/07,
same plan): copper between two own nodes of ONE embedded `kind "module"` tree is that MODULE's copper — the
module's own tree re-reads it — so the parent leaves it alone and reports it as `module` in the Log; only a
piece with two nodes of DIFFERENT owners (or two of the parent's own nodes) is the parent's INTERNODE
copper. A NEW record whose node came through a module is named after the channel
(`pa_en__dac_buf_channel_0__fpga`), and the anchor's role check is cached per run, so a re-read no longer
floods the Log with `role_narrowing` lines.

**Select inter-node copper** (2026-10-07, same plan) highlights on the board exactly the copper a
WHOLE-BOARD re-read would take — the SAME classifier both paths run (one place, so they cannot disagree) —
and names the pieces it left alone by verdict, or, when it took none, what the tree's nodes expect. It is
READ-ONLY: a selection, no config, registry or board write, no dialog, the outcome in the Log. **Select
recorded inter-node copper** highlights the live copper of every `net_traces:` record the tree references,
through the same matching the node's own "Select copper on board" uses; records whose copper is not on the
board are named. After a whole-board re-read both select items highlight the same copper — a difference
means the copper was not re-read, or a record is stale, and each Log line carries the numbers.

**Tools → Trees → Copper → Whose copper is this?** (2026-09-12, plan
`plan_2026_09_12_select_copper_by_record`) answers the reverse question: which `net_traces:` records own
the copper you have SELECTED on the live board. It is READ-ONLY — it reads your selection and never
changes it (answering a question by destroying the question would be wrong) — runs on a worker, and
reports in the Log, never a dialog. The search has two tiers, and the Log names the one that identified
each piece: **by registry** first (the registry stores the uuid of every piece KiCadStamp placed, so the
answer is exact and needs no anchor), then **by geometry** (the same `track_matches`/`via_matches`
predicates `apply` uses) for hand-drawn copper the registry has not adopted yet — "by geometry" therefore
means "apply has not seen this copper yet". Copper belonging to no `net_traces:` record is reported
separately: that is a USEFUL answer, not an error — it means the copper is free to capture. Copper owned
by another mechanism (a rule/cell) is named as such, and a registry identity with no record in the config
is surfaced rather than invented. When an identified record is a tree node, that NODE is selected in the
Trees dock (the copper selection is left alone). If nothing is selected, the Log says so and nothing else
happens.

The other direction — highlight a record's copper — is the contextual **Select copper on board** on a
`kind="net_trace"` node, and the NetTraceDock's **Select on board** button (see the Net traces section):
READ-ONLY (selection is editor UI state, not a board edit). It reports how many of the record's expected
pieces were found, which tier found them, how many are missing, the reason when the anchor does not
resolve, and an explicit note that the previous selection was replaced — "not found" is a normal answer
with its reason, not an error.

**Tools → Config → Extract cluster (by selection)** (2026-09-03; it was ALSO, as a duplicate, in
Tools → Trees until 13.10 — plan_2026_10_13_trees_menus_cleanup) is the NARROWER sibling of
**Extract tree...** for the case where you want ONLY one fully-selected Cluster as a standalone, flat
Entity (+ its Cell generated from the cluster's own selection when it doesn't exist yet) — with NO
tree node, NO anchor and NO `net_traces:` capture. It uses the SAME cluster detection as **Extract
tree...** (a fully-selected Cluster = all its board components in the selection, matched by Cluster
tag + sheet), then shows a small single-cluster modal dialog: pick the Cluster, and the Entity name
is prefilled — auto-derived when new (editable, with the usual duplicate-name validation), read-only
when an Entity for this Cluster + sheet already exists (reused, never duplicated). On OK the Entity
is written to the root config's `entities:` (and the new Cell to `cells:`) through the same
`config_writer` chokepoint; the Config tree refreshes immediately. An Entity stores no position, so
placing this one (a manual tree node, a `tree_instances:` template, ...) is a separate, later step —
"Extract cluster..." never writes a position. The entry sits next to "Edit Cell..." in Tools → Config
and is the ONLY one since 13.10 (the duplicate Tools → Trees entry was removed —
plan_2026_10_13_trees_menus_cleanup).

Since 2026-10-20 (plan `plan_2026_10_15_extract_and_read_paths_cleanup` Ч3) the flow lives in
`gui/extract_cluster_flow.py` and the BOARD is read only on a worker: `run_extract_cluster_worker`
builds its OWN board adapter (create + one `refresh_board()` + `close()` in `finally`, like
"Select cell on the board"), re-reads the config fresh, and hands back plain data (the Entity dict, the
cells it generated, whether the cell is new). The UI half only checks, shows the dialog and WRITES the
config. The flow's nine former modal windows are now Log lines with the same wording — Not connected /
Set the project root / no fully-selected Cluster as warnings, a failed config load and a failed save as
errors, "already exists … reused" and "saved to …" as info — and a worker failure (a dead socket, where
nothing was read at all) says "Failed to extract the cluster: …". That move also took `gui/dock_hub.py`
down from 3067 to 2925 lines and the board-door census from 24 suspects to 23.

The new Cell's origin is picked AUTOMATICALLY by default (the cluster role present exactly once).
Since 2026-09-04 (plan `extract_origin_pad_restore`)
the same dialog offers an OPTIONAL "Override origin (Role/Pad)…" checkbox to override it by hand:
the Role picker is pre-filled with the roles of the currently selected Cluster, and an optional Pad
narrows the origin to that specific pad — the same pad-origin picker the retired Extract dock had.
Unchecked = today's automatic behavior unchanged.

The main menu's **Tools → Place thermal vias...** (2026-09-01) and the Config tree context menu's
"Add thermal via pad..." (plus a click on a `thermal_via_arrays` leaf) open the standalone
(non-modal) **Thermal via** dialog — a fresh blank form for "Add ...", the entry pre-loaded for a
leaf click. It hosts the same form as the old Detail-dock page: pick the anchor (ref/role + cluster,
or a named Point), pad, net and grid geometry, then **Redraw** to place the vias on the live board
(ApplyPipeline `only=[name]` — the dialog stays open for iterative tuning) and **Save** to write
the `thermal_via_arrays:` entry (auto-closes the dialog on success).

**Origin**/**Net aliases**/**Net template role**/**Sub-placements**/**Existing** below live in a
tab widget (2026-08-04: previously stacked in one long column, whose minimum height was the SUM of
every section's own — the dock couldn't shrink below that even when most of it didn't apply right
now). A `QTabWidget` only sizes for the current page, so the dock resizes freely; **Net template
role**'s and **Sub-placements**' tabs are hidden outright (not just their content) until they
actually apply. Since 2026-08-31 nets are auto-derived at extract (a role's `net_template` is
written from its own non-rule pad nets — see below), so the **Net aliases**, **Net template role**
and **Existing** tabs are hidden by default too (profiles/cells are picked from the Config tree);
the **Show advanced net settings** checkbox reveals them for manual overrides.

- **Write target** — a successful extraction writes the Cell into the project root file's `cells:`
  section (and, with "Also save as extract_profile", the profile recipe into that same file's
  `extract_profiles:` section). The former Cell-file/Profile-file/Placer-file dropdowns are gone
  (2026-08-21): everything the Extract dock produces now lands in the one root file.
- **Cell name** — defaults to the current selection's Cluster, slugified (`PWR/DAC0` →
  `pwr_dac0`), if nothing's been extracted from this Cluster before; if an existing Cells/
  Extractor key already matches, that wins instead. Never overwrites something you've typed.
- **Origin** — Bounding box (default, lower-left corner of the selection) / Component role (+
  optional pad, and — 2026-08-31 — optional **Cluster**/ **Sheet** to narrow an ambiguous role
  that lives in several Clusters/Channels) / Via net.
- **Net aliases** — a `QTableWidget` (2026-08-06, previously a hand-rolled grid — Denis: "у нас в
  экстракторе net-aliases, не таблица"), one row per net found on the selected components' pads.
  Rows themselves aren't user-added/removed — the net set is dictated entirely by the current board
  selection and rebuilt on every selection-watch tick; only the **Alias** cell within each row is
  editable. A non-empty alias becomes a `{PLACEHOLDER}` in the written Cell (feeds `params:` for
  round-trip resolution — see [docs/config.md](config.md) on `net_template`/`params`). (The per-row
  **"Chain net (null)"** checkbox — it wrote `net: null` so a spoke-placed cell inherited the enclosing
  Chain's net — was removed on 2026-10-11: `net: null` is a fatal at apply now and the `chains:`
  section itself is retired, see [docs/config.md](config.md).)
- **Net template role** — appears only when a component's pads touch **2 or more distinct non-rule
  nets** (a bridging part — inductor, ferrite bead, fuse spanning two rails). Since 2026-08-31 the
  role's `net_template` is auto-derived — the first (by sort) net that is aliased (parametrized),
  or the first non-rule net as a literal otherwise — so extraction is no longer blocked by default
  and this tab is hidden; it only appears (when the advanced setting is on) so you can override the
  auto-default with a manual pick.
- **Sub-placements** (2026-08-25) — appears when an area-select sweeps up an existing,
  already-extracted top-level `clone_placement` (e.g. a PIF power-filter) together with the new
  cell's own components. Instead of copying that placement's geometry **flat** into the new cell
  (which would silently desynchronize the copy from the original placement the moment either is
  re-placed on another channel), the dock detects it: for every top-level `clone_placement` in the
  Placer file's config it resolves the placement's live board items (via the same
  `resolve_clone_board_items` the Re-extract feature uses) and checks whether the WHOLE set is
  covered by the current selection — only a fully-covered placement is a candidate (a partial
  overlap is probably a geometric coincidence and stays on the old path). The tab lists each
  candidate (placement name, its cell, how many components/vias/tracks matched) with a checkbox
  **on by default**; extracting with it checked writes the placement as a `clone_placements:`
  reference into the new composite cell (`name`/`cell`/`xy`/`rotation_deg`/`mirror`/`layer`, xy
  = the placement's world origin converted into the new cell's local frame) and **excludes** its
  board-items from the new cell's flat `components:`/`vias:`/`tracks:` — the same geometry is
  never both referenced and copied. Unchecking restores the old flat behavior. With the Cluster
  filter on, a fully-covered placement's own via/tracks are no longer silently dropped by the
  registry filter (they become part of the reference); foreign/partially-covered placements are
  still dropped as before. A selection covered ENTIRELY by Sub-placements is a legitimate
  **pure-composite** extract: the new cell gets only `clone_placements:` (empty flat lists) and
  the flat extractor is skipped. The cell's origin (bbox/component-role/via-net) is always
  derived from the FULL pre-exclusion selection, so the Sub-placement `xy` and the flat geometry
  share one coordinate system even when the origin component itself belongs to an excluded
  Sub-placement.
- **Existing (click to reuse a name)** — two lists (Cells/Profiles) read from the currently
  assigned files. Clicking an entry reuses its name outright and pulls its saved net aliases,
  net-template-role picks, and origin settings back into the form (matched by alias, not by the
  literal net text, so it still works when reusing a profile for an analogous Cluster on a
  different rail — e.g. `+2V5` vs `-2V5`). Also happens automatically when the current selection's
  Cluster slug matches an existing key.
- **Also save as extract_profile** — additionally writes a replayable recipe (name/output/params/
  origin/net_template_role) into the Extractor file's `extract_profiles:` section, so the same
  extraction can be re-run later from the CLI (`kicadstamp_cli.py extract --profile <key>`)
  without retyping the alias mapping.
- **Re-extract from current board state** (2026-08-25) — for an ALREADY saved Cell/extract profile:
  pick it in the **Existing** lists, then pick the **Placement** (the `clone_placement` whose
  `cell:` is that Cell) in the combo, and the dock re-captures that placement's live components +
  registered vias/tracks straight from the board and re-writes the Cell — no manual re-selection in
  pcbnew. The combo lists every `clone_placement` referencing the picked Cell; the button stays
  disabled when no placement uses that Cell (a bare Cell never placed through a `clone_placement`
  has nothing to re-extract from). Everything else (origin/net aliases/`raw_selection` recipe from
  the saved profile) is reused unchanged — only the source of the extracted items differs.
- The extracted Cell and its profile recipe are both written into the project root file, so the
  root file is immediately ready to use what was just extracted (no separate `include:` wiring).
- **Root-sheet clusters (2026-10-14, plan_2026_10_13_root_sheet_clusters).** A Cluster standing on
  the **root sheet** of the schematic is extracted like any other: a symbol on the root sheet has
  NO sheet above it, so its sheet chain is EMPTY, and that emptiness is now the instance's identity
  instead of the old "the sheet did not resolve" refusal (which is what made "Extract cluster"
  answer with a "check that the schematic files cover this footprint's sheet path" line for e.g.
  four `MOUNTING_HOLES` mounting holes). The root instance's identity is written as `sheet "/"` on
  the Entity — the ONE marker of the root sheet (`kicadstamp/sheet_names.py:ROOT_SHEET`), which also
  keeps a same-tagged cluster on a SUB-sheet a DIFFERENT instance: the two never take each other's
  components, in extraction, in "Select cell", in the read and at apply. The display says
  `(root sheet)` (the Entity page's Sheet field, the instance picker's rows); an ABSENT `sheet`
  keeps its old meaning — "not set", no narrowing. The old `REASON_SHEET_UNRESOLVED` message now
  appears only for a genuinely unresolved uuid (a chain entry the sheet dictionary cannot name).
  The marker's value is RESERVED (KiCad does not allow `/` in a sheet name): a sheet that carried
  it anyway is reported ONCE in the Log, and cannot be addressed by its own name. An OLDER version
  of the program does not know the marker — it takes nothing foreign (extraction refuses, the role
  resolution refuses on the ambiguity; only "Select cell" may widen to the whole cluster) — and the
  profile format is deliberately NOT bumped, so **update the code on every machine BEFORE opening
  such a profile**.

## Instance address of a component (2026-11-23, plan_2026_11_23_nested_clone_sheet_instances)

A component's `sheet` address is the **shortest chain prefix whose sheet file occurs exactly
once** under it, written as those names joined by `/`. Clones standing at the root
(`Channel_0/DAC` → `Channel_0`) or a sheet that occurs once keep the SINGLE name they always had:
the answer changes only where the old "first named segment" rule merged different instances. The
live case: `ISO In` occurs once and hands its file to `Signal In A` and `Signal In B`, so the two
copies are `ISO In/Signal In A` and `ISO In/Signal In B`; before, both were `ISO In`, and a
selection of one copy was honestly refused as "selected 6 of 12".

- Every door that groups a selection by instance ("Extract cluster"/"Extract tree", the Cell
  read, "Select cell", explode, the mount rebase, `tools/check_placement.py`) asks the ONE
  function `kicadstamp/sheet_names.instance_sheet_of`; the counts come from the walk of the
  profile's `root_sheet`, never from `schematic_files`.
- A multi-segment address works everywhere a sheet is compared (`entities.sheet`,
  `anchor_sheet`, `Board.select(sheet=)`, role narrowing): it matches when the chain **starts**
  with those segments, while a single name still matches any segment. The sheet combos list the
  full addresses, so `ISO In/Signal In A` can be PICKED, not only typed.
- "Create entity" and "Add entities" offer every nested clone as its OWN instance (their
  candidates are grouped by the instance address, and the form's sheet list carries the full
  addresses), so the second copy is made an Entity exactly like the first.
- Without a hierarchy (no `root_sheet` in the profile, or any file of the tree missing) the old
  first-segment answer is used as a whole, and the Log says ONCE
  `sheet hierarchy: <file> not found — instances fall back to the first sheet`.
- An OLD address that now names several instances (e.g. `entity SIG_IN: sheet "ISO In"`) still
  loads and behaves as before; the Log carries ONE yellow line per such record naming both
  instances, so the profile can be pointed at one of them.
- Imprint: "the same instance" is decided by the same prefix rule, so a region recorded on
  `Channel_0/DAC` and placed by an Entity saying `Channel_0` stays IN PLACE. Moving a region
  INTO a nested clone is refused with one red line — the net remap knows only top-level sheets.

## Placer

**Placer dock REMOVED (2026-10-13, plan_2026_10_08_remove_placer).** A placement is
now an **Entity** (the "what") + a `kind="placement"` **tree node** (the "where") —
see [Trees](#trees) and [Cells](#cells). The nested `Cell.clone_placements:` is a
DIFFERENT, LIVE mechanism (also under Cells). History is in git.

## Entity mode (PlacerDock, 2026-08-30)

The Entity/Placement split (phase 5.2) added an **Entity** source to the Placer dock. Picking an
Entity (from the whole `include:` graph) loads the `entities:` record into the form — **Source**
edits the "what" (Cell/Nets/Params/Cluster/Sheet/... — electrical and identity fields; there is NO
position section here, an Entity never carries `xy`/anchor/rotation), and the **Origin** tab edits
the position, which is written into the `trees:` node that places this Entity.

- **Save (Entity)** — validates and writes the `entities:` record through `upsert_entity` into the
  file the Entity actually lives in (an Entity in an included file is updated in place, never
  duplicated into the root). The merge preserves the electrical fields (`nets`/`net_overrides`/
  `refs`) even when the form cleared them (2026-08-30 merge-preserve fix).
- **Origin (Entity)** — the same position widget as the ClonePlacement path (Absolute XY / Anchor /
  Point). Saving calls `upsert_entity_placement` (`kicadstamp/config_writer.py`): it finds the tree
  whose anchor matches the picked origin (or creates a single-node tree named after the Entity) and
  writes/updates the `kind "placement"` node whose `ref` is the Entity name. A status label reports
  "Placed under tree …" or "Not placed — set an origin to place it." (no tree node yet = legitimately
  not placed).
- **Tabs** — in Entity mode the Placer's Nets/Net overrides/Refs tabs are hidden (they moved to the
  **Tools** dialog, next section); the legacy Cell/ClonePlacement mode keeps them.

## Tools (Nets / Net overrides / Refs, 2026-08-30)

Phase 5.3 moved the Entity's three electrical editors OUT of the Placer dock into the **Tools** form
(gui/docks/tools.py). Since 2026-09-01 (plan `plan_2026_09_01_tools_dialog_and_entity_roles.md`)
this is a standalone **non-modal dialog** (not a Detail-dock page): open it from the main menu's
**Tools → Edit template...**, or by a **double click** on an **Entities** leaf in the Config tree
(which loads that Entity into the form — a single click on an Entities leaf keeps switching the
Placer into Entity mode). The dialog auto-closes after a successful edit.

- **Nets** — `role → net` (Params stays in the Placer's Source tab — both feed the same by-nets
  role resolution).
- **Net overrides** — `resolved net → override`.
- **Refs** — `role → explicit refdes`.

The dialog is Entity-targeted exactly like the Placer's Entity mode: pick an Entity (graph-wide),
edit the three dicts, each row write validates through `load_entity` and writes back via the same
merge-safe `upsert_entity` into the Entity's own file — so the Tools dialog and the Placer's
Source/Origin edit the same record without clobbering each other. Since 2026-09-01 the **Role**
combos are scoped to the picked Entity's OWN cell components (`entity.cell` →
`cell.components[].role`, the same chain as PlacerDock's Cell mode) and the **Net/Override** combos
are fed from the live board's net names (`refresh_known_nets`, the same ~2s poll as the Placer's own
tabs) — previously these combos were empty free text.

## Project

**Project** (2026-09-01, plan `project_settings_dialogs`) is a standalone **non-modal dialog** —
open it from the main menu's **File → Project...**. It hosts the whole RootMetadataDock widget
(displayed "Project" since 2026-08-05, Denis: "давай не root, а project"; the panel underneath is
still called RootMetadataDock in code, since it edits the project's ROOT config file, same concept
the Config tree's "Open Root file..." uses). Open/New/Recent moved INTO this dialog too (2026-09-01)
— and since 2026-09-24 the File menu carries **Project...**, **Create Project...** and the
**Recent project** submenu back alongside Save, Discard, Close and Quit; the `Ctrl+O`/`Ctrl+N`
hotkeys stay app-wide regardless of the dialog's visibility. Opening accepts **`*.sexp` only**
(2026-09-24): the dialog filter offers nothing else, and `set_root_file` — the ONE door every path
into the project goes through — refuses anything else, because "Recent", restore-on-startup and a
hand-typed path never see the filter. Files a root `include:`s are NOT affected: a profile may still
include its legacy `scheme_lists.json`.

Edits the project's root-config-only scalar keys: Layer/Place components/Skip existing components,
the **KiCad project** (`*.kicad_pro`) picker and the read-only schematic-sheets list (all shown
above the tabs, as general project settings), then a single **Via** tab (the four
`via_search_*`/`via_keepout_clearance_mm` fields).

The **Files** tab (registry_path/track_registry_path/log_file/operation_log_dir) was removed
2026-09-11: all four have a computed default next to the config file and every consumer creates the
target on demand, so the tab was redundant. The keys stay valid in the config file — the dock just
no longer writes them.

The **Schematics** tab was replaced the same day by the KiCad project picker: `root_sheet` is
derived from the picked `*.kicad_pro` (same directory/basename, extension `.kicad_sch`), and the
**Reload schematic sheets** button walks that hierarchy and REPLACES `schematic_files` with the
reachable files (relative to the config), also clearing `schematic_dir`. Nothing is recomputed
automatically — only the button does it.

Since 2026-09-18 the panel also carries the **Role/Cluster source** switch (`role_cluster_source`) —
a PROJECT setting, which is why it lives here rather than in the GUI's own state file: a GUI-only
switch would be invisible to the CLI, and one profile would then resolve differently in the GUI and in
the CLI. **Registry** (the default) means our own override store — `overrides/<config-stem>.fields.json`
next to the copper registries, written by the "Refs" tab and fieldstool — wins over the live board
**always**, not only when the board is empty: a role typed in KiCadStamp takes effect without being
written to the board or to the schematic, and Update PCB from Schematic (F8) stops overwriting the
values that were not applied yet. **Board** restores the pre-2026-09-18 behaviour exactly. Picking
"Board" is announced in the Log — the stored values keep existing but stop taking effect. The key
itself is documented in [docs/config.md](config.md).

Always targets the project's single root file — the one opened via "Open Root file..."/"Create
Project..."/the Recent dropdown inside this dialog — regardless of which included file is currently
browsed in the Config tree. Browsing into an included file does not retarget this panel: these
fields are only valid on an actual root (an included file setting any of them is fatal at load — see
[docs/config.md](config.md)), and a project only ever has one.

Since 2026-09-04 (plan `root_metadata_path_defaults`), the four path fields
`registry_path`/`track_registry_path`/`log_file`/`operation_log_dir` show their COMPUTED default
(for the currently open root file) as a grey placeholder while left empty — nothing is written to
the config unless you actually type a value. Those defaults now point into SUBFOLDERS next to the
config instead of beside it: `registry/<config-stem>.registry.json`, `tracks/<config-stem>.tracks.
registry.json`, `logs/actions.log`, and `operational/` for the `operation_*.json` undo logs. Config
backups made on Save live in a hidden `.history/` next to the root config.

For a project created with **Create Project...** the three stem-derived names above follow the
DIRECTORY name, because the config itself is `<folder>/<name>/<name>.sexp` — and that dialog also lays
out the five directories (registry/, tracks/, logs/, overrides/, operational/) inside the new project
(2026-09-24). An EXISTING profile is never
renamed to match: the stores on its disk are named after its own `config.sexp` stem, so renaming that
config would make `registry/<stem>.registry.json` point at a file that is not there — the registry
would read as EMPTY, and the next redraw would double the copper already on the board.

## Points

Edits a named `points:` entry (see [docs/config.md](config.md) on the Point schema) — a reusable
anchor other `anchor_point:` references (Placer's own Point origin mode, ThermalViaArrayConfig)
point at by name. Added 2026-08-05 after noticing how closely Point's own shape already matches
Placer's Origin widget.

Since 2026-09-01 (plan `plan_2026_09_01_points_dialog.md`) this is a standalone **non-modal dialog**
(not a Detail-dock page): open it from the main menu's **Tools → Add point...**, from the Config
tree context menu's "Add point...", or by a **double click** on a `points:` leaf in the Config tree
(which loads that point into the form — a single click on a points leaf does nothing). The dialog
hosts the same live form as the old Detail-dock page; it auto-closes after a successful Save.

- **Origin** — **Absolute XY** / **Anchor (ref/role)**, now including a **Sheet** field (Denis:
  "нужен anchor_sheet в этой панели") — a searchable combo autocompleted from the project's
  schematic files, not a whitelist — alongside Ref/Role/Pad/Anchor cluster / **Point** (chain to
  another point by name — this field IS autocompleted, from the current file's own `points:` keys,
  closing the "points:-name autocomplete" gap the Placer section above still has for its own Point
  field) / **Board origin** (added 2026-08-06, Denis: "точка 0,0 -- это левый верхний угол листа,
  никак не origin" — reads the board's own LIVE origin marker via kipy instead of a guessed-at
  literal: **Drill/place**, the auxiliary axis drill/position files are always relative to (and
  Gerbers optionally, via their own plot-dialog option), or **Grid**, visual-only, Place > Set Grid
  Origin).
- **Shift X/Y** — flat mm offset on top of the Anchor/Point/Board-origin base (not available on
  Absolute XY — there, just edit the coordinate directly).
- **Resolve** — computes where this point (and whatever it chains through) resolves to RIGHT NOW,
  without writing anything or moving anything on the board (a Point has no physical effect of its
  own, unlike Placer's Redraw) — shows the literal X/Y in mm, and, if it resolved through a live
  footprint, selects that footprint on the board (the same highlight the Components tree's own
  click-to-select already uses). An unrelated OTHER point in the same file that's currently broken
  is silently skipped rather than blocking this preview — deliberately more lenient than a real
  `apply` run's all-or-nothing config validation. Sheet-based narrowing is not yet wired into this
  preview specifically (it needs the project's `schematic_dir`, a second file dependency this first
  pass deferred) — Sheet is still saved correctly for a real `apply` run, which does build that
  narrowing properly.
- **Point circles** (2026-09-11, plan `plan_2026_09_11_points_markers.md`) — Resolve ALSO draws the
  point as a marker circle on the overlay user layer (the **Settings → Board overlay** layer,
  `User.Drawings` by default; the colour is the LAYER's), so a bare xy point — the one case with no
  footprint to highlight — becomes visible on the board. The circles belong to the SAME keyed owner
  as the cell-anchor overlay (`gui/overlay_markers.py`, key `point/<name>`): resolving the same point
  again MOVES its one circle instead of stacking a second one. **Show all points** is the single
  toggle for the whole flat list — it draws a circle for every point that resolves (a point that does
  not resolve is skipped with a Log line naming it, never cancelling the rest) and, on the second
  press (the label then reads **Hide all points**), drops the whole `point` namespace; the label
  always follows what the map actually owns, never a separate flag. Without a live board the button
  only writes a Log line — no dialog. Circles are pure visualisation: nothing is written to the
  config, renaming a point here (or switching the project root) removes its circle, and a circle left
  behind by a point deleted in the Config tree is an orphan the owner's reconcile reports on the next
  connect.
- **Read from board** (2026-09-12, plan `plan_2026_09_12_point_read_from_marker.md`) — a circle is a
  real KiCad graphic, so it can be **dragged with the mouse** in the PCB editor: move it where the
  point belongs, press **Read from board**, and the form is filled from the circle's new centre (read
  back through the same keyed owner the cell-anchor editor's own "Read position" uses). WHERE the
  number goes depends on what the point IS, never on the panel's own mode: a literal-xy point gets its
  **xy replaced** (the dragged position IS the new literal), an anchored point (Anchor/Point/Board
  origin) gets its **Shift X/Y recomputed from the base** — `dragged − (resolved − old shift)` — so
  reading twice never makes the point creep, and a shift is never written on top of an `xy` (that
  combination is fatal in the schema). The button only FILLS THE FORM: nothing reaches the config
  until the usual Save, exactly like every other field here. No circle for this point yet, or the one
  on the board was deleted in KiCad → one Log line telling you to Resolve first (the read never draws
  a circle silently — you must see where the numbers came from); no live board → one Log line, no
  dialog. The read goes to the board on a worker, never on the UI thread.
- **Save** — writes into the project root file's `points:` section (a dict keyed by name, unlike
  Placer/Thermal via's list-of-dicts sections — an existing name is replaced in place, not
  duplicated).

## Chains — REMOVED (2026-10-11)

The **Chains** category, its nested anchor → chain → pad tree and the whole chain/spoke editor
(Net/Origin/Spoke tabs, the spokes table, **Add spoke...**, **Redraw chain**, **Redraw spoke**,
**Bulk set Cell for net...**, **Delete net...**, **Extract spoke...**, the chains-navigation QView,
the per-net **"Chain net (null)"** checkbox and the per-run `isolate_spokes` map) existed only for
the `chains:`/spoke mechanism. That section is retired — a config that still carries it is REFUSED
while its text is parsed (see [docs/config.md](config.md)) — so the dock, the navigator and every
action above went with it (Ч2-2/Ч2-3, commits 9cda2711..52b3134c). A cell is placed through
Entities / Trees / Placer, and **Extract cluster...** is the way to a cell.
## Net traces

**UPDATE 2026-11-15 (§0 of plan_2026_11_10_extra_copper_by_selection):** a board SELECTION narrows
the COPPER only — the pad boundaries of an inter-node re-read are always the whole board's
(`kicadstamp/reread_area.py`, ONE owner for the re-read and for «Select inter-node copper»). Before,
selecting copper and then re-reading handed the classifier zero pads: every unit read as UNMOORED
and every record as «not found». A record whose pads the selection does not touch is now reported
as «not in the selection: N record(s) — not checked» and is NOT marked stale; «not found» means its
pads were in the read copper and the copper itself is gone. The report's first line names the area
(«area: selection — T track(s), V via(s)» / «area: whole board»), and a tree that EMBEDS other trees
says so («places module(s) … — their inter-node copper is re-read on their own tabs»). Every door
that gives a tree node its ref before the node lands in the buffer (the add-node auto-numbering and
the re-read) also asks the local-name rule, so a generated name can never collide with a mount's or
a copper container's.

**UPDATE 2026-11-29 (И1 of plan_2026_11_29_internode_select_reread_context):** the area's own
copper is not the whole story. «Select inter-node copper» subtracts the CELL copper from what it
highlights, so a re-read over that selection used to split a path whose middle was gone — the pads
behind the subtracted piece were unreachable, the signature shrank and links came out
`stub`/`cluster` (live: HP-Channel-v099 / Switch_A, 19→13 pieces). The tree's cell copper now
joins the split as CONNECTIVITY CONTEXT — ONE ownership map per run (`area_context` in
`kicadstamp/internode_cell_copper.py`, the SAME registry-key/PLACE map the subtraction uses) — so
the path is whole and the signature complete, while a record's geometry is ONLY the selected
pieces. An unselected FREE bridge is never context (the area is not widened), a pad still
terminates a unit, a whole-board pass is unchanged, and a selection made only of cell copper is
counted as cell copper entirely rather than recorded.

**UPDATE 2026-11-15 (§0.1, the acceptance of that commit):** the «not checked» test asks whether the
read copper really touches one of the record's pads — it used to compare a set of pad SETS with a
set of pad LABELS, so the intersection was always empty and ANY selection hid a real «not found».
The same one rule now knows BOTH bans at once: a generated name must not collide with a local name
of the tree AND not with a record name the config already holds (`taken=`). Before, the re-read
handed out a name the config already had, the report said «added», and the write dropped that record
in silence — copper lost. Such a plan is now an error (`ValueError` naming the record), never a lost
trace. The node dialog's auto-number is numbered by that same rule, from the base ref (`ref_1`,
`ref_2`, …), so it cannot land on a name some node already carries either.

Edits a `net_traces:` record (see [docs/config.md](config.md)'s `net_traces:` section) — the GUI
face of `extract-net`/`apply --only=<net>` (plan `techdocs/handoff/deepseek/plan_2026_08_21_
net_trace_dock.md`). Added 2026-08-21.

- **Net picker** — a searchable combo listing every net with COPPER on the live board, sourced from
 `adapter.get_tracks()` + `adapter.get_vias()` over the WHOLE board — NOT the mouse selection
 (this deliberately closes the GUI gap the review's finding 5 was about: the old ExtractDock
 "Origin: Via net" combo is selection-scoped; a net can now be picked by name with nothing
 selected). Pad-only nets with no copper are excluded.
- **Anchor block** — the shared `AnchorOriginWidget`, anchor-role mode with sheet/pad/cluster
 fields. `net_traces` anchors by Role ONLY — filling Ref is rejected with an explicit message.
- **Extract** — captures the picked net's live copper (whole-board search) and writes it under
  `net_traces:` in the project root file, then refreshes the Config tree. Geometry (`tracks:`/`vias:`) is
 machine-written and shown read-only by design — edit it by re-extracting, not by hand (same chain
 as `cells:`).
- **Save** — edits the controllable fields (net/anchor/retired/skip) of an already-saved record and
 PRESERVES its machine-written geometry (a Save must never silently erase `tracks:`/`vias:`).
- **Redraw** — `apply --only=<net>` for the loaded record (same `ApplyPipeline` mechanism RuleDock's
  Redraw uses), so a moved anchor re-places the captured copper live.
- **Select on board** — highlights the loaded record's live copper on the board (READ-ONLY: selection is
  editor UI state, not a board edit). It acts on the record the Config tree last OPENED (its identity),
  falling back to the form's net only when it is unique; Extract clears that remembered identity, because
  a fresh record is unnamed. The outcome goes to the Log: how many pieces of the expected ones were
  selected, the tier that found them, and a note that the previous selection was replaced.
- Clicking a `net_traces:` leaf in the Config tree loads that record into the form.

## Imprints

The Imprint feature records a real, already-routed board region as a NAMED snapshot — an explicit
list of literal refdes plus the copper that reaches their pads (see [docs/config.md](config.md)'s
`imprints:` section). Design and plans:
`techdocs/handoff/deepseek/design_2026_09_05_scheme_list.md`,
`techdocs/handoff/deepseek/plan_2026_09_05_scheme_list.md` (§5-§7) and
`techdocs/handoff/deepseek/plan_2026_09_06_scheme_list_sheet_capture.md` (5a-5c). Added 2026-09-06.
Recording/re-syncing a snapshot never touches the live board — only a tree node's Redraw does. The
Config side lives on two pages of the Config dock's right QView: the read-only **record page** (record
+ Reread) and the separate **"Place Imprint"** page that turns one record into a tree Entity.

### Recording a record — Tools → Imprints → Record...

Captures a named Imprint from the live board through a **three-tab** dialog:

- **"By sheet" (primary, the default tab)** — the WHOLE live hierarchy as ONE tree (QTreeWidget,
  Commit E): every real sheet is a checkable node — the top sheets first (Channel_0/1/2, FPGA, MCU,
  Power…), nested under their parents down to the deepest sheets. Container sheets with no footprints
  of their own (e.g. Channel_0 grouping DAC/OpAmp) are included, so the tree mirrors the schematic
  instead of a flat list of leaf paths. ALL sheets start UNCHECKED — you tick what to record. A
  node's checkbox is a BRANCH toggle (Commit D): checking a sheet turns on its whole subtree (tick
  Channel_0 → DAC/OpAmp follow), unchecking excludes the whole subtree; a parent with a MIXED subtree
  shows a partial checkbox and is itself still read (its own DIRECT footprints stay in the capture —
  only the unchecked nodes are excluded). Container paths are stored in the scope too (they add no
  refs today but keep a future Reread aware of the branch). Every node's tooltip shows its full
  "/"-joined path. The captured refs are the union of the DIRECT footprints of every sheet that is not
  unchecked. The record's frame is the captured region's CENTRE and its pivot is chosen on the dialog's
  **Pivot / Anchor** tab (below), defaulting to that centre (design_2026_09_07_scheme_list_pivot.md).
- **"By selection" (secondary)** — the pre-existing mode: the refs are the CURRENT board selection
  (shown read-only with a count), kept for irregular regions that do not line up with sheet boundaries.
- **"Pivot / Anchor" (third tab, Commit F)** — the record's pivot set AT CREATION: an x/y pair in the
  record's CENTRE-frame (mm offsets from the region centre, `(0, 0)` = the centre), defaulting to
  `(0,0)`. **Centre** writes 0/0 into the fields; **"Take from selection"** reads the CURRENT live
  board selection AT CLICK TIME (Commit G — the selection is polled live even while the modal dialog is
  open, so a component selected on the board after Record was launched is honoured) and fills x/y as
  the pivot in the centre-frame of the refs the ACTIVE source tab would record (selected component
  centre minus the recorded region's centre; needs a live KiCad connection). The recorded region's
  centre is read from the polled full-board snapshot, never from a blocking board IPC on the shared
  KiCad socket (Commit H). That snapshot, in turn, is REBUILT FIRST — on the worker thread, inside the
  same exclusive-socket long op every other live read uses — so the click cannot compute from
  coordinates frozen at connect/manual-refresh time (R.2.1,
  plan_2026_09_11_stale_snapshot_positions.md); a connection without a live board behind it keeps the
  cached snapshot, exactly as before. A BUSY socket is different: the rebuild makes one deferred retry
  and, if that is refused too, the pivot is REFUSED outright (an ERROR line in the Log) rather than
  computed from the cached snapshot — a pivot from stale coordinates is wrong geometry, not a slightly
  old list (2026-09-14, plan_2026_09_14_snapshot_refusal_dead_end.md). The dialog OK
  (Record/Re-source) STORES these fields as the new record's pivot — there is no separate Apply in the
  dialog, and OK stays disabled while the x/y fields do not hold numbers. This third tab is NOT a
  source: visiting it never changes the chosen source ("By sheet"/"By selection"), and pressing OK
  straight from it records from the source that was active before the visit
  (plan_2026_09_08_scheme_list_pivot_tab_source_tracking_fix.md).

Both tabs end the same way: a unique record name, a duplicate pre-check BEFORE the expensive capture
(a duplicate name, or a ref already recorded in ANOTHER Imprint), a worker-thread capture (never
blocking the UI) and — when the connectivity closure dropped copper that reached only excluded
footprints — a boundary-net dialog (v1: each such net is excluded as a whole connected component; the
dialog shows which outside footprint dragged each net). The new record is written to the fixed
`scheme_lists.sexp` next to the profile (auto-`include:`d on first use; a profile that already has
the legacy `scheme_lists.json` writes there instead). A **"By sheet"** record
additionally stores the CHECKED leaf paths as its `scope_sheet_paths` — the source a later Reread
recomputes the current scope from; a **"By selection"** record stores no scope. Nothing is applied to
the board. The **"By sheet"** tab also has an OPTIONAL **"Save as preset"** field: a non-empty name
stores the current checklist as a NAMED preset IN the record's `scope_presets` library (the same name
overwrites it), so a later Reread can switch back to that variant without re-recording (design §9 п.12).

### Re-sourcing a record — Tools → Imprints → Re-source...

Re-sources an EXISTING record from a DIFFERENT source under the SAME name. Reached from the record the
user right-clicked in the Config tree (context-menu **Re-source...**) or the one currently SELECTED
there (Tools → Imprints → **Re-source...**; with no selection the Tools action warns). The dialog
is the SAME three-tab Record dialog with the name pinned read-only, an explicit in-dialog warning that
the record's refs/geometry are REPLACED (every Entity already placed from the record picks up the new
geometry on its next Apply/Redraw — the sheet it currently comes from does NOT update by itself; Place
onto it too if it should follow) and an OK button labeled **Re-source**. Its **Pivot / Anchor** tab is
PREFILLED from the record's stored `pivot`, so re-sourcing a record with a saved pivot keeps that pivot
unless the user changes it (re-sourcing changes the geometry source, it does not reset the pivot to the
centre). The rewritten record stays in the file that already owns it. Re-source keeps the record's
existing `scope_presets` library INTACT: an empty "Save as preset" field leaves it untouched; a
non-empty one overwrites only the same-name preset with the current checklist.

### Rereading a record — Reread

For the record currently loaded in the record page; three entry points (the page's **Reread** button /
the record's context-menu **Reread...** / Tools → Imprints → **Reread...** — the latter two load
the selected record and run the same flow). Reread compares the record against the live board AND can
now change the record's REF SET itself, not only diff fixed positions:

- **"By sheet" record** — the current scope is recomputed AUTOMATICALLY from the record's stored
  `scope_sheet_paths` over the live snapshot (one-click Reread, no dialog): a ref that appeared on a
  recorded sheet is **added to the scope**, one that left the recorded sheets is **removed from the
  scope**.
- **"By selection" record** — the scope is the CURRENT board selection at the moment of the click:
  re-select the (possibly changed) set on the board first, then click Reread. An empty selection shows
  a warning instead of a silent diff.
- **Named presets** — a "By sheet" record carrying `scope_presets` shows a **Preset** combo on the
  record page (default "(current)" = the stored `scope_sheet_paths`, i.e. the 5c behavior). Pick a
  saved preset to compute THIS Reread's scope from ITS paths instead; Apply then makes that preset the
  record's NEW stored `scope_sheet_paths` — the `scope_presets` library itself is never rewritten by
  Apply (only Record/Re-source "Save as preset" edits it).

What changed goes to the **Log** (2026-09-20, Denis's live decision: the "What changed" dialog is
gone — Reread IS the re-read, and a box whose only useful answer is "yes" was in the way):
component(s) no longer on the board, components moved (compared in a translation-invariant way through
a transient reference recorded component, so moving one part does not report the whole frame drifting),
component(s) added to the scope, component(s) removed from the scope, vias & tracks added & removed,
new/gone boundary nets — and Reread **rewrites the stored record in its own file at once**, no
confirmation (no per-piece copper validation either). The ONE case that stops it: a recorded component
missing from the board (the record cannot be faithfully re-synced around it) — reported in the Log, the
record untouched. Nothing is applied to the board.

Reread needs a PROJECT (it writes a file): without a root it refuses with a Log line instead of letting
the writer hit a pathless one (the live ERROR of 2026-09-20: `unsupported config file extension ''`).

### The record page (Config tree → `imprints:` leaf)

Clicking a `imprints:` leaf in the Config tree opens the record in the Config dock's right QView.
Since Commit F the page is a **two-tab** page:

- **"Record summary" tab** — read-only: the `source_sheet` readout, a recorded-geometry summary, the
  **Reread** button and — for a "By sheet" record with a `scope_presets` library — a **Preset** combo
  for switching which saved checklist this Reread uses.
- **"Pivot / Anchor" tab** — the editable pivot block (Commit B1 + B2): an x/y pair in the record's
  CENTRE-frame (mm offsets from the recorded region's centre, `(0, 0)` = the centre) prefilled from the
  stored `pivot`, a **Centre** quick-set that writes 0/0 into the fields, a **"Take from selection"**
  button that reads the centre of the CURRENT live board selection and writes it into x/y as the pivot
  in the record's centre-frame (selected centre minus the LIVE centre of the recorded region —
  recomputed from the recorded components that are actually on the board; a warning is shown when some
  are missing; needs a live KiCad connection) and an **Apply** that SAVES the pivot into the record's
  owning file — a pure config write, no live board. "Take from selection" only PREFILLS the fields as a
  preview — nothing is written until **Apply** is pressed. The recorded region's centre comes from the
  polled full-board snapshot, which is REBUILT on the worker thread before the click reads any position
  (R.2.1, plan_2026_09_11_stale_snapshot_positions.md): a component moved in KiCad is honoured at once,
  still without any direct board IPC on the GUI thread (Commit H). With the socket busy the same rule
  as the record dialog's pivot applies: one deferred retry, then a REFUSAL with an ERROR line in the
  Log — never a pivot from the cached snapshot (2026-09-14,
  plan_2026_09_14_snapshot_refusal_dead_end.md).

The record itself is edited by the Pivot Apply above, by re-recording (Record...), re-sourcing
(Re-source...) or re-syncing (Reread), never by hand.

### Components of a record, and turning it into a Cell — the **Components** tab

A record is a literal snapshot: it carries the recorded refdes and their geometry, and **no roles** —
so there is nothing a pool could resolve and nothing a cell template could be built from. The
**Components** tab of the record page (named "Roles" for a few hours on 2026-09-20 — it lists the
record's components, the Role being one of their columns) is where that is fixed. It lists the record's
OWN components (in the record's order, one row each) with an editable **Role** per row, plus ONE
**Cluster of this imprint** field above the table — a cell is cloned by its cluster, so a record
carries exactly one (there is no per-row cluster column at all, 2026-09-20,
plan_2026_09_18_scheme_list_to_cell_and_capture.md Д2/Р20).

- **Write to the store** — records the roles (and the cluster) that DIFFER from the value in force into
  the project's override store (`overrides/<config-stem>.fields.json`, one atomic save, keyed by the
  component's symbol uuid). Our values win over the board's, take effect at once and survive an F8;
  **nothing is written onto the board**, and the record itself is not changed. The table needs no KiCad
  for this — it reads only the record, the polled snapshot and that file. It also needs no Role/Cluster
  FIELD on the footprint: only the symbol uuid keys a record, so an imprint whose components carry
  neither field is still recordable (found live 2026-09-20 — the button stayed grey on a table that
  looked complete). Recording Roles while the cluster field stands empty is a legitimate half-done job,
  and the status line names it instead of reporting a complete success.
- **Convert to cell** — builds a `cells:` entry out of the record: its components with the roles of the
  table, its vias and tracks, and the one cluster; the record's pivot becomes the cell's mount point
  (`anchor_xy`). The cell is named after the cluster (slugged, `DAC_BUF` → `dac_buf`). It writes into
  the ROOT config and touches NOTHING else — the entity keeps pointing at the imprint, and switching it
  to `cell:` (where doubled copper becomes possible) is a separate, later step with its own dry run.
  It REFUSES, listing every reason at once and writing nothing, while a component has no Role, two
  components share one, or the cluster is empty.

The list FOLLOWS the record: a Reread that changes the composition (a component added on the board,
another one gone) rebuilds the rows as soon as the record is rewritten — the Roles the user already
typed stay with the components that are still there, and a component that left the record is named in
the Log instead of vanishing silently. The CLUSTER survives that rebuild because it cannot be lost at
all: the field above the table is its ONE source of truth (Д11) — both buttons ask IT, never the rows —
so there is nothing in the rows to lose (Д13; before this, a typed cluster stayed in the field while the
rows lost it, and the write button went grey because nothing differed any more).

### Placing a record — Tools → Imprints → Place... (the "Place Imprint" page)

The Config side of CLONING a record onto a (possibly twin) sheet. The separate **"Place Imprint"**
QView page in the Config dock's right side (a plain Config right-page) is opened by Tools → Imprints →
**Place...** (pre-filled with the record
selected in the Config tree, if any) or a record's context-menu **Place...** (pre-filled with that
record). The form holds:

- **Imprint** — which recorded snapshot to place (searchable combo of `cfg.imprints`).
- **Target sheet** — leave empty (or equal to the record's `source_sheet`) to place the record "in
  place" on the sheet it was captured from. The other offered values are the REAL twin top-level
  sheets on the live board only (2+ channel instances sharing the same sub-sheet structure, computed
  from the cached board snapshot — never a fresh board call) — single-instance sheets
  (FPGA/Power/MCU) and sub-sheets (DAC/OpAmp) are never offered, because they are not valid
  `entity.sheet` targets for the onto-sibling apply (the same twin rule
  `imprint_apply` uses at Redraw time).
- **Tree / Parent node** — the EXISTING tree the new node is appended to (generated `tree_instances`
  are read-only and excluded) and the parent node inside it, DFS-listed with a "— top level (no
  parent) —" sentinel (top level = offset relative to the tree anchor). A new tree is NEVER created.
- **X/Y offset (mm)** — the node's `xy`: offset relative to the chosen parent (or the tree anchor for
  a top-level node); the opt-in **"Take from selection"** checkbox fills them from the live board
  selection's centre.
- **Rotation (deg)** and **Entity name** — the rotation is written onto the node at creation; the
  Entity name must be non-empty and unique.

**Place** creates a NEW `imprint:`-based Entity (carrying only `name`/`imprint`/`sheet` — it
references the record by name and never copies its geometry) plus a `placement` node appended under the
chosen tree/parent. The live board is untouched until the tree node is **Redraw**-ed (twin resolution
+ net remap happen then). Reread, by contrast, only rewrites the stored snapshot and never places
anything.

## Cells

Edits a `cells:` entry (see [docs/config.md](config.md) on `Cell`) — Components/Vias/Tracks (local
`along`/`across` offsets from the cell's own `(0,0)`) plus, recursively, nested `clone_placements:`
referencing other cells/roles. Added 2026-08-06 after Denis hit a real bug caused by the ONLY
existing way to create a cell — Config tree's **Add cell...** wrote a raw `{"components": []}` stub
straight to the config with no form behind it at all ("создавать экстрактор под один компонент, прости,
тупняк" — a full select-on-board-and-extract round trip was the only way to add so much as one
component slot by hand).

Since 2026-09-04 (plan `plan_2026_09_04_celldock_to_dialog.md`) this form is a standalone
**non-modal dialog**, not a Detail-dock tab anymore — open it from the main menu's **Tools → Config →
Edit Cell...** (the Config submenu is the future home of Config-related Tools actions), or load a
specific cell via the Config tree's Cells category (right-click **Edit cell...** / **Add cell...**,
which open the same dialog pre-loaded / blank — see below).

Four tabs, same "table + detail row below" shape as Rules' own Spoke editor, one pair per kind
(Components/Vias/Tracks/Nested cells) rather than one tree merging all four — none of the four share
a common set of columns, so a merged tree would still need the detail form below to switch shape on
selection, buying nothing over separate tabs. (Denis initially proposed a tree given nested cells can
recurse — that tree is Config tree's own Cells category, which now shows a composite cell's nested
`clone_placements:` as child nodes for read-only navigation, not this dock's internal editor.)

- **Name**/**Layer** — the cell's own identity and absolute layer (`F.Cu`/`B.Cu`).
- **Anchor** — **(none)** / **Role** (`+Pad`, optional) — the cell's **mount point A** in its stored
  bbox-local frame (design_2026_09_05 v2), read by `cell_mount_offset`
  (kicadstamp/geometry/cell_anchor.py) at every cell consumer — see
  `Cell.anchor_xy`/`anchor_role`/`anchor_pad` in [docs/config.md](config.md). **Role** is a closed
  combo sourced from THIS cell's own current Components list (not the live board) — it must name one
  of them. The combo is keyed by `currentData()` strings (`none`/`role`), so its item ORDER can never
  silently break a reader. Since Фаза B (2026-09-10) this form owns ONLY the offline Role anchor: the
  old **XY** mode and the **Take coordinates from selection** button are GONE (computing a numeric
  `anchor_xy` at save time was the rejected mechanism). A STORED `anchor_xy` is not edited here — it
  is carried through verbatim on save (never dropped: it WINS over Role/Pad, and losing it would move
  the cell's content) and is edited in the Config tree's **Cell anchor...** page.
- **Components** — Role (searchable, autocompleted from the live board's `Role` field, same source
  as the anchor-role combos of the other docks), Offset along/across, Angle, Layer
  (inherit/`F.Cu`/`B.Cu`), Net template (for `clone_placements:`'s by-nets role matching only).
- **Vias**/**Tracks** — the cell's own top-level vias/tracks, same fields as
  [docs/config.md](config.md)'s `TemplateVia`/`TemplateTrack`.
- **Nested cells** — one entry per `CellPlacement`: Name, **Cell** (searchable, every `cells:` key
  reachable from the project's root, same source as the other docks' cell combos) **or** **Role**,
  X/Y, Rotation, Mirror, Layer.
- **Scope cuts, deliberate** (shipped in one sitting, not because they don't matter): per-component
  vias (`TemplateComponentSlot.vias`) are not editable here — only the cell's own top-level Vias tab;
  a pre-existing per-component via list still round-trips untouched if the row isn't otherwise
  edited. Nested cells only expose their core fields — `nets:`/`params:`/`net_overrides:`/`refs:` are
  preserved verbatim if already present, not editable from this form.
- No Redraw/Resolve — unlike Point/Placer, a Cell has no anchor of its own on the live board; it
  only ever gets a physical position in the context of a placement that references it.
- **Save** — writes into the project root file's `cells:` section (a dict keyed by name, same shape as
  Points).

Config tree's **Add cell...** now opens this form blank (`new_cell()`) inside the same non-modal
dialog instead of writing a stub — same shape as every other Add-entity action. Editing an EXISTING
cell's content is a separate action, right-click **Edit cell...**, deliberately not the same click as
a plain left-click on a Cell leaf (which keeps its original meaning, "pick this cell as a placement's
content" — Placer's own Cell field), so opening a placement form and opening the cell editor never
fight over one click.

**Cell anchor...** (2026-09-09, Phase C of `plan_2026_09_09_cell_anchor_v2_declarative_and_
board_overlay.md`) — a NEW dedicated anchor editor, separate from the full Cell dialog above: right
click a Cell leaf in the Cells category → **Cell anchor...** opens it as a Config right-QView page
(the full cell form keeps editing Components/Vias/Tracks/Nested; this page edits ONLY the anchor).
It is the v2 declarative anchor UI — the anchor is a REFERENCE resolved at apply time (Phase A's
`resolve_pad_mount`), no board round-trip at save time. Three tabs:

- **Source** (the first tab) hosts ONLY the **working context — Sheet (optional) / Cluster** of the
  placed instance. The **Role anchor** tab holds **Role** (closed combo from THIS cell's own
  components, narrowed by the working Cluster — the roles actually present on that cluster, read from
  the board snapshot the GUI already holds, never from a live board read) and an
  optional **Pad**. **Read from selection** understands the three selection cases: a selected **pad** →
  its owner footprint's Role + Cluster and the pad number; a selected **footprint** → Role + Cluster
  (Pad untouched); a selected **Via** → an explicit "this is the Marker anchor tab's case" message,
  never "nothing selected". A selection spanning SEVERAL clusters is a fatal listing them (never
  "take the first"). **Set as anchor** writes `anchor_role` (+`anchor_pad`) and REMOVES any stale
  `anchor_xy` (GUARD 1 — so the live pad resolution actually runs). Role-only = the component's stored
  centre (offline — the live board is needed ONLY for Read from selection; picking Role/Pad by hand
  and saving works with no board, proven by test).
- **Identifying the instance** (2026-09-17, stage 1 of
  `plan_2026_09_17_spoke_s1_identify_by_selection.md`): the Source tab's **Fill from selection** button
  and the one-line **Refs** field beside the working context. They exist because a cell's cluster
  holds the same Role many times over (measured live on 3CH-AWG-TIA-v103: `FPGA_PWR_BANK` carries
  `C_FPGA_BULK` ×25 and `C_FPGA_BYPASS` ×25 — one pair per power pin), so (Cluster, Sheet) alone cannot
  say WHICH pair is being edited, and the editor used to report a flat lie about it ("role
  'C_FPGA_BULK' of this cell has no footprint in cluster 'FPGA_PWR_BANK'"). Select one pair (a spoke)
  or any part of an ordinary cluster on the board, press **Fill from selection**: Sheet, Cluster and
  **Refs** are filled, and the roles the user did not click are found in the cluster's own instance.
  From then on the frame, the marker and **Read position** work on THAT pair without any selection —
  the refs are the identification. They live in `gui_state.json` next to the remembered (Cluster,
  Sheet) (`cell_edit_context`, key `refs`) and are checked against the board on every use: a ref that
  changed Role or left the board is reported as a **stale identification** ("identify the instance
  again"), never silently swapped for another pair. Refdes are NEVER written to a cell, a spoke or the
  config. The Refs field is editable by hand (comma/space separated — resolved against the board
  snapshot the GUI already holds, through the same rules, so a typo is refused in the Log); changing
  Cluster or Sheet by hand forgets the refs, and **Select cluster** in the Cell dialog (its tooltip
  spells the action out in full) then selects exactly the identified pair instead of the whole bank.
- **"Refs" tab — the role table** (2026-09-17, stage 2 of
  `plan_2026_09_17_spoke_s2_role_table.md`): the SECOND tab of the same cell editor, for the moment the
  roles do not exist YET. A pair of decoupling capacitors is routed first and the roles are invented
  afterwards — and until the components carry a Role, "Fill from selection" on the Source tab has
  nothing to identify (exactly the situation above). The Role/Cluster panel cannot help either: its
  "Tag selected" writes ONE role into EVERY selected component. This tab writes a DIFFERENT Role per
  component, plus the cluster, in ONE `set_field_values_bulk` commit — one Ctrl+Z in KiCad takes the
  whole table back. **Take selection** fills the table from the board selection, **Add selection**
  appends the components the table does not have yet (a ref already there keeps its row, and the user's
  edits in it), a refdes can also be typed into the last, empty row (checked against the board read the
  GUI already holds — no board access), and rows can be dropped (**Remove row** or Delete) or emptied
  (**Clear**). Three columns: **Ref**, **Role** and **Cluster to write** — both to-write cells are
  pre-filled with the board's own values, **bold** when they differ from the board, grey and locked
  when the footprint has no such field at all (on the live board H1–H4 have no Role field and R37 has
  no Cluster field; the field-existence facts come from the same board read). "Cluster to write:"
  above the table plus **Apply to all rows** is the group fill: it puts the chosen cluster into every
  row that can take it and names the rows that cannot. Nothing that already matches the board is
  written, and an EMPTIED Role means "leave it alone" (erasing roles is Role/Cluster "Clear all", not
  this table). The status strip warns without blocking — one role on two rows is fine for tagging
  several pairs at once but will not identify as ONE instance, a role that is not the cell's, a
  cell role left unassigned, clusters that disagree across rows — and **Write to board** is active only
  when something genuinely differs — a button now named **Write to the store**, because since
  2026-09-18 (`plan_2026_09_18_field_overrides_store`, Т5) the table RECORDS into the project's
  override store instead of writing the board: our values already win over the board, so a board write
  would be invisible, and recording needs no board (and no KiCad) at all. The write is SPARSE — only the
  rows whose value differs from what is in force earn a record, so opening the table, looking at it and
  closing it leaves the store empty — and every record is keyed by the component's SYMBOL uuid, never by
  its refdes, so an F8 re-annotation cannot move it to another component; a row without one is refused
  by name. Writing the values ONTO the board is the explicit, separate action of Т5а — the **Write to
  board** button next to it: the store is the source of truth, but the board is what FOREIGN tools read
  (BOM, net classes), so our values can still be put there, in ONE `set_field_values_bulk` commit (a
  single Ctrl+Z in KiCad takes the whole table back) and without touching the store. A footprint whose
  field is missing on the live board is skipped PER FIELD by name, never rolling back the batch. It is
  a BOARD operation: it needs a live KiCad and refuses with a Log line without one, exactly like the
  two read buttons. The last table the user typed is remembered per cell in
  `gui_state.json` under its OWN key (`cell_role_table`), so the Source tab's Cluster/Sheet pick, which
  deliberately erases the identified refs, cannot erase the table; the board's columns and the cluster
  suggestions always come from the snapshot the page holds. After a write the page refreshes the
  snapshot (so Pending changes and the other docks see it immediately, like the Role/Cluster tree and
  fieldstool writes) and says: press **Fill from selection** on the Source tab to pin this instance —
  the refs are NOT remembered automatically, because right after a write KiCad may still hand back the
  OLD field value over IPC. The tab's cell editors are DELEGATES, not widgets attached to cells: Qt
  creates the editor when a cell is opened and owns it (see `gui/docks/cell_refs_tab.py`). The delegate
  hints, the status strip and BOTH write buttons' states are recomputed on EVERY render, including the
  ones that skip rebuilding the table itself (stage 2а, `plan_2026_09_17_spoke_s2a_fixes.md`): a Role
  added to the cell in the editor appears in the Role dropdown at once, without reopening the cell. The
  two buttons ask two DIFFERENT questions and can therefore be on and off independently — "Write to the
  store" is enabled while something differs from the value IN FORCE, "Write to board" while the BOARD
  lacks something the table has (`can_write` / `can_write_to_board` in `gui/role_table_model.py`); only
  the board one also needs a live KiCad, and that is answered at CLICK time (one Log line, no modal),
  the same way the two read buttons answer it.

  A note in the store does not live for ever (Т6). It is dropped as soon as the SCHEMATIC carries the
  same value — that is what Apply just did (С16), and the same check runs wherever the sheet is read
  (`overrides-apply --to schematic` re-reads it after writing, `Rescan` re-reads it on demand). NOT the
  board: the board is rewritten by F8, and the note is exactly what keeps the intended value across it.
  Reason: while the note lives, OUR value outranks the schematic too, so a value the user then types in
  KiCad would be silently ignored — the note must stop being a veto the moment it has done its job. The
  other half of Т6 is explicit: a right-click on a **Pending changes** row offers **forget this record**
  for our value of that row (disabled where there is no record, or no key), and
  `overrides-forget --config <profile> --ref R1 [--field Role] [--all] [--dry-run]` does the same from
  the command line.
- **Marker anchor** — draws the cell's bbox rectangle and a draggable marker circle as REAL KiCad
  graphics on the overlay layer (the **Settings → Board overlay** layer, `User.Drawings` by default;
  the stroke/radius come from the same page too; colour comes from the LAYER, no colour setting), all
  IPC on the worker thread. The world frame is derived from the LIVE CLUSTER alone (2026-09-10, plan
  `overlay_frame_from_cluster`): the cell's roles are resolved to live footprints by the working
  (Cluster, Sheet), the reference slot is `anchor_role`'s (else the first resolved), and the frame
  comes from that footprint through the pure inverse `clone_origin_from_component` — mirror/rotation
  are read from the live footprints themselves, never from a record. Neither a placement, nor the
  trees take part (a cell that was just extracted — an Entity with no tree node yet — gets an overlay
  like any other, and the frame can no longer follow a stale placement instead of the cluster on the
  board). A cluster that is not on the board, or a cell whose roles do not resolve in it, is an honest
  error naming the cluster/role — never "place the cell first". **Place marker** puts the marker at
  the current anchor (or bbox centre when there is no anchor), you drag it with KiCad's own tools,
  **Read position** converts the dragged world point into the cell's bbox frame (reusing
  `world_pos_to_cell_local_offset`) and writes `anchor_xy`, clearing any Role/Pad anchor.

  The drawn shapes are OWNED by `gui/overlay_markers.py` (2026-09-11, task Е of
  `plan_2026_09_11_overlay_markers_owner.md`): a NAMESPACED KEY map in `gui_state.json` under
  `overlay_markers`, e.g. `cell-anchor/<root>/<cell>/marker` and `.../bbox` (other namespaces so far:
  `point/<name>` — the [Points](#points) dock's own circles — and, later, `tree-inner/<tree>`). A KEY
  owns EXACTLY ONE shape — **Place marker**/**Show bbox**
  replace the key's previous shape inside the same worker operation (Denis: "Если он есть, его не
  надо рисовать ещё!"), so pressing the button twice leaves ONE marker, and two circles for one key
  are impossible by construction. A crash leftover within half a marker radius of the point being
  drawn is replaced instead of stacked. The old flat `cell_anchor_overlay` map is migrated INTO the
  new keys once (no uuid is lost) — nothing disappears after the update.

  On connect and on every manual Refresh the map is RECONCILED with the live layer: keys whose shape
  is gone are dropped; shapes no key owns are logged and LEFT UNTOUCHED, because they may be
  something you drew yourself on the same layer.

  **Overlay cleanup** (Phase D, 2026-09-09): the drawn marker/bbox are an editing aid, removed
  explicitly when done — the Marker anchor tab's **Remove overlay** button (this cell's keys), when
  you leave the anchor page (open another Config tree node) or open a different cell/root, and at GUI
  exit (every tracked uuid, bounded + best-effort). The guaranteed recovery from a leaked shape is the
  Settings → Board overlay **Remove entire overlay layer** button, which sweeps the WHOLE chosen
  user layer (confirmed first; only that layer is affected) and forgets the owner's map.

**Remembered cell context** (2026-09-09, Phase E of the same plan): when a Cell is created
(`Extract cluster...` / `Extract tree...`) or its anchor is re-read with the Role anchor tab's
**Read from selection**, the (Cluster, Sheet) of the instance it was taken from is remembered in
`gui_state.json` (key `cell_edit_context`, scoped by the root config path — the cell name is a
Cluster-tag slug, so the same name in two profiles means different boards). Two consumers:
  - the **Cell anchor...** page prefills its working **Sheet/Cluster** from that context when the
    cell is opened, so the Role combo is already narrowed to the cluster the cell was last worked
    in — no click on the board required;
  - the Cell dialog gains a **Select cluster** button next to Refresh geometry / Add copper: it
    highlights the whole remembered (Cluster, Sheet) instance on the live board, so those
    whole-cluster operations no longer need a manual hunt.
It is a HINT, never a source of truth: a remembered cluster/sheet that no longer resolves on the
current board (renamed / deleted / another board) leaves the fields empty and selects nothing — no
fatal, no hard dependency (stale remembered values are the norm, not an edge case).

Since 2026-09-17 (stage 1а of the cell-identification work) that prefill NO LONGER READS THE BOARD. It used to ask
the live adapter whether the remembered cluster still existed — on the UI thread, swallowing every
exception — so a shared socket that happened to be busy (the ~400 ms selection tick) was reported as
"the cluster is gone", and BOTH fields came up empty whenever the editor was reopened while the refs
stayed: exactly the state in which the marker circle answers "Marker: pick the working Cluster
first". The judge is now the snapshot the page already holds from the ~2 s poll: a non-empty snapshot
that does not carry the cluster still drops it, but an EMPTY one (nothing read yet — the first tick
after a connect) proves nothing, so the remembered pair is applied as a hint, exactly like the
offline case. The Sheet follows the same rule against the combo's list of sheet names. And with an
identified pair (see "Identifying the instance" above) the working Cluster is not required at all:
the refs pin the instance, so the frame, the marker and **Read position** work with an empty Cluster
field.

Two Phase C gaps in the same page are fixed in this phase: the **Sheet** combo lists the project's
readable sheet names (the `ctx.sheet_names` VALUES, not the uuid-path keys), and the working
**Cluster** combo is now populated from the live-board snapshot via `DockHub.push_snapshot` (an
editable picker — fill, never restrict, so a typed cluster not in the list still works).

**Short button captions in the Cell dialog** (2026-09-17) — the three whole-cell buttons are captioned
in two or three words: **Refresh geometry**, **Add copper** and **Select cluster**. The full phrase
of each — "Refresh geometry from selection", "Add selected copper",
"Select cluster of this cell on the board" — is its TOOLTIP now. The reason is width, not taste: named
in full, these three captions sat in ONE row and summed to a 1290 px minimum, which forced the whole
dialog to 1310 px. Qt never lays a widget out below its minimum, so neither a resize nor the screen cap
could help, and on a 1366x768 laptop the dialog hung over the edge with part of its buttons
unreachable. Dialogs and docks are limited to 1000 px (leaving room for the window frame and the
taskbar), and `tests/gui/test_dialog_min_width.py` guards that in BOTH catalogues, because the Russian
captions are longer. Measured on the day: 1310 → **578 px** (en), 1226 → **654 px** (ru). The
right-click menu items in the Config tree (**Update from selection...**, **Add selected copper...**)
keep their long names — they are not in that row.

**A failed width guard NAMES the offender** (2026-10-08) — the Cell dialog measures 337 px here and
1106 px on the Windows runner, so the platform that fails is the only probe the project has (there is no
Windows dev machine, and skipping the guard there is not allowed). Both guard cells therefore print the
EVIDENCE together with the failure: the layout rows widest first, each as `items + gaps + row margins`
(the historical row of three buttons reads "295 px of items" and really costs 307 px, against a 337 px
dialog), and the widest VISIBLE descendants with class, object name, text and their share of the
offender's width. A row is never hidden for being under the limit: an offender can pass the limit on
the margins of its own layouts, and then the message says so AND still names the widest row.
`kicadstamp/diagnostics/probe_gui_min_sizes.py` also reports the platform context (style, DPI, device
pixel ratio, font, and a fixed sample string measured through QFontMetrics), because "one widget
stretched" and "the whole Qt changed under us" are fixed in different places.

**Refresh geometry from selection** (2026-09-03; captioned **Refresh geometry** in the Cell dialog since
2026-09-17 — see "Short button captions" above, and the Log hints name that caption) — a button in the
Cell dialog AND a right-click **Update from selection...** action on a Cell leaf in the Config tree's
Cells category
(one click from the tree — no need to open the dialog and hunt for the button first). It re-reads an
ALREADY-saved cell's geometry (Components' offsets/angle, Vias' offsets, Tracks' start/end/width)
from the CURRENT board selection and writes it back into the cell — the way to pull a geometry
change you made by hand in one physical instance back into the shared template, so Redraw applies it
to every instance. Select the whole cluster on the board first, then run it.

Only the geometric numbers change. `role`, `net_template`/`net_template_pad`/
`net_template_same_as_role`, `net_from_role`/`net_from_role_pad`, `params` and any other semantic
key are copied over untouched — this is explicitly NOT a re-extract, and it never guesses a net.
The CELL's own `layer:` is such a key; a COMPONENT slot's `layer:` is geometry (the part's SIDE —
see the 2026-11-29 update below). The origin is the cell's single zero-offset (local `(0,0)`)
component, resolved live from the selection. Vias/tracks are matched by resolved net (a
`net_from_role` via/track via its role's real pad, a plain literal as-is); a parametrized literal
net (a `{placeholder}` written at extract time) is matched by its SHAPE, not by guessing the
parameter value; a `net: null` via/track (rule-net convention) is matched by pure position against
whatever copper the named nets left unclaimed.
TRACKS are further grouped by their effective copper layer (`layer:` on the record, else the cell's own
`layer:`) since 2026-09-10 — an F.Cu record is never paired with a B.Cu live track of the same net, and
a NEW track record keeps its `layer:` key when the live track sits on the other side. The pairing is
globally nearest (both endpoints, orientation-free) with a deterministic tie-break, so the outcome does
not depend on the order records happen to sit in the file. A missing/extra component role stays a fatal
— that check is what catches a partial/foreign selection BEFORE any copper disappears.

**UPDATE 2026-11-29 (С1 of plan_2026_11_29_refresh_existing_component_sides):** a COMPONENT
slot's side is part of the geometry. A record's own `layer:` means «this part stands on the side
OTHER than the cell's own»; it used to be neither updated nor removed, so a part that moved F→B
kept saying F and every clone put it back on F (live: HP-Channel-v099, DESAT/SWITCH after the
parts were moved to B.Cu). The re-read now writes the side normalized in the SAME cell frame as
the offsets (`CellFrame.layer_to_cell` — the accepted 19.11 mirror rule) and keeps `layer:` ONLY
when it differs from the cell's own: an equal side is REMOVED, not overwritten, and that side-only
change counts as a change (it is staged at once). The CELL's canonical `layer:` never moves, a
fully mirrored instance is normalized by the frame, and with the cell's side unknown nothing is
invented. An existing profile is not rewritten by the fix itself — re-read the cluster to apply it.

Since 2026-09-05, live via/track copper the cell's current records do not describe is ADDED to the cell
as NEW records (the drawn-copper case — a cell saved before the copper was routed, then re-read after
you drew it; e.g. `pif_p5v`), and since 2026-09-10 the run is SYMMETRIC: a RECORD with no live
counterpart is REMOVED from the cell (Denis, 2026-09-10: "перечитывание целла — целиком на моей совести.
В лог говорим: добавили то-то, удалили то-то"). The selection is therefore the truth for the cell's
copper: updates + additions + removals in ONE run (nothing is written to disk until the project
**Save**). A new record's net is classified by the extractor's own heuristic (a net a selected role's
pad carries -> `net_from_role`(+pad), else a plain literal net — never `net: null`), its geometry
relative to the same zero-offset origin.

2026-09-10 (plan marker_frame_and_sheets J.1) — the re-read expresses the live geometry in the CELL's
own frame, and that frame is DERIVED FROM THE DATA: rotation and mirror are fitted from the cell's
stored offsets against the live deltas of every matched role AT ONCE (`kicadstamp/cell_frame.py` — the
very same transform the marker/bbox overlay uses), never from one component's angle (a two-pin part is
symmetric, its angle ambiguous by 180°; measured 2026-09-10: four capacitors gave +90, FB_PI_FLT -90).
A turned instance is therefore NOT an error, and its rotation is no longer baked INTO the cell — the
failure Denis hit, where the next Redraw applied that rotation a second time, swapped x and y, and left
the marker "at the old position". Slot angles are written as `live angle - theta`, and `anchor_xy` is
NOT read or written here (the cell's frame does not change, so the anchor stays truthful). A cluster
that is genuinely not a rigid copy of the cell — a role moved by hand on the board, ~0.8 mm in the
live case — still re-reads: every OTHER slot keeps its stored offset and the Log gets honest lines:
"the selection is not a rigid copy of this cell (worst deviation X mm) — the geometry was re-read
anyway", plus "the instance is rotated N° — the geometry was expressed in the cell's own frame,
anchor_xy is left unchanged" for a turned one.

2026-10-21/22 (plan `cell_refresh_origin_role_renamed`) — the origin role no longer has to exist on the
board. The cell's OWN origin role anchors the translation when it is in the selection (byte for byte as
before); otherwise the FIRST matched role in the cell's order does, and the mount still comes from the
CONFIG. What must never be written is a cell that cannot be read back, so the plan refuses in words
when a LEGACY cell would keep no single component at its local (0,0), and when a v2 cell would lose
the mount its `anchor_role` names. In the v2 case the anchor ROLE passes to the role standing EXACTLY
on the saved mount point (the mount role's part renamed on the board), the Log says so, and the cell
editor writes the new name at once; with `anchor_pad` set the transfer also needs that pad to exist on
the new part (`stand on the same point` is not `the same footprint`). The instance's SIDE is read off
the reference slot's own side — a cell may keep a part on B.Cu inside an F.Cu cell — and never off the
cell's layer alone.

A clean run APPLIES the plan directly — since 2026-09-06 there is NO preview dialog, and since
2026-09-10 **"Update from selection..." does not open the Cell dialog either** (Denis: clicking refresh
in the flat Config list popped an Edit Cell window nobody asked for; the result is reported in the Log
and staged for Save, exactly like "Copy placement from cell..."). One Log line per added and per
removed record names WHAT changed — `+ track <net> <layer> w=<width> (x,y) -> (x,y)`,
`- via net_from_role <role>/<pad> (x,y)` — followed by the summary ("Updated cell ... — N record(s)
updated, M via/track record(s) added, K record(s) removed. Save to write the change."); a selection
that already matches reports "Nothing changed". Mutation/autostage go through the same path as a manual
row Update/Add. **"Edit cell..." still opens its dialog** — that is that action's own purpose.

**Add selected copper** (2026-09-03; captioned **Add copper** in the Cell dialog) — the additive
counterpart of Refresh: a button right next to it in the Cell dialog AND a right-click **Add selected
copper...** action on a Cell leaf
in the Config tree's Cells category. It backfills an EXISTING cell with NEW via/track records for live
copper the cell's current records do not describe — the way to add vias/tracks that were missing from
the original extraction (e.g. not yet routed when the cell was extracted, the `fpga_oscill` case)
without touching what is already there. Select the whole cluster on the board first, then run it.

Refresh and Add selected copper now BOTH turn "copper the cell does not describe" into NEW records — the
difference is the rest of the run: **Update from selection...** is a full sync (it ALSO re-reads the
geometry of the existing records — components and already-saved vias/tracks — from the selection), while
**Add selected copper** is purely ADDITIVE — it never modifies or removes an existing record and cannot
add components. Choose Add selected copper when you only want to backfill new copper without touching the
already-saved geometry; choose
**Update from selection...** when the whole cluster should be pulled up to date (moved parts/routes AND
new copper together). The same symmetric role match and the same named-net/count checks stay fatal in
both — a wrong/incomplete cluster is rejected exactly the same way. A new record's net is classified by
the extractor's own heuristic (a net a selected role's pad carries -> `net_from_role`(+pad), else a
plain literal net — Add selected copper never writes `net: null`, 2026-09-04), and its geometry is relative to the
same zero-offset origin.

**A cell read takes the inter-node copper — "the cluster comes first"** (20–23.11.2026, plan
`plan_2026_11_20_cell_read_takes_inter_node_copper`; Denis, 20.11: «давай дадим приоритет кластеру. Если читаем
кластер, пусть автоматически выпиливает из межнодовой меди»). A selected piece of copper that a LIVE `net_traces`
record owns (by registry or by geometry) is **handed to the cell** by a read instead of being subtracted: the piece
STAYS in the read (it becomes the cell's copper) and is named by
`transferred from net_traces <name> into the cell: N track(s), M via(s)`, while the record loses exactly those
pieces (its registry keys are RELEASED, not renumbered). The transfer runs on EVERY read — the Explode tab is no
longer a gate. The boundary is the INSTANCE, not the selection frame: only copper of a record that **touches the
instance being read** goes over (its `(cluster, sheet)` address names it, or its anchor / a piece's far end stands
on one of its components). Copper of a record between two OTHER nodes is subtracted as before, and one yellow line
names the record. A `net:`-keyed piece is NOT transferred when the key cannot be trusted: the kind the registry FILE
states disagrees with the live item's type, the record no longer has that piece (it was shortened after the keys
were issued), or the piece stands on another net — then it is subtracted with a yellow line. An ORPHAN (`net:` key
whose record is gone from the config) keeps the old read-as-orphan path. After a transfer one yellow line says
"the cell now draws these pieces at all its N instance(s)" — the piece is the CELL's geometry now, so every
instance draws it; an emptied record is NOT deleted (`net_traces <name> is now empty — delete the record by hand`).

**The read's итог line is checkable now** (23.11, same plan): "read N of M selected item(s); skipped K: <reasons>",
where "another cluster" is split into two reasons — "another cluster — 2 (P1, P2)" (a different cluster) and
"no Cluster field — 1 (J5)", at most five refs, then "…"; records are named by NAME, not by UUID
(`spoke_rst_switcha: 1` instead of `name:6038e889-…`); and when a component carries a field that only LOOKS like
`Cluster`/`Role` (`Claster`) while the effective value is empty, one yellow line says
"J5: field 'Claster' looks like 'Cluster' — the component is read as having no Cluster".

**Subtract selected copper** (2026-10-06) — the third action over a cell's records: a **Subtract copper**
button in the Cell dialog next to Refresh geometry and Add copper, and a right-click **Subtract selected copper...** action
on a Cell leaf in the Cells category. It is Refresh's mirror image: instead of turning copper the cell does
not describe into NEW records, it DELETES the records the selection does NOT name. Components are never
touched — no slot is ever removed; a component's OWN via is copper of the cell (the record's map key says
which level it belongs to), so subtracting it takes the via out of THAT component's slot, while the cell's
own via/track lists and every other record stay as they are. The pairing is the exact one **Select cell**
uses — the registry uuid first, then exact geometry
(position, layer, width, net) — so a foreign track running 0.1 mm away from a record never claims it (the
greedy nearest-neighbour pairing Refresh uses for geometry would, which is why subtraction does not use it).
The registry's stored uuid is taken only when that copper really SITS WHERE THE RECORD PUTS IT: on a dry run at
the command's own planned place (the registry's own tolerance), and on the registry-only path inside the cell
frame — which is used only while that frame is a rigid copy of the cell. A pair that does not, a key whose
index has no record any more (an orphan) and every pair of a non-rigid cluster are **not checked**: counted and
named in yellow, never subtracted and never highlighted as this cell's own copper.
**Invariant: you can subtract exactly what Select cell would highlight.** The instance follows the same
**Select cell** rule; when several instances' recordings match the selected copper the run refuses in red
(a wrong instance's record would take copper away from a live one) and nothing is deleted. Several
instances whose recordings all planned, but NONE of which matched, is NOT an error: the check did run and
the selection is simply not this cell's copper — the ordinary "nothing to subtract" answer with the "not
records of cell" count. The red "could not match" line is for the case where the
dry run AND the registry both give nothing (so nothing was checked at all).
An empty dry run — a tree the drift guard refused, an unrealized record — falls
back to the REGISTRY ALONE: a yellow "matched by the registry only" line names the
record, and any record the registry has no key for is reported as "N record(s)
have no registry entry — not checked". The drift guard is never bypassed and
nothing is written. A selected
component is ignored, so a selection of only components reports "no copper is selected" and subtracts
nothing. Selected items that are not records of this cell
are counted in one "not records of cell X — ignored" line. Every removed record is named (`- via …` /
`- track …`) followed by "subtracted N record(s) — Save to write the change": like Refresh the change is
staged and needs Save, and the registries are only read.

**Behaviour change (2026-10-08): a read is cheap, says what it took, and Select cell
answers about the CURRENT place.** Four things changed together (plan
`plan_2026_10_08_narrowing_net_traces_cost`, parts А–Г):

* **one board read per read.** "Update from selection" used to walk every `net_traces:`
  record of the project and read the WHOLE board (219 vias / 1256 tracks in the live
  profile) once per record — measured on 08.10: 73 records → 292 board reads and
  215 350 items for ONE click. The board's copper is now read once, the ownership map
  is computed once and shared by both kinds (via and track), and a record that cannot
  own anything selected — its net is not among the selected copper's nets — is not
  planned at all. A selection with no copper never reads the board. The Log gets ONE
  summary line: "net_traces: N record(s) checked (K skipped by net), M own selected
  copper" instead of a line per record, and the role-narrowing lines of that dry,
  per-record question ("… narrowed to N by anchor_sheet/anchor_cluster") moved to
  DEBUG — asked of EVERY record, they numbered 2 184 lines for ONE click in the live
  log. A real redraw still writes them at INFO.
* **the read REPLACES the selection with exactly what it took** (both doors:
  **Update from selection...** and **Add selected copper...**), and says so in one
  line: "read N of M selected item(s); skipped K: <reason — count; ...>" with the
  reasons named — another cluster, another record's copper, inter-node copper, layer
  off. A track on a layer that is not read leaves the selection: it was not read. A
  REFUSED read (another instance, an unresolved anchor) touches the selection at all
  — the user is about to fix it by hand, and clearing it would destroy it.
* **Select cell answers about the CURRENT place.** It highlights the copper the
  instance's records own WHEREVER the copper stands — the registry KEY proves the
  ownership, and the distance from the planned place is NAMED ("N registry pair(s)
  sit away from the planned place — selected anyway"), never a refusal — plus the
  copper the redraw's own at-current-place pass found (that pass already runs inside
  every read-only pipeline; its result is now handed over instead of being thrown
  away). That is the live 08.10 case: right after a read that was never redrawn,
  "Select cell" reported 0 copper while the board carried it. One line names the
  distance: "the instance stands X mm away from where the tree places it". A command
  whose key that pass bound is no longer reported as "recorded but not on the board"
  — its copper IS on the board, at the current place.
  NOTE the deliberate asymmetry with **Subtract selected copper**: subtraction
  REMOVES copper, so it keeps the strict place check (a pair that does not sit where
  the record puts it is never subtracted); SELECTING is harmless, so it may take such
  a pair. "You can subtract exactly what Select cell would highlight" still holds for
  every pair that really sits where the record puts it.
* **a write says whether it reached the FILE.** While the working set holds the change
  (a project is open and no File → Save has run) the Log says "Staged new <name> —
  not saved yet (File → Save)" or "Staged changes to <name> — not saved yet (File →
  Save)" instead of "Wrote … in <file>" / "Overwrote … in <file>", which claimed the
  file had been written while its mtime never moved (the live line Denis read at
  19:40:39). "Wrote/Overwrote … in <file>" appears ONLY on a real write to disk. The
  CLI (extract/apply) has no working set and is unchanged.

**Behaviour change (2026-10-04/05): a MIXED selection is no longer a refusal.** Selecting the edited
cluster together with the clusters standing next to it (on the live board DAC_BUF sits flush against
the PIFs) used to fail on the first foreign Role. Now **Update from selection...** / **Add selected
copper...** narrow the selection to ONE instance of the edited cell:

* the selected components are grouped by (Cluster, instance sheet); the group whose Cluster is THIS
  cell's cluster AND whose role set is EXACTLY the cell's role set is taken. The CLUSTER, not the
  roles, tells PIF instances apart — every PIF carries the same roles, so roles alone cannot choose.
* the copper of OTHER records is SUBTRACTED from the selection: other cells, inter-cluster `net_traces`,
  chains, thermal via arrays, and this same cell on ANOTHER instance. The two registries decide which
  record owns each via/track. Copper the registries do NOT know stays and goes the ordinary way (so
  hand-drawn copper still lands in the cell).
* after the read the board selection is set to the chosen instance's components AND all the copper that
  entered the read, so the result is visible and can be corrected by hand and read again. Reading it
  back without a hand edit changes nothing — the run is a no-op and no file is written.
* a cell record (via/track) with no live pair in the narrowed read is DELETED — on every path (a clean
  selection and a by-cluster one), and whether its copper is still on the board or not: the cell becomes
  exactly the selection, and the board is never asked. A selection with NO copper (only components)
  therefore removes EVERY copper record of the cell — a red Log line says so before the write. The
  strictly-additive door is **Add selected copper...**, which never deletes.
* zero candidates (a wrong/incomplete cluster) — today's refusal (the role message); several candidates
  (e.g. two channels of the same cell selected) — a red Log line listing them, nothing read or written,
  no dialog.
* **Fill from selection** on the cell-anchor page filters the components of other clusters the same way
  BEFORE its own refusals, so a mixed selection no longer trips the false "the same Role is selected
  twice" fatal.

**Н4 (2026-10-05): the instance is `(cell cluster, sheet)`, and components come from the board.** Denis,
after the live DAC_BUF read: the instance gained two roles the cell did not have yet (D23/R70), and the
exact-role candidate rule then found ZERO candidates and refused the whole selection. The rule now:

* when the cell's cluster is KNOWN, roles do NOT choose — the instance is the `(cluster, sheet)` group
  of the selection; the exact role set decides only when several labels of the cell's cluster stand on
  ONE sheet (the hierarchical `cluster_prefix_match` case). The cluster comes from the records that
  place this cell, else the remembered context; an unknown cluster keeps the whole-selection path;
* the instance's COMPONENTS come FROM THE BOARD, not the selection (a component outside the frame is
  still read). A role the instance has and the cell lacks becomes a NEW component record (geometry in
  the cell's own axes, `layer` only when the side differs, no `net_template`); a cell role the instance
  lacks is DELETED together with the copper whose `net_from_role` is that role; a role twice in the
  instance, or the origin role absent, stays a fatal (a red Log line);
* copper is the SELECTED copper minus everything the registries recorded for other records AND minus
  every live `net_traces:` record's planned copper even when the registry does not know it yet;
* the rule runs on ANY selection, clean included; only an unknown cell cluster keeps today's path. All
  refusals are red Log lines — no dialog.

Since 2026-09-11 (plan plan_2026_09_11_nested_cell_placement_live_read.md) **Update from selection...**
also re-reads the cell's **NESTED clone_placements** (the "Nested cells" tab) — the one part of a cell
that used to have to be typed by hand, in the cell's CANONICAL frame while looking at a ROTATED instance
on the board. A nested placement is identified by ITS OWN cell's roles, resolved on the live board by the
very resolver Apply uses (role + expected net + the placement's own Sheet/Cluster narrowing, falling back
to the current selection and then to proximity to the position the parent's live frame predicts) — never
by guessing. Its live origin and rotation are then expressed in the PARENT's frame: `xy` through the
parent cell frame's `point_to_cell`, `rotation_deg` through `angle_to_cell`, `mirror` from the reference
footprint's side against the NESTED cell's own layer. A `role:`-only nested placement goes through the
same path (its synthesized one-slot cell). Nothing is invented: a nested placement whose instance cannot
be identified unambiguously — not on the board, its cell is missing from the config, it shares a role
NAME with the parent cell, its roles resolve to a component the parent already claims, or the parent
instance is mirrored (a composite cell cannot be mirrored at all, so a relative mirror has no defined
composition) — is left COMPLETELY untouched with one honest line in the Log. One Log line per CHANGED
placement names it with its old -> new xy/rotation/mirror, the same reporting rule the added/removed
copper already uses.

A clean plan opens a read-only **preview dialog** listing the NEW records (Kind / Position / Net) —
**Apply** appends them to the loaded cell in memory and auto-stages it exactly like a manual row Add;
nothing is written to disk until the project **Save**.

**Which layers a read looks at — the layer dialog and the remembered choice** (2026-09-12/13) — a
cell's copper can span several layers (F.Cu + inner + B.Cu), so both reads above take a LAYER SET, and
each of them has two entry points:

* **without the dialog** — the buttons in the Cell dialog, and the plain **Update from selection...** /
  **Add selected copper...** context-menu items: one click, no window, and no board read for the set
  itself. They run with the REMEMBERED set (below);
* **with the dialog** — the **"… (choose layers)…"** items in the same context menu and in
  **Tools → Config** (which act on the cell currently SELECTED in the Config tree): one checkbox per
  copper layer of the LIVE board, in stack order, under the user's own layer names, with notes for
  «empty in the selection» and «hidden on the board». The list itself is read on a WORKER (the shared
  kipy socket stays single-owner), the dialog opens with the finished list, and only OK starts the
  read. A box names the canonical copper layer ('In1.Cu') even when that layer was renamed.

The dialog's rule order is fixed: it starts from the REMEMBERED set (the first time: everything
checked), and over it the layers EMPTY in the current selection come off, marked as such. Only the
user's OWN ticks and unticks are remembered (in `gui_state.json`, per machine — never in the project
config and never in a profile's `settings:`). The automatic unchecking of a layer that merely happened
to carry nothing that time is NEVER stored: otherwise one narrow selection would silently erase the
choice and the next read would start with that layer off although the board has copper on it.

**The tick beats the finding** (design Р12): a layer without a tick does not exist for the cell, and
copper appearing on it does not tick it by itself. A ticked-off layer is therefore simply NOT read,
which on **Refresh** means its track records lose their live counterpart and `remove_missing` REMOVES
them; **Add selected copper** only ever adds, so there a ticked-off layer just means "nothing was added".

Every read reports in the Log which layers it looked at, and which it left out and WHY:
`read layers: F.Cu, B.Cu`, `skipped In1.Cu: unchecked by hand`, `skipped In2.Cu: empty in the
selection`. The fast path runs without a dialog, so without those lines a week-old untick would look
like damage done to the cell.

Two consequences worth knowing. **Hidden copper layers** (KiCad's Layers panel) cannot be selected on
the board at all, so their copper is invisible to a read: every read emits one Log line naming them
(`hidden copper layers on the board: …`), read fresh inside that same operation — we only WARN, we
never work around the user's own visibility setting. And an EMPTY layer set (every box unticked) reads
no track at all: on Refresh that deletes every track record of the cell, so it is confirmed first, in a
window naming exactly that consequence (Cancel starts nothing and changes nothing); for Add selected copper, which
deletes nothing, the same fact is a Log line — an empty set silences only the TRACKS there, while vias
and components are read as usual.

**The cell card's own layer boxes** (2026-09-13) are the mirror image and NOT a control: it shows one
read-only, non-clickable checkbox per layer the cell's OWN `tracks:` use (its `layer:` fills in records
that omit the key), so you can see at a glance whether a cell has inner-layer copper. Nothing is stored
on the cell — the set is computed from its records on every refresh, so it cannot drift from them, and
no `Cell` grows a layer field.

**Copy placement from cell...** (2026-09-06) — the OFFLINE sibling of Refresh/Add, reached from the
Config tree's cell context menu (right-click a Cell leaf, **Copy placement from cell...**, like Update/
Add selected copper). Instead of reading live copper from a board selection it copies the PLACEMENT of
another cell onto the right-clicked cell. Use it to restore the missing copper/geometry of a structurally
identical "twin" cell — e.g. the negative PI filter `pif_n5v`, extracted with its components but no
vias/tracks, rebuilt from the fully-routed positive twin `pif_p5v`. No live board is needed — a purely
config-level, one-shot action, not a live link.

The action opens a MINIMAL dialog holding only a **combobox of the fitting donor cells** (Denis,
2026-09-06) plus Copy/Cancel — no preview tables. The combobox lists only cells that FIT the target:
every component role of a listed donor is already present among the target's components (the donor's
role set is a SUBSET of the target's), so a listed donor can only overlay geometry onto existing target
slots and can never drag in a role the target lacks. On **Copy** the operation is validated again and
applies:
- **Components** — the donor's geometry is OVERLAID onto the target slot with the SAME role
  (`offset_along_mm`/`offset_across_mm`/`angle_deg`/`layer`, plus the donor slot's per-component vias).
  The target's own `net_template`/`net_template_pad`/`net_template_same_as_role` are never touched (they
  are rail-correct for the target); an identical donor geometry contributes no change at all.
- **Vias/tracks** — ADDITIVE append of the donor's records as-is. They must be `net_from_role`(+pad)
  (role-relative — the actual net is defined by the placing Entity instance at apply time, so copying
  them across rails re-resolves them to the target's own nets) or a rule-net literal (GND); a literal
  rail-specific / parametrized / net-less record makes the whole copy a fatal — shown as a warning, never
  a silent copy of garbage. Every `net_from_role` role must exist among the target's components, or the
  copy is refused with the missing roles listed.
The copy overlays the geometry and appends the copper to the loaded cell in memory and auto-stages it;
nothing is written to disk until the project **Save**.

## Log

A read-only, copyable, searchable panel fed by a `logging.Handler` attached to the **root**
logger — every `logger.info`/`warning` anywhere in the backend shows up here, not just things this
GUI writes itself. **Verbose** toggles this panel's own level between INFO and DEBUG (the
console/file logging `kicadstamp_gui.py` was launched with, if any, is untouched). **Find** /
**Prev** / **Next** search the accumulated text; **Clear** empties it. **Auto-scroll** (checked by
default, 2026-08-15) force-scrolls the panel to the bottom after every new line while it's on —
Qt's own `QPlainTextEdit` only auto-scrolls when the view was already at the bottom before
appending, so scrolling up to read history used to make the log look stuck during a live error.
Uncheck it to get that plain Qt behavior back (the panel stops yanking the view down while you
read).

Since 2026-09-18 a `format_fatal_error` block that reaches this panel is shown WITHOUT its `=`
box and WITHOUT the trailing "Placement stopped, board not modified. Fix the config and run
again." verdict (design §9 X2): in the GUI there is nothing to restart, and the box alone ate four
Log lines. The REASON stays verbatim — the `FATAL ERROR: ...` line and every `✗ ...` hint — and an
ordinary message is passed through unchanged. The fix lives in `show_message`, the one funnel
every dock's status line ends up in; the CLI keeps its full block untouched.

Since 2026-08-15 the panel's `logging.Handler` is attached to the live `QueueListener` started by
`setup_logging()` (queue-based logging, see `techdocs/handoff/plan_2026_08_15_queue_based_logging.md`)
when one exists — its `emit()` then runs on the listener's single thread and can never block the
thread that issued the log call; with no listener configured it attaches directly to the root
logger, as before.

This panel is in-memory only (capped, lost if the process is killed/crashes). If the currently open
root config sets `log_file:` (see [docs/config.md](config.md)), the GUI now ALSO writes everything
(DEBUG level, regardless of Verbose) to that file — same convention `kicadstamp_cli.py apply`
already used, previously CLI-only (found live 2026-08-06: a `log_file:` already sitting in a
project's root.sexp was silently never honored by the GUI). Re-attached fresh on every root-file
change (Open/New/Recent), so it always points at the CURRENTLY open project.

Since 2026-08-15 that root-config `log_file:` handler is attached the same queue-aware way as the
panel's own handler above — to the live `QueueListener` when one is running, so its writing also
happens on the listener's single thread and can never block the GUI thread on a handler lock; with
no listener configured it attaches directly to the root logger, as before.

Since 2026-09-11 a **lost KiCad connection is reported HERE, not in a dialog**
(plan `2026_09_11_no_modals_and_busy_kicad`): every "no live board connection / connect KiCad first"
guard in the docks — the thermal-via anchor's *Read current position*, Placer's two *Read current
position* buttons, Trees' *Reread current position* and the node form's, the Imprint pivot's
*Take from selection*, DockHub's two Imprint Tools flows, the fieldstool's Stage/Sync and the
Board-overlay sweep — writes **one ERROR line** into this panel (red, see the level colours) and
still REFUSES the operation. Only form VALIDATION keeps its dialog ("Ref is required", a bad number
in a field, …), because that is a direct answer to what you just typed.

A **busy KiCad** (`KiCad is busy and cannot respond to API requests right now` — usually an
unfinished tool in the GUI: dimensioning, interactive routing, the move tool) also lands here as one
ERROR line with the actionable explanation ("finish the tool — Esc or right-click → Cancel — and run
it again; the board was not modified") instead of a ~20-line Python traceback. The traceback is
still written, but at DEBUG level only, so **Verbose** shows it when you actually need it. That
covers every long operation (Extract / Redraw / Apply, the Imprint capture, the fieldstool's
writes) plus the redraw chain's per-record failures. `_mutating_call` (the adapter's write wrapper)
also finally RETRIES a write when KiCad answers AS_BUSY — it used to match the text `not ready`,
which the real message never contains, so the retry silently never fired (2026-09-11).

## Copper duplicates (2026-10-01, moved 2026-10-23, group nodes since 2026-10-25)

The **fifth row of the Checks page** (23.10: the bottom-right dock is gone — the bottom area is
the Log alone, so the View menu has one item). The row's own verdict is its last scan: `·` not
searched yet, `…` searching, `⚠ N groups`, `✔` none. The right-hand side is the QView of whatever
is selected: on the ROW it is Find, Copy, "Clear all" and the summary; on a GROUP node it is that
group's card and its two doors (below).

Since 25.10 the duplicate groups are **CHILD NODES of the row in the page's own tree** (the flat
table is gone, and the panel has no tree of its own): one node per group with type, net, position,
number of copies and the drill/diameter warning (a mismatch does NOT split a group). Selecting a
node shows the whole card on the right — type, net, position, layer, copies, the UUID kept, the
UUIDs deleted, the warning — and two doors that act on that group alone. A rescan keeps you on the
same group (it is re-selected by the uuid it keeps); a group that is gone drops the selection back
on the row rather than onto another group's card.

- **Highlight on board** marks the group's members as overlay circles on the user's overlay layer
  (a via at its position, a track at its middle). Your own board selection is never touched, and
  the panel's PREVIOUS marks are cleared before it draws: highlighting group B after group A
  leaves B alone, never both. Find, **Clear this group** and **Clear all** take the panel's marks
  off as well — a circle must never outlive the copper it describes. Nobody else's marks are
  touched: a cell anchor's `cell-anchor/…` key or a point's `point/…` key in `gui_state.json`
  stays exactly where it was.
- **Clear this group** removes just that group's extra copies — the same core call, the same
  `actions.log` journal and the same refusals as **Clear all** (a root must be open, the list must
  not be empty, nothing may be running).

- **Find** re-scans the board. The read runs on a worker (`gui/worker.py`), never
  on the UI thread, so the window cannot freeze and the shared IPC socket has one
  owner for the whole scan; the worker is handed the CONNECTION, not the board
  (the door's `board` property only asks the UI thread for a sign — see
  `techdocs/me/door.md`).
- **Copy** puts the report on the clipboard: byte for byte the text
  `kicadstamp dedupe` prints, so it can be pasted into a bug report as is.
- **Clear all** removes the extra copies of EVERY group (one per group survives), writes one
  `actions.log` line per deletion through the `kicadstamp.actions` logger,
  reports the summary in the Log and re-scans automatically. It is **disabled
  while the list is empty OR no project root is open**: the journal of a removal
  is the root config's `actions.log`, and a removal that cannot be journaled must
  not happen — the same rule the CLI enforces by requiring `--config`.
- The "Checks" menu reaches the same two doors: **Copper duplicates** (search — it selects the row
  and calls the panel's Find) and, below "Run all", **Clear copper duplicates** (the very door the
  Clear button uses, enabled by the very same rule). **Run all** includes the SEARCH and never the
  clear: clearing rewrites the board and must never happen behind the user's back.

Why duplicates exist at all, and what to collect when they reappear:
[docs/commands.md](commands.md), section `dedupe`.

## Checks (2026-10-22, moved 2026-10-23)

The **Checks** page — FOURTH in the left tab row (**Components | Config | Trees | Checks**, the
place was named by Denis on 23.10) — that LAUNCHES the four read-only CLI checks: **Placement**,
**Config records**, **Footprints vs library** and **Duplicate mounts**, and carries the
**Copper duplicates** panel as its FIFTH row (see its own section above). The left half is the
tree of checks (one row per check, with the verdict of its last run and how long it took), the
right half is the SELECTED check's view. The checks themselves stay CLI scripts in `tools/`
([docs/check_scripts.md](check_scripts.md)) — the page adds no logic of its own, so what it prints
is what the terminal prints, with ONE deliberate difference: the pipe's line endings are
translated to `\n` (`io.IncrementalNewlineDecoder`, exactly like Python's text mode). On Windows a
check prints `\r\n`, and the pane must not show those next to the page's own `\n` lines.

- **Run** runs the SELECTED check, **Run all** queues every check in registry order (the next one
  starts only after the previous finished). **One thing at a time on the whole page, in both
  directions**: while a check runs, Run, Run all, the menu items AND the copper-duplicates
  panel's Find/Clear are disabled; while that panel searches or clears, the check doors are
  disabled too (one board, one socket owner, one operator). **Stop** kills the running check and
  drops whatever the queue had not started yet — the status line says the rest was cancelled;
- every check keeps its OWN last output and status: selecting another row shows THAT check's
  report without re-running anything, and **Copy** copies the SELECTED check's own output;
- the row says what the last run said: `·` never run, `✔` clean, `⚠` problems found, `✖`
  refused/crashed/stopped (the same vocabulary as the status colour), plus the duration;
- the **Checks** menu (between Tools and View) is a shortcut, not a second door: one item per check
  plus **Run all**. An item shows that check's row on the page and runs it; the items are disabled
  without a project and while anything runs;
- **Duplicate mounts** runs `tools/merge_duplicate_mounts.py` as a DRY run — the GUI never passes
  `--write`, so the page reports duplicate anchors and never rewrites the profile;
- every run is the SAME script in a **separate process** (`QProcess`, `sys.executable`, `-u`),
  with stdout and stderr merged in arrival order; the child gets `PYTHONIOENCODING=utf-8`. `-u` is
  what makes the report arrive line by line — a piped Python block-buffers by default;
- the argument is the OPEN project's config FILE (the same path the root dock holds), so switching
  the project switches what the buttons check; with no project open they are disabled;
- the status line speaks the exit code: `0` clean (green), `1` problems found (yellow), `2` refused
  (red); a crash, "could not start" or a run the user stopped is red with the reason. One Log line
  per run: `Check <script>: exit <code> (<seconds> s)`;
- **Copy** puts the script's own text on the clipboard — exactly what it printed, line endings
  normalised to `\n` (the warning line below is not in it); **Stop** kills the run;
- one run at a time, and a start never lands in the middle of the GUI's own IPC transaction
  (`socket_busy` + exactly one deferred retry, then "KiCad is busy");
- the scripts read the profile FROM DISK: unsaved config edits are invisible to them, which the pane
  says in one line while the working set is dirty. **Footprints vs library** reads the SAVED
  `.kicad_pcb` — save the board in KiCad first;
- the three buttons share the Log's baseline file for `Placement` (`NEW`/`GONE`), exactly like a
  terminal run — see [docs/check_scripts.md](check_scripts.md);
- **three levels, not one** (Ч2б-2): after a run the row's children are ONE node per section that
  HAS problems and one per problem under it, built from the machine report the check writes with
  `--json PATH` (never parsed out of the printed text). A check that writes no report — an old
  script, a refusal, a crash — simply has no children, and its verdict still comes from the exit
  code. An **empty section gets no node**: the row's own count already says how many problems
  there are. Selecting a problem shows its text, `kind`, `where` and `refs` on the right, and the
  selection follows the problem's stable `key` across re-runs (a run always starts from the check's
  ROW — Run is off on a problem — so what the page remembers is the problem you looked at);
- a problem has two doors, and each is enabled only when its promise can be kept: **Go to the tree
  node** (only when the report names a tree AND a node) brings the Trees page to the front and
  selects that node, saying so when the node is not there; **Highlight on board** (only when the
  problem names parts) marks those parts on the overlay layer under its own `check` namespace,
  dropping the previous press's marks first. It never touches your own board selection, and a part
  that is not on the board is named in the status line.

Which checks are offered, where the scripts are found (a repository working copy, walked up to from
the package — an installed build says so instead of guessing) and the command line itself live in
`gui/checks_registry.py`; the tab's Qt half is `gui/docks/checks.py`.

## Tray icon

The **Tray icon** status-bar checkbox creates an OS tray icon with the app's real icon
(`images/kicadstamp.ico`, base64-embedded in `gui/app_icon.py` — the same icon as the window /
Windows taskbar, no images/ file dependency at runtime) and a menu: **Show/Hide**, **Open
fieldstool**, **Quit**.
While checked, closing the window via its title-bar X hides it instead of quitting — reachable
again from the tray (single click/double-click, or the Show/Hide menu item). Unchecked, closing
behaves exactly as without a tray at all — a real quit. The tray menu's **Quit** always does a real
quit either way.

A single-instance guard (`gui/single_instance.py`, `QLocalServer`/`QLocalSocket`-based) means
running `kicadstamp_gui.py` a second time while one is already running doesn't open a second
window — it raises the existing one instead and exits immediately. This guard is always active,
independent of the Tray icon checkbox.

The checkbox state persists across restarts (`gui_state.json`'s `tray_enabled`) — if it was checked
in an earlier session, a later launch starts with it already checked, so the title-bar X hides
instead of quits from the very first close, with no on-screen reminder that this is what will
happen. On Windows specifically, a freshly-shown tray icon commonly lands in the hidden/overflow
tray (the "^" arrow next to the clock) rather than the visible row — "window vanished, no icon
anywhere I can see" does **not** mean the process died; check the overflow arrow first. If the icon
still can't be found, re-running `kicadstamp_gui.py` (the single-instance guard above) raises the
existing hidden window without starting a second process — no need to hunt it down in Task Manager.

## Open fieldstool

The status-bar **Open fieldstool** button (and the tray menu's identical item) un-hides the main
window if it was tray-hidden and shows/raises the **Components** dock — which hosts the embedded
[fieldstool pane](#fieldstool-tab) on the right of its splitter — even if another left-group tab
(Config/Trees) is active or the Components dock was individually closed.

## What's remembered between restarts

Plain JSON in `gui/gui_state.json` (gitignored, human-readable, deliberately not Qt's own
`QSettings`/`saveGeometry()` blob): window position/size, Always on top, Tray icon, Components tree
grouping and its live/"Not yet applied" toggle, the Files dock's root directory and last click, and
all three file-role assignments (Cells/Extractor/Placer). Since 2026-09-05 the master-detail
splitter positions are remembered too — the Config dock's divider (config-tree width vs. its right
QView) is flushed on quit and restored the first time the dock is shown, each Trees-dock page's
divider is remembered per tree, and the **Components** dock's own divider + active left tab
(`components_splitter_sizes` / `components_left_tab`: tree|Pending vs. the fieldstool pane) are
flushed on quit and restored on first show. The embedded fieldstool window keeps its own separate
state file (`gui/fieldstool_gui_state.json`).

## Tests

`tests/gui/` — offscreen (`QT_QPA_PLATFORM=offscreen`, set automatically), no live KiCad
connection needed, part of the default `pytest` run. Board-mutating logic (Placer's Redraw) is
tested with `ApplyPipeline`/`PlacementPlanner` mocked — it verifies the dock builds the right
config and calls the pipeline correctly, never that it actually moves anything. See
`tests/gui/conftest.py` for the fixtures: `qapp`, `main_window` (a bare stub, for dock-level tests),
`real_main_window` (the real `MainWindow`, needed for tray/close/fieldstool-embedding tests),
`fieldstool_window` (a real `gui.fieldstool_window.MainWindow` with a fake connection, for the
fieldstool tab's own staging/Apply logic standalone), `isolated_settings`, `log_dock`.
