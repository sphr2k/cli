from __future__ import annotations

from sphr2k_cli.argo.client import ArgoClient
from sphr2k_cli.argo.model import ArgoApplication
from sphr2k_cli.argo.parser import parse_application


RAW_APPLICATION = {
    "metadata": {
        "namespace": "argocd",
        "name": "envoy",
        "resourceVersion": "42",
    },
    "spec": {"syncPolicy": {"automated": {"enabled": True}}},
    "status": {
        "health": {"status": "Healthy"},
        "sync": {"status": "Synced", "revision": "abcdef123456"},
        "operationState": {
            "phase": "Succeeded",
            "startedAt": "2026-08-22T10:00:00Z",
            "finishedAt": "2026-08-22T10:00:01Z",
            "syncResult": {"revision": "abcdef123456"},
        },
        "history": [{"revision": "1234567890abcdef"}],
    },
}


class FakeCustom:
    def __init__(self) -> None:
        self.body: object | None = None

    def patch_namespaced_custom_object(self, **kwargs):
        self.body = kwargs["body"]
        return {}


def application() -> ArgoApplication:
    return ArgoApplication(
        namespace="argocd",
        name="envoy",
        health="Healthy",
        sync="Synced",
        autosync_enabled=True,
    )


def test_parse_application_returns_typed_model() -> None:
    item = parse_application(RAW_APPLICATION)
    assert isinstance(item, ArgoApplication)
    assert item.key == "argocd/envoy"
    assert item.autosync_enabled is True
    assert item.operation_status == "Sync OK"
    assert item.comment == "render: 12345678"
    assert item.last_result == "to abcdef1"
    assert item.resource_version == "42"


def test_disable_and_enable_autosync_patch_expected_fields() -> None:
    fake = FakeCustom()
    client = object.__new__(ArgoClient)
    client.custom = fake

    client.disable_autosync(application())
    assert fake.body is not None
    disabled = fake.body
    assert disabled["spec"]["syncPolicy"]["automated"]["enabled"] is False

    client.enable_autosync(application())
    assert fake.body is not None
    enabled = fake.body
    assert enabled["spec"]["syncPolicy"]["automated"]["enabled"] is True
    annotations = enabled["metadata"]["annotations"]
    assert annotations["ops.homelab.sphr2k.io/autosync-suspended-until"] is None
