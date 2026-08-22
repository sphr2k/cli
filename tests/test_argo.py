import pytest

from sphr2k_cli.tools import argo


def test_match_apps():
    apps = [{"namespace": "argocd", "name": "envoy"}, {"namespace": "x", "name": "other"}]
    assert argo.match_apps(apps, "envoy") == [apps[0]]
    assert argo.match_apps(apps, "") == apps


def test_scale_invalid_action(monkeypatch):
    monkeypatch.setattr(argo, "K8s", lambda: object())
    with pytest.raises(SystemExit):
        argo.scale("sideways")
