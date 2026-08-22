from textual.widgets import DataTable, Static

from sphr2k_cli.tui import SPINNER, ArgoTui, HelpScreen, _fuzzy


class FakeK:
    def __init__(self, apps):
        self.apps = apps
        self.calls = []

    def list_applications(self):
        return self.apps

    def sync(self, app, force=False):
        self.calls.append(("sync", app["name"], force))

    def disable_autosync(self, app):
        self.calls.append(("disable", app["name"]))

    def enable_autosync(self, app):
        self.calls.append(("enable", app["name"]))


class SlowK(FakeK):
    def list_applications(self):
        import time

        time.sleep(0.4)
        return self.apps


APPS = [
    {"namespace": "argocd", "name": "envoy", "health": "Healthy", "sync": "Synced", "autosync": "on", "revision": "a"},
    {"namespace": "default", "name": "other", "health": "Degraded", "sync": "OutOfSync", "autosync": "off", "revision": "b"},
]


async def test_mount_renders_rows():
    app = ArgoTui(APPS, FakeK(APPS))
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.query_one(DataTable).row_count == 2


async def test_status_has_left_spinner_glyph():
    app = ArgoTui(APPS, FakeK(APPS))
    async with app.run_test() as pilot:
        await pilot.pause()
        filter_text = app.query_one("#filter", Static).content
        assert filter_text.startswith("filter:")
        # status is idle (space glyph) when no message
        status_text = app.query_one("#status", Static).content
        assert status_text[0] == " "


async def test_refresh_shows_spinner():
    app = ArgoTui(APPS, FakeK(APPS))
    async with app.run_test() as pilot:
        await pilot.pause()
        # per-row inline spinner: mark envoy as pending
        app._pending = {"argocd/envoy"}
        app._busy = True
        app._status_msg = "refreshing…"
        app._render()
        app._paint_status()
        # status line spinner
        first = app.query_one("#status", Static).content[0]
        assert first in SPINNER
        # inline per-row spinner in SPIN column
        table = app.query_one(DataTable)
        assert table.get_cell("argocd/envoy", "SPIN").plain in SPINNER
        app._spin_tick()
        second = app.query_one("#status", Static).content[0]
        assert second in SPINNER and second != first
        # SPIN cell should have advanced
        assert table.get_cell("argocd/envoy", "SPIN").plain in SPINNER
        assert table.get_cell("argocd/envoy", "SPIN").plain == second
        # simulate done -> checkmark
        app._pending = set()
        app._done = {"argocd/envoy"}
        app._busy = False
        app._render()
        app._paint_status()
        assert app.query_one("#status", Static).content[0] == " "
        assert table.get_cell("argocd/envoy", "SPIN").plain == "✓"


async def test_filter():
    app = ArgoTui(APPS, FakeK(APPS))
    async with app.run_test() as pilot:
        await pilot.press("e", "n", "v")
        await pilot.pause()
        table = app.query_one(DataTable)
        assert table.row_count == 1
        row_key = list(table.rows.keys())[0].value
        assert table.get_cell(row_key, "NAME").plain == "envoy"


async def test_toggle_mark():
    app = ArgoTui(APPS, FakeK(APPS))
    async with app.run_test() as pilot:
        await pilot.press("tab")
        await pilot.pause()
        assert app.marked == {"argocd/envoy"}


async def test_sync_action():
    app = ArgoTui(APPS, FakeK(APPS))
    async with app.run_test() as pilot:
        await pilot.press("tab")
        await pilot.press("enter")
        await pilot.pause()
        assert ("sync", "envoy", False) in app.kube.calls


async def test_copy():
    app = ArgoTui(APPS, FakeK(APPS))
    copied = {}
    app._copy = lambda text: copied.setdefault("text", text) or True
    async with app.run_test() as pilot:
        await pilot.press("c")
        await pilot.pause()
        assert copied["text"] == "envoy"


async def test_help_screen():
    app = ArgoTui(APPS, FakeK(APPS))
    async with app.run_test() as pilot:
        await pilot.press("?")
        await pilot.pause()
        assert isinstance(app.screen, HelpScreen)
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, HelpScreen)


async def test_filter_by_health():
    app = ArgoTui(APPS, FakeK(APPS))
    async with app.run_test() as pilot:
        await pilot.press("d", "e", "g", "r", "a")
        await pilot.pause()
        table = app.query_one(DataTable)
        assert table.row_count == 1
        row_key = list(table.rows.keys())[0].value
        assert table.get_cell(row_key, "NAME").plain == "other"


async def test_sort():
    app = ArgoTui(APPS, FakeK(APPS))
    async with app.run_test():

        class E:
            column_key = "NAME"

        app.on_data_table_header_selected(E())
        assert app.sort_field == "name"
        # second click reverses
        app.on_data_table_header_selected(E())
        assert app.sort_reverse is True


def test_fuzzy():
    assert _fuzzy("argocd/envoy", "env")
    assert not _fuzzy("argocd/envoy", "zzz")
