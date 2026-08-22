from sphr2k_cli import kube

APP_FIXTURE = {
    "items": [
        {
            "metadata": {"namespace": "argocd", "name": "envoy"},
            "spec": {"syncPolicy": {"automated": {"enabled": True}}},
            "status": {"health": {"status": "Healthy"}, "sync": {"status": "Synced", "revision": "abc"}},
        },
        {
            "metadata": {"namespace": "default", "name": "noop"},
            "spec": {},
            "status": {},
        },
    ]
}


def _fake_k8s(monkeypatch, *, list_obj=APP_FIXTURE, patch_capture=None):
    fake = type(
        "F",
        (),
        {
            "list_cluster_custom_object": lambda *a, **k: list_obj,
            "patch_namespaced_custom_object": (
                (lambda *a, **k: patch_capture.update(k)) if patch_capture is not None else lambda *a, **k: None
            ),
        },
    )()
    monkeypatch.setattr(kube.client, "CustomObjectsApi", lambda: fake)
    monkeypatch.setattr(kube, "config", type("C", (), {"load_kube_config": lambda *a, **k: None})())


def test_list_applications_parses(monkeypatch):
    _fake_k8s(monkeypatch)
    k = kube.K8s()
    apps = k.list_applications()
    assert apps[0]["name"] == "envoy" and apps[0]["autosync"] == "on"
    assert apps[1]["autosync"] == "off"


def test_disable_autosync_patch_body(monkeypatch):
    captured = {}
    _fake_k8s(monkeypatch, patch_capture=captured)
    k = kube.K8s()
    k.disable_autosync({"namespace": "argocd", "name": "envoy"})
    assert captured["body"]["spec"]["syncPolicy"]["automated"]["enabled"] is False
    assert "ops.homelab.sphr2k.io/autosync-suspended-until" in captured["body"]["metadata"]["annotations"]


def test_enable_autosync_patch_body(monkeypatch):
    captured = {}
    _fake_k8s(monkeypatch, patch_capture=captured)
    k = kube.K8s()
    k.enable_autosync({"namespace": "argocd", "name": "envoy"})
    assert captured["body"]["spec"]["syncPolicy"]["automated"]["enabled"] is True
    assert captured["body"]["metadata"]["annotations"]["ops.homelab.sphr2k.io/autosync-suspended-until"] is None


def test_reconciler_pod_names(monkeypatch):
    pods = {
        "items": [
            {"metadata": {"name": "argocd-application-controller-0"}},
            {"metadata": {"name": "argocd-applicationset-controller-abcde-12345"}},
            {"metadata": {"name": "argocd-server-xyz"}},
        ]
    }
    fake = type("F", (), {"list_namespaced_pod": lambda *a, **k: pods})()
    monkeypatch.setattr(kube.client, "CoreV1Api", lambda: fake)
    monkeypatch.setattr(kube, "config", type("C", (), {"load_kube_config": lambda *a, **k: None})())
    k = kube.K8s()
    out = k.reconciler_pod_names()
    assert out["application-controller"] == ["argocd-application-controller-0"]
    assert out["applicationset-controller"] == ["argocd-applicationset-controller-abcde-12345"]
