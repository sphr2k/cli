from __future__ import annotations

from sphr2k_cli.fuzzy_selector import ProbeState
from sphr2k_cli.k8s_pods.actions import DeleteAction
from sphr2k_cli.k8s_pods.client import PodClient
from sphr2k_cli.k8s_pods.model import Pod
from sphr2k_cli.k8s_pods.parser import parse_pod, parse_pod_details


def pod(name: str = "test-pod", namespace: str = "default") -> Pod:
    return Pod(
        namespace=namespace,
        name=name,
        phase="Running",
        ready="1/1",
        restarts=0,
        age="5m",
        node="node-1",
        containers=("app",),
    )


def test_pod_model_key_and_search_text() -> None:
    p = pod("my-pod", "prod")
    assert p.key == "prod/my-pod"
    assert "prod/my-pod" in p.search_text
    assert "Running" in p.search_text


def test_parse_pod_maps_fields() -> None:
    raw = {
        "metadata": {
            "namespace": "default",
            "name": "test-pod",
            "creationTimestamp": "2026-08-22T10:00:00Z",
        },
        "spec": {
            "nodeName": "node-1",
            "containers": [{"name": "app"}, {"name": "sidecar"}],
        },
        "status": {
            "phase": "Running",
            "hostIP": "10.0.0.1",
            "containerStatuses": [
                {"ready": True, "restartCount": 1},
                {"ready": False, "restartCount": 0},
            ],
        },
    }
    item = parse_pod(raw)
    assert item.namespace == "default"
    assert item.name == "test-pod"
    assert item.phase == "Running"
    assert item.ready == "1/2"
    assert item.restarts == 1
    assert item.node == "node-1"
    assert item.containers == ("app", "sidecar")


def test_parse_pod_details_maps_fields() -> None:
    pod_dict = {
        "metadata": {"namespace": "default", "name": "p", "labels": {"app": "x"}},
        "spec": {
            "nodeName": "node-1",
            "containers": [{"name": "app", "image": "img:1"}],
        },
        "status": {
            "podIP": "10.0.0.1",
            "phase": "Running",
            "containerStatuses": [
                {
                    "name": "app",
                    "ready": True,
                    "restartCount": 2,
                    "state": {"running": {"startedAt": "2026-08-22T10:00:00Z"}},
                }
            ],
        },
    }
    events = [
        {
            "lastTimestamp": "2026-08-22T10:00:00Z",
            "type": "Normal",
            "reason": "Pulled",
            "message": "pulled image",
        }
    ]
    details = parse_pod_details(pod_dict, events)
    assert details.namespace == "default"
    assert details.name == "p"
    assert details.node == "node-1"
    assert details.pod_ip == "10.0.0.1"
    assert details.phase == "Running"
    assert details.labels == {"app": "x"}
    assert details.containers[0].name == "app"
    assert details.containers[0].ready is True
    assert details.containers[0].restarts == 2
    assert details.containers[0].state == "running since 2026-08-22T10:00:00Z"
    assert details.events[0].reason == "Pulled"
    assert details.events[0].message == "pulled image"


def test_parse_pod_details_without_state_or_events() -> None:
    pod_dict = {
        "metadata": {"namespace": "default", "name": "p"},
        "spec": {"containers": [{"name": "app"}]},
        "status": {"containerStatuses": [{"name": "app", "ready": False}]},
    }
    details = parse_pod_details(pod_dict, [])
    assert details.phase == "Unknown"
    assert details.node == ""
    assert details.containers[0].state is None
    assert details.containers[0].image == "-"
    assert details.events == ()


def test_delete_probe_completes_when_gone() -> None:
    probe = DeleteAction(PodClient.__new__(PodClient)).completion_probe(pod())
    result = probe.probe(None)
    assert result.state is ProbeState.SUCCEEDED
    assert "deleted" in (result.message or "")
    assert probe.probe(pod()).state is ProbeState.PENDING
