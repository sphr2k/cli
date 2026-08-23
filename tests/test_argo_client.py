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


class FakeSession:
    def __init__(self) -> None:
        self.bodies: list[object] = []

    def patch_namespaced_custom_object(
        self,
        *,
        group: str,
        version: str,
        namespace: str,
        plural: str,
        name: str,
        body: object,
    ) -> None:
        self.bodies.append(body)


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
    assert item.last_result == "abcdef1"
    assert item.resource_version == "42"


def test_disable_and_enable_autosync_patch_expected_fields() -> None:
    fake = FakeSession()
    client = object.__new__(ArgoClient)
    client.session = fake

    client.disable_autosync(application())
    disabled = fake.bodies[-1]
    assert disabled["spec"]["syncPolicy"]["automated"]["enabled"] is False

    client.enable_autosync(application())
    enabled = fake.bodies[-1]
    assert enabled["spec"]["syncPolicy"]["automated"]["enabled"] is True
    annotations = enabled["metadata"]["annotations"]
    assert annotations["ops.homelab.sphr2k.io/autosync-suspended-until"] is None
