from __future__ import annotations

import pytest
from kubernetes.client.exceptions import ApiException

from sphr2k_cli.kube import KubeApiError, KubeConfigError, KubeSession, load_kube_config


def _make_session(monkeypatch: pytest.MonkeyPatch) -> tuple[KubeSession, list[str]]:
    """A session with config loading stubbed (no real kubeconfig needed)."""
    loads: list[str] = []

    def fake_load() -> None:
        loads.append("load")

    monkeypatch.setattr("sphr2k_cli.kube.load_kube_config", fake_load)
    session = KubeSession()
    return session, loads


def test_load_kube_config_forwards_kube_context(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str | None] = []
    monkeypatch.setattr(
        "kubernetes.config.load_kube_config",
        lambda context=None: calls.append(context),
    )
    monkeypatch.setenv("KUBE_CONTEXT", "my-ctx")
    load_kube_config()
    assert calls == ["my-ctx"]


def test_load_kube_config_without_context_passes_none(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str | None] = []
    monkeypatch.setattr(
        "kubernetes.config.load_kube_config",
        lambda context=None: calls.append(context),
    )
    monkeypatch.delenv("KUBE_CONTEXT", raising=False)
    load_kube_config()
    assert calls == [None]


def test_load_kube_config_failure_raises_kube_config_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(context: str | None = None) -> None:
        raise FileNotFoundError("no kubeconfig")

    monkeypatch.setattr("kubernetes.config.load_kube_config", boom)
    with pytest.raises(KubeConfigError, match="failed to load kubeconfig"):
        load_kube_config()


def test_session_not_initialized_on_config_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(context: str | None = None) -> None:
        raise FileNotFoundError("no kubeconfig")

    monkeypatch.setattr("kubernetes.config.load_kube_config", boom)
    with pytest.raises(KubeConfigError):
        KubeSession()


def test_401_reloads_and_retries_once(monkeypatch: pytest.MonkeyPatch) -> None:
    session, loads = _make_session(monkeypatch)
    attempts = 0

    def operation() -> str:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise ApiException(status=401, reason="Unauthorized")
        return "ok"

    assert session._retry(operation) == "ok"
    assert attempts == 2
    assert loads == ["load", "load"]  # initial load + reload before retry


def test_second_401_propagates_as_api_error(monkeypatch: pytest.MonkeyPatch) -> None:
    session, loads = _make_session(monkeypatch)
    attempts = 0

    def operation() -> str:
        nonlocal attempts
        attempts += 1
        raise ApiException(status=401, reason="Unauthorized")

    with pytest.raises(KubeApiError) as exc:
        session._retry(operation)
    assert attempts == 2  # exactly one retry
    assert exc.value.status == 401
    assert loads == ["load", "load"]


def test_non_401_propagates_without_retry_or_reload(monkeypatch: pytest.MonkeyPatch) -> None:
    session, loads = _make_session(monkeypatch)
    attempts = 0

    def operation() -> str:
        nonlocal attempts
        attempts += 1
        raise ApiException(status=403, reason="Forbidden")

    with pytest.raises(KubeApiError) as exc:
        session._retry(operation)
    assert attempts == 1
    assert exc.value.status == 403
    assert exc.value.reason == "Forbidden"
    assert loads == ["load"]  # no reload for non-401


def test_non_api_exception_passes_through(monkeypatch: pytest.MonkeyPatch) -> None:
    session, _ = _make_session(monkeypatch)

    def operation() -> str:
        raise ConnectionError("network down")

    with pytest.raises(ConnectionError):
        session._retry(operation)


def test_api_error_message_includes_status_reason_body() -> None:
    error = KubeApiError(403, "Forbidden", "denied")
    assert str(error) == "status=403, reason=Forbidden, body=denied"


def test_api_error_truncates_long_body() -> None:
    error = KubeApiError(500, "Internal", "x" * 600)
    message = str(error)
    assert message.endswith("...")
    assert len(message) < 600


def test_api_error_without_details_has_fallback_message() -> None:
    assert str(KubeApiError(None, None, None)) == "kubernetes api error"
