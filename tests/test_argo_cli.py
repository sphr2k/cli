from __future__ import annotations

from sphr2k_cli.argo import ArgoApplication
from sphr2k_cli.tools.argo import match_apps


def application(namespace: str, name: str) -> ArgoApplication:
    return ArgoApplication(
        namespace=namespace,
        name=name,
        health="Healthy",
        sync="Synced",
        autosync_enabled=True,
    )


def test_match_apps_matches_namespace_and_name_case_insensitively() -> None:
    apps = (
        application("argocd", "envoy"),
        application("default", "other"),
    )
    assert match_apps(apps, "ENV") == [apps[0]]
    assert match_apps(apps, "default/") == [apps[1]]
    assert match_apps(apps, "") == list(apps)
