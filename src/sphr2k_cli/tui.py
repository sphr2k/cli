from __future__ import annotations

from collections.abc import Iterable

from textual.events import Key

from sphr2k_cli.kube import K8s


def apply_action(k: K8s, apps: list[dict], keys: Iterable[str], kind: str) -> list[str]:
    """Apply `kind` (sync|force|disable|enable|toggle) to the apps identified by `ns/name` keys.

    Returns the list of keys that were actually acted on.
    """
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
        else:
            continue
        acted.append(key)
    return acted


def _fuzzy(target: str, query: str) -> bool:
    if not query:
        return True
    it = iter(target.lower())
    return all(c in it for c in query.lower())


def run_tui(k: K8s) -> None:
    from textual.app import App, ComposeResult
    from textual.binding import Binding
    from textual.containers import Container
    from textual.widgets import DataTable, Footer, Header, Static

    MARK = "✓"
    SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
    LABELS = {
        "sync": "synced",
        "force": "force-synced",
        "disable": "autosync disabled",
        "enable": "autosync enabled",
        "toggle": "autosync toggled",
    }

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
            Binding("ctrl+r", "refresh", "Refresh", priority=True),
            Binding("q", "quit", "Quit", priority=True),
            Binding("ctrl+c", "quit", "Quit", priority=True),
        ]

        def __init__(self, apps: list[dict], kube: K8s) -> None:
            super().__init__()
            self.apps = apps
            self.kube = kube
            self.query = ""
            self.marked: set[str] = set()

        def compose(self) -> ComposeResult:
            yield Header()
            yield Static("type to filter…", id="filter")
            yield Container(DataTable(cursor_type="row"))
            yield Static("", id="status")
            yield Footer()

        def on_mount(self) -> None:
            self.title = "argo"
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
            return [a for a in self.apps if _fuzzy(f"{a['namespace']}/{a['name']}", self.query)]

        def _render(self) -> None:
            table = self.query_one(DataTable)
            table.clear(columns=False)
            if not table.columns:
                table.add_column(" ", key="MARK")
                table.add_columns("NAMESPACE", "NAME", "HEALTH", "SYNC", "AUTOSYNC", "REVISION")
            for app in self._visible_apps():
                key = f"{app['namespace']}/{app['name']}"
                mark = MARK if key in self.marked else " "
                table.add_row(
                    mark,
                    app["namespace"],
                    app["name"],
                    app["health"],
                    app["sync"],
                    app["autosync"],
                    app["revision"],
                    key=key,
                )
            prompt = self.query if self.query else "type to filter…"
            self.query_one("#filter", Static).update(f"filter: {prompt}")

        def _selected_keys(self) -> list[str]:
            if self.marked:
                return list(self.marked)
            table = self.query_one(DataTable)
            if table.row_count == 0:
                return []
            row = table.get_row_at(table.cursor_row)
            return [f"{row[1]}/{row[2]}"]

        def action_toggle_mark(self) -> None:
            table = self.query_one(DataTable)
            row = table.get_row_at(table.cursor_row)
            key = f"{row[1]}/{row[2]}"
            if key in self.marked:
                self.marked.discard(key)
                table.update_cell(key, "MARK", " ")
            else:
                self.marked.add(key)
                table.update_cell(key, "MARK", MARK)
            # fzf-like: advance cursor to the next row for rapid multi-select
            next_row = table.cursor_row + 1
            if next_row < table.row_count:
                table.move_cursor(row=next_row)

        async def action_refresh(self) -> None:
            self._spin_idx = 0
            self._spin_timer = self.set_interval(0.1, self._spin_tick)
            try:
                apps = await self.run_worker(
                    lambda: self.kube.list_applications(), thread=True, exclusive=True
                )
            finally:
                self._spin_timer.stop()
            self.apps = apps
            self.marked.clear()
            self._render()
            self._status("✓ refreshed")

        def _spin_tick(self) -> None:
            self._spin_idx = (self._spin_idx + 1) % len(SPINNER)
            self.query_one("#status", Static).update(f"{SPINNER[self._spin_idx]} refreshing…")

        def action_act(self, kind: str) -> None:
            keys = self._selected_keys()
            acted = apply_action(self.kube, self.apps, keys, kind)
            label = LABELS.get(kind, kind)
            self._status(f"{label}: {len(acted)} app(s)")
            self.action_refresh()

        def _status(self, msg: str) -> None:
            self.query_one("#status", Static).update(msg)
            self.set_timer(2.5, lambda: self.query_one("#status", Static).update(""))

    apps = k.list_applications()
    ArgoTui(apps, k).run()
