from __future__ import annotations

from collections.abc import Iterable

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


def run_tui(k: K8s) -> None:
    from textual.app import App, ComposeResult
    from textual.binding import Binding
    from textual.containers import Container
    from textual.widgets import DataTable, Footer, Header

    MARK = "✓"

    class ArgoTui(App):
        CSS = """
        DataTable { height: 1fr; }
        """
        BINDINGS = [  # noqa: RUF012
            Binding("enter", "act('sync')", "Sync"),
            Binding("ctrl+f", "act('force')", "Force sync"),
            Binding("ctrl+a", "act('toggle')", "Toggle autosync"),
            Binding("ctrl+e", "act('enable')", "Enable sync"),
            Binding("tab", "toggle_mark", "Mark row", show=True),
            Binding("r", "refresh", "Refresh"),
            Binding("q", "quit", "Quit"),
        ]

        def __init__(self, apps: list[dict], kube: K8s) -> None:
            super().__init__()
            self.apps = apps
            self.kube = kube
            self.marked: set[str] = set()

        def compose(self) -> ComposeResult:
            yield Header()
            yield Container(DataTable(cursor_type="row"))
            yield Footer()

        def on_mount(self) -> None:
            self.title = "argo"
            self._fill()

        def _fill(self) -> None:
            table = self.query_one(DataTable)
            table.clear(columns=False)
            if not table.columns:
                table.add_column(" ", key="MARK")
                table.add_columns("NAMESPACE", "NAME", "HEALTH", "SYNC", "AUTOSYNC", "REVISION")
            for app in self.apps:
                key = f"{app['namespace']}/{app['name']}"
                table.add_row(
                    " ",
                    app["namespace"],
                    app["name"],
                    app["health"],
                    app["sync"],
                    app["autosync"],
                    app["revision"],
                    key=key,
                )

        def _selected_keys(self) -> list[str]:
            if self.marked:
                return list(self.marked)
            table = self.query_one(DataTable)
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

        def action_refresh(self) -> None:
            self.apps = self.kube.list_applications()
            self.marked.clear()
            self._fill()

        def action_act(self, kind: str) -> None:
            keys = self._selected_keys()
            apply_action(self.kube, self.apps, keys, kind)
            self.action_refresh()

    apps = k.list_applications()
    ArgoTui(apps, k).run()
