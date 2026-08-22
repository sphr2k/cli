from sphr2k_cli import tui


class FakeK:
    def __init__(self):
        self.calls = []

    def sync(self, app, force=False):
        self.calls.append(("sync", app["name"], force))

    def disable_autosync(self, app):
        self.calls.append(("disable", app["name"]))

    def enable_autosync(self, app):
        self.calls.append(("enable", app["name"]))


def test_apply_action_kinds():
    apps = [
        {"namespace": "argocd", "name": "envoy"},
        {"namespace": "default", "name": "other"},
    ]
    k = FakeK()
    acted = tui.apply_action(k, apps, ["argocd/envoy", "default/other"], "force")
    assert acted == ["argocd/envoy", "default/other"]
    assert k.calls == [("sync", "envoy", True), ("sync", "other", True)]


def test_apply_action_disable_enable():
    apps = [{"namespace": "argocd", "name": "envoy"}]
    k = FakeK()
    tui.apply_action(k, apps, ["argocd/envoy"], "disable")
    tui.apply_action(k, apps, ["argocd/envoy"], "enable")
    assert k.calls == [("disable", "envoy"), ("enable", "envoy")]


def test_fuzzy_match():
    assert tui._fuzzy("argocd/envoy", "")
    assert tui._fuzzy("argocd/envoy", "env")
    assert tui._fuzzy("argocd/envoy", "aeoy")  # subsequence
    assert not tui._fuzzy("argocd/envoy", "zzz")
    assert not tui._fuzzy("argocd/envoy", "xyz")


def test_apply_action_toggle():
    on = [{"namespace": "argocd", "name": "envoy", "autosync": "on"}]
    off = [{"namespace": "argocd", "name": "envoy", "autosync": "off"}]
    k = FakeK()
    tui.apply_action(k, on, ["argocd/envoy"], "toggle")
    assert k.calls == [("disable", "envoy")]
    k2 = FakeK()
    tui.apply_action(k2, off, ["argocd/envoy"], "toggle")
    assert k2.calls == [("enable", "envoy")]


def test_apply_action_unknown_key_ignored():
    apps = [{"namespace": "argocd", "name": "envoy"}]
    k = FakeK()
    acted = tui.apply_action(k, apps, ["nope/missing"], "sync")
    assert acted == []
    assert k.calls == []
