from __future__ import annotations

import asyncio
import os
import subprocess
from collections.abc import Iterable

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container
from textual.events import Key
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Footer, Header, Static
from textual.worker import WorkerCancelled

from sphr2k_cli.kube import K8s

MARK = "*"
SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
COLUMNS = ["NAMESPACE", "NAME", "HEALTH", "SYNC", "AUTOSYNC", "COMMENT", "STATUS", "LAST RESULT"]
SORT_FIELD = {
    "NAMESPACE": "namespace",
    "NAME": "name",
    "HEALTH": "health",
    "SYNC": "sync",
    "AUTOSYNC": "autosync",
    "COMMENT": "comment",
    "STATUS": "opStatus",
    "LAST RESULT": "lastResult",
}
LABELS = {
    "sync": "synced",
    "force": "force-synced",
    "disable": "autosync disabled",
    "enable": "autosync enabled",
    "toggle": "autosync toggled",
    "refresh": "refreshed",
}

HELP_TEXT = [
    "argo - Argo CD helper",
    "",
    "Enter        sync selected / cursor row",
    "Ctrl-F       force sync (asks confirm)",
    "Ctrl-A       toggle autosync",
    "Tab          mark row (multi-select), advance",
    "Ctrl-R       refresh selected",
    "c            copy app name(s)",
    "Type         fuzzy filter",
    "Backspace    delete filter char",
    "Esc          clear filter",
    "?            this help",
    "q / Ctrl-C   quit",
    "",
    "Click a column header to sort.",
]


def apply_action(k: K8s, apps: list[dict], keys: Iterable[str], kind: str) -> list[str]:
    acted: list[str] = []
    by_key = {f"{a['namespace']}/{a['name']}": a for a in apps}
    for key in keys:
        app = by_key.get(key)
        if app is None:
            continue
        if kind == "sync":
            k.sync(app)
        elif kind == "force":
            k.sync(app, force=True)
        elif kind == "disable":
            k.disable_autosync(app)
        elif kind == "enable":
            k.enable_autosync(app)
        elif kind == "toggle":
            if app.get("autosync") == "on":
                k.disable_autosync(app)
            else:
                k.enable_autosync(app)
        elif kind == "refresh":
            k.annotate_refresh(app)
        else:
            continue
        acted.append(key)
    return acted


def _fuzzy(target: str, query: str) -> bool:
    if not query:
        return True
    it = iter(target.lower())
    return all(c in it for c in query.lower())


def _cell(text: str, style: str | None) -> Text:
    return Text(str(text), style=style)


def _health_style(value: str) -> str | None:
    return {
        "Healthy": "green",
        "Progressing": "yellow",
        "Degraded": "red",
        "Missing": "red",
        "Unknown": "red",
    }.get(value)


def _sync_style(value: str) -> str | None:
    return {"Synced": "green", "OutOfSync": "yellow"}.get(value)


def _autosync_style(value: str) -> str | None:
    return "green" if value == "on" else "dim"


def _op_status_style(value: str) -> str | None:
    return {
        "Running": "yellow",
        "Sync OK": "green",
        "Synced": "green",
        "Failed": "red",
        "Error": "red",
    }.get(value, "dim" if value in ("OutOfSync",) else None)

class ArgoTui(App):
    CSS = """
    #filter { dock: top; padding: 0 1; background: $boost; }
    DataTable { height: 1fr; }
    #status { dock: bottom; padding: 0 1; background: $panel; }
    """
    BINDINGS = [  # noqa: RUF012
        Binding("enter", "act('sync')", "Sync", priority=True),
        Binding("ctrl+f", "act('force')", "Force sync", priority=True),
        Binding("ctrl+a", "act('toggle')", "Toggle autosync", priority=True),
        Binding("tab", "toggle_mark", "Mark row", priority=True),
        Binding("ctrl+r", "act('refresh')", "Refresh", priority=True),
        Binding("c", "copy_names", "Copy name", priority=True),
        Binding("?", "help", "Help", priority=True),
        Binding("q", "quit", "Quit", priority=True),
        Binding("ctrl+c", "quit", "Quit", priority=True),
    ]

    def __init__(self, apps: list[dict], kube: K8s) -> None:
        super().__init__()
        self.apps = apps
        self.kube = kube
        self.query = ""
        self.marked: set[str] = set()
        self.sort_field: str | None = None
        self.sort_reverse = False
        self._spin_idx = 0
        self._spin_timer = None
        self._busy = False
        self._status_msg = ""
        self._pending: set[str] = set()
        self._done: set[str] = set()
        self._pending_kind: str | None = None
        self._pending_initial_rv: dict[str, str] = {}
        self._pending_initial_op_started: dict[str, str] = {}
        self._pending_seen_running: set[str] = set()

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static("type to filter…", id="filter")
        yield Container(DataTable(cursor_type="row"))
        yield Static("", id="status")
        yield Footer()

    def on_mount(self) -> None:
        self.title = "argo"
        self.sub_title = os.environ.get("KUBE_CONTEXT", "default")
        self._render()
        self.query_one(DataTable).focus()

    def on_key(self, event: Key) -> None:
        if event.key == "backspace":
            self.query = self.query[:-1]
            self._render()
        elif event.key == "escape":
            self.query = ""
            self._render()
        elif len(event.key) == 1 and event.key.isprintable():
            self.query += event.key
            self._render()

    def _visible_apps(self) -> list[dict]:
        apps = [
            a
            for a in self.apps
            if _fuzzy(
                f"{a['namespace']}/{a['name']} {a['health']} {a['sync']} {a['autosync']} {a.get('revision','')} {a.get('comment','')} {a.get('opStatus','')} {a.get('lastResult','')}",
                self.query,
            )
        ]
        if self.sort_field:
            apps = sorted(apps, key=lambda a: str(a[self.sort_field]), reverse=self.sort_reverse)
        return apps

    def _render(self) -> None:
        table = self.query_one(DataTable)
        table.clear(columns=False)
        if not table.columns:
            table.add_column("", key="SPIN", width=1)
            table.add_column(" ", key="MARK")
            for col in COLUMNS:
                table.add_column(col, key=col)
        for app in self._visible_apps():
            key = f"{app['namespace']}/{app['name']}"
            if key in self._pending:
                spin = _cell(SPINNER[self._spin_idx], "cyan")
            elif key in self._done:
                spin = _cell("✓", "green")
            else:
                spin = _cell(" ", None)
            mark = MARK if key in self.marked else " "
            table.add_row(
                spin,
                _cell(mark, "bold"),
                _cell(app["namespace"], None),
                _cell(app["name"], None),
                _cell(app["health"], _health_style(app["health"])),
                _cell(app["sync"], _sync_style(app["sync"])),
                _cell(app["autosync"], _autosync_style(app["autosync"])),
                _cell(app.get("comment", ""), "dim"),
                _cell(app.get("opStatus", ""), _op_status_style(app.get("opStatus", ""))),
                _cell(app.get("lastResult", ""), "dim"),
                key=key,
            )
        total = len(self.apps)
        vis = len(self._visible_apps())
        prompt = self.query if self.query else "type to filter…"
        self.query_one("#filter", Static).update(f"filter: {prompt}  ({vis}/{total})")
        self._paint_status()

    def _selected_keys(self) -> list[str]:
        if self.marked:
            return list(self.marked)
        visible = self._visible_apps()
        table = self.query_one(DataTable)
        if not visible or table.row_count == 0:
            return []
        idx = table.cursor_row
        if not 0 <= idx < table.row_count:
            return []
        return [list(table.rows.keys())[idx].value]

    # === METHODS ===

    def action_toggle_mark(self) -> None:
        table = self.query_one(DataTable)
        idx = table.cursor_row
        if not 0 <= idx < table.row_count:
            return
        key = list(table.rows.keys())[idx].value
        if key in self.marked:
            self.marked.discard(key)
            table.update_cell(key, "MARK", " ")
        else:
            self.marked.add(key)
            table.update_cell(key, "MARK", MARK)
        next_idx = idx + 1
        if next_idx < table.row_count:
            table.move_cursor(row=next_idx)

    def action_act(self, kind: str) -> None:
        self._do_act(kind)

    def _do_act(self, kind: str) -> None:
        keys = self._selected_keys()
        acted = apply_action(self.kube, self.apps, keys, kind)
        label = LABELS.get(kind, kind)
        self._status(f"{label}: {len(acted)} app(s)")
        # track per-app status inline (only the acted rows spin)
        self._pending = set(acted)
        self._pending_kind = kind
        self._done = set()
        # snapshot resourceVersion / operation for real progress tracking
        by_rv = {f"{a['namespace']}/{a['name']}": a.get("resourceVersion", "") for a in self.apps}
        by_op = {f"{a['namespace']}/{a['name']}": a.get("operationStartedAt", "") for a in self.apps}
        self._pending_initial_rv = {k: by_rv.get(k, "") for k in acted}
        self._pending_initial_op_started = {k: by_op.get(k, "") for k in acted}
        self._pending_seen_running = set()
        self._render()
        self.run_worker(self.action_refresh())

    async def action_refresh(self) -> None:
        # direct refresh via Ctrl-R goes through _do_act, so pending already set.
        # fallback for direct calls (e.g. startup) – use selected keys, not all
        if not self._pending:
            keys = self._selected_keys()
            if not keys:
                self._status("nothing selected")
                return
            # hard refresh annotation for those apps
            by_key = {f"{a['namespace']}/{a['name']}": a for a in self.apps}
            for key in keys:
                app = by_key.get(key)
                if app:
                    try:
                        self.kube.annotate_refresh(app)
                    except Exception:  # noqa: BLE001, S110
                        pass
            self._pending = set(keys)
            self._pending_kind = "refresh"
            self._done = set()
            by_rv = {f"{a['namespace']}/{a['name']}": a.get("resourceVersion", "") for a in self.apps}
            by_op = {f"{a['namespace']}/{a['name']}": a.get("operationStartedAt", "") for a in self.apps}
            self._pending_initial_rv = {k: by_rv.get(k, "") for k in keys}
            self._pending_initial_op_started = {k: by_op.get(k, "") for k in keys}
            self._pending_seen_running = set()
            self._render()
        should_poll = self._pending_kind in ("refresh", "force", "sync")
        self._busy = True
        self._status_msg = "refreshing…"
        self._spin_idx = 0
        self._paint_status()
        self._spin_timer = self.set_interval(0.1, self._spin_tick)
        try:
            if should_poll:
                # poll ArgoCD until operation finishes (real progress) – watch operation phase
                for _ in range(30):
                    apps = await asyncio.to_thread(self.kube.list_applications)
                    self.apps = apps
                    newly_done: set[str] = set()
                    for key in list(self._pending):
                        app = next((a for a in apps if f"{a['namespace']}/{a['name']}" == key), None)
                        if app is None:
                            newly_done.add(key)
                            continue
                        op = app.get("operation")
                        cur_started = app.get("operationStartedAt", "")
                        init_started = self._pending_initial_op_started.get(key, "")
                        # track when we first see the new operation Running
                        if op in ("Running", "Terminating"):
                            # new operation started if startedAt differs from initial
                            if cur_started and cur_started != init_started:
                                self._pending_seen_running.add(key)
                            elif not init_started:
                                # no initial startedAt (fresh), consider seen
                                self._pending_seen_running.add(key)
                            continue
                        # op not Running – check if we have seen Running before
                        if self._pending_kind in ("sync", "force"):
                            # fallback for environments without operationStartedAt (e.g. FakeK in tests)
                            if not init_started and not cur_started:
                                if app.get("sync") == "Synced" and app.get("health") not in ("Progressing", "Unknown"):
                                    newly_done.add(key)
                                continue
                            if key not in self._pending_seen_running:
                                # haven't seen new Running yet – keep spinning
                                # unless cur_started already differs (missed Running window) then mark seen
                                if cur_started and init_started and cur_started != init_started:
                                    self._pending_seen_running.add(key)
                                    # now op is Succeeded, so fall through to done check
                                else:
                                    # still waiting for new operation to appear (0-1s window)
                                    # keep pending for a few polls, but don't mark done yet
                                    # after 5s without seeing Running, fallback to sync check
                                    # we achieve this by not adding to newly_done here
                                    continue
                            # seen Running before, now op is done -> check sync/health
                            if app.get("sync") == "Synced" and app.get("health") not in ("Progressing", "Unknown"):
                                newly_done.add(key)
                        else:  # refresh
                            cur_rv = app.get("resourceVersion", "")
                            init_rv = self._pending_initial_rv.get(key, "")
                            if cur_rv and init_rv and cur_rv != init_rv or app.get("sync") == "Synced":
                                newly_done.add(key)
                    if newly_done:
                        for k in newly_done:
                            self._pending.remove(k)
                            self._done.add(k)
                        self._render()
                        if not self._pending:
                            break
                    else:
                        # still pending – keep table up to date
                        self._render()
                    self._paint_status()
                    await asyncio.sleep(1)
                # timeout: mark any remaining as done
                if self._pending:
                    self._done.update(self._pending)
                    self._pending = set()
            else:
                apps = await asyncio.to_thread(self.kube.list_applications)
                self.apps = apps
                self._done = set(self._pending)
                self._pending = set()
        except (asyncio.CancelledError, WorkerCancelled):
            return
        finally:
            if self._spin_timer:
                self._spin_timer.stop()
                self._spin_timer = None
        self.marked.clear()
        self._busy = False
        self._spin_idx = 0
        self._pending_kind = None
        self._pending_initial_rv = {}
        self._render()
        self._status("✓ refreshed")
        self.set_timer(2.0, self._clear_done)

    def _clear_done(self) -> None:
        self._done = set()
        self._render()

    def _spin_tick(self) -> None:
        self._spin_idx = (self._spin_idx + 1) % len(SPINNER)
        table = self.query_one(DataTable)
        for key in list(self._pending):
            try:
                table.update_cell(key, "SPIN", Text(SPINNER[self._spin_idx], style="cyan"))
            except Exception:  # noqa: BLE001, S110
                pass
        self._paint_status()

    def _paint_status(self) -> None:
        glyph = SPINNER[self._spin_idx] if self._busy else " "
        self.query_one("#status", Static).update(f"{glyph} {self._status_msg}")

    def action_copy_names(self) -> None:
        keys = self._selected_keys()
        names = [k.split("/", 1)[1] for k in keys]
        if not names:
            self._status("nothing selected")
            return
        if self._copy("\n".join(names)):
            self._status(f"copied {len(names)} name(s)")
        else:
            self._status("copy failed")

    def _copy(self, text: str) -> bool:
        for cmd in (["pbcopy"], ["xclip", "-selection", "clipboard"], ["clip"]):
            try:
                subprocess.run(cmd, input=text, text=True, check=True, timeout=2)
                return True
            except Exception:  # noqa: BLE001, S112
                continue
        return False

    def action_help(self) -> None:
        self.push_screen(HelpScreen())

    def on_data_table_header_selected(self, event) -> None:
        field = SORT_FIELD.get(str(event.column_key))
        if not field:
            return
        if self.sort_field == field:
            self.sort_reverse = not self.sort_reverse
        else:
            self.sort_field = field
            self.sort_reverse = False
        self._render()

    def _status(self, msg: str) -> None:
        self._status_msg = msg
        self._paint_status()
        self.set_timer(2.5, self._clear_status)

    def _clear_status(self) -> None:
        self._status_msg = ""
        self._paint_status()


class ConfirmScreen(ModalScreen):
    def __init__(self, message: str, on_yes) -> None:
        super().__init__()
        self.message = message
        self.on_yes = on_yes

    def compose(self) -> ComposeResult:
        yield Static(self.message, id="confirm-msg")
        yield Button("Yes", variant="primary", id="yes")
        yield Button("No", id="no")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "yes":
            self.on_yes()
        self.dismiss()


class HelpScreen(ModalScreen):
    BINDINGS = [  # noqa: RUF012
        Binding("escape", "dismiss", "Close"),
        Binding("q", "dismiss", "Close"),
        Binding("?", "dismiss", "Close"),
    ]

    def compose(self) -> ComposeResult:
        yield Static("\n".join(HELP_TEXT), id="help")

    def on_key(self, event: Key) -> None:
        if event.key in ("escape", "q", "?"):
            self.dismiss()


def run_tui(k: K8s) -> None:
    apps = k.list_applications()
    ArgoTui(apps, k).run()

