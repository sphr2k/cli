# pyright: reportUnknownArgumentType=false, reportUnknownLambdaType=false, reportUnknownMemberType=false, reportUnknownVariableType=false, reportGeneralTypeIssues=false, reportOptionalMemberAccess=false, reportAttributeAccessIssue=false, reportReturnType=false
"""Shared Kubernetes session boundary.

The ``kubernetes`` package ships no type information, so every SDK symbol
is ``Unknown`` to Pyright. This module is the single place that calls the
SDK:

- it loads the kubeconfig (honoring ``KUBE_CONTEXT``) and raises
  :class:`KubeConfigError` instead of terminating the process;
- it applies the one-time 401 retry to every operation;
- it converts SDK ``ApiException``s into the typed :class:`KubeApiError`
  (non-401 errors are never retried or swallowed; they reach the caller
  with status/reason/body intact);
- it gives each SDK operation an explicit typed signature so domain
  modules (argo, k8s_pods) stay strictly typed without suppressions.

Domain code depends on this module; this module never depends on domain
code.
"""

from __future__ import annotations

import datetime
import os
from collections.abc import Callable, Iterator, Mapping
from typing import Protocol, TypeVar

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException
from kubernetes.stream import stream

R = TypeVar("R")


class KubeConfigError(Exception):
    """Kubeconfig loading failed; no usable session exists."""


class KubeApiError(Exception):
    """A Kubernetes API call failed (non-401, or 401 after one retry)."""

    def __init__(self, status: int | None, reason: str | None, body: str | None) -> None:
        self.status = status
        self.reason = reason
        self.body = body
        parts: list[str] = []
        if status is not None:
            parts.append(f"status={status}")
        if reason:
            parts.append(f"reason={reason}")
        if body:
            parts.append(f"body={body[:500]}{'...' if len(body) > 500 else ''}")
        super().__init__(", ".join(parts) or "kubernetes api error")


def load_kube_config() -> None:
    """Load the kubeconfig, honoring ``KUBE_CONTEXT``.

    Raises:
        KubeConfigError: if the kubeconfig cannot be loaded.
    """
    try:
        context = os.environ.get("KUBE_CONTEXT")
        config.load_kube_config(context=context)
    except Exception as error:
        raise KubeConfigError(f"failed to load kubeconfig: {error}") from error


def _api_error(error: ApiException) -> KubeApiError:
    body = getattr(error, "body", None)
    text = str(body).strip() if body else None
    return KubeApiError(error.status, error.reason, text)


def _camel_key(key: str) -> str:
    parts = key.split("_")
    return parts[0] + "".join(part.title() for part in parts[1:])


def _api_shape(value: object) -> object:
    """Normalize an SDK model dict to the API's camelCase JSON shape.

    ``V1Pod.to_dict()`` emits snake_case keys; the API wire format (and the
    domain parsers) use camelCase.
    """
    if isinstance(value, dict):
        return {_camel_key(str(key)): _api_shape(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_api_shape(item) for item in value]
    if isinstance(value, datetime.datetime):
        return value.isoformat()
    return value


class _LogStream(Protocol):
    """Streaming log response (urllib3 HTTPResponse at runtime)."""

    def __iter__(self) -> Iterator[bytes]: ...

    def read(self) -> bytes: ...


class _ExecStream(Protocol):
    """Interactive websocket exec session (WSClient at runtime).

    ``stream()`` is used without ``binary=True``, so the WSClient delivers
    text (``str``) on stdout/stderr.
    """

    def is_open(self) -> bool: ...

    def write_stdin(self, data: str) -> None: ...

    def update(self, timeout: float | None = None) -> None: ...

    def read_stdout(self) -> str: ...

    def read_stderr(self) -> str: ...

    def close(self) -> None: ...


class KubeSession:
    """Typed, retrying access to the Kubernetes API.

    Constructing a session loads the kubeconfig first; on failure a
    :class:`KubeConfigError` is raised and no session is returned (no
    partially initialized clients).
    """

    def __init__(self) -> None:
        load_kube_config()
        self._core = client.CoreV1Api()
        self._apps = client.AppsV1Api()
        self._custom = client.CustomObjectsApi()

    def _retry[R](self, operation: Callable[[], R]) -> R:
        """Run an SDK operation, retrying at most once after a 401.

        A 401 reloads the kubeconfig and retries the operation exactly
        once. A second 401, or any non-401 API error, is converted to
        :class:`KubeApiError` and raised.
        """
        try:
            return operation()
        except ApiException as error:
            if error.status != 401:
                raise _api_error(error) from error
            load_kube_config()
            try:
                return operation()
            except ApiException as second:
                raise _api_error(second) from second

    # -- custom objects (used by Argo CD) --

    def list_cluster_custom_object(
        self, group: str, version: str, plural: str
    ) -> Mapping[str, object]:
        return self._retry(lambda: self._custom.list_cluster_custom_object(group, version, plural))

    def list_namespaced_custom_object(
        self, group: str, version: str, namespace: str, plural: str
    ) -> Mapping[str, object]:
        return self._retry(
            lambda: self._custom.list_namespaced_custom_object(group, version, namespace, plural)
        )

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
        self._retry(
            lambda: self._custom.patch_namespaced_custom_object(
                group=group,
                version=version,
                namespace=namespace,
                plural=plural,
                name=name,
                body=body,
            )
        )

    # -- workloads --

    def patch_namespaced_deployment(self, name: str, namespace: str, body: object) -> None:
        self._retry(lambda: self._apps.patch_namespaced_deployment(name, namespace, body))

    def patch_namespaced_stateful_set(self, name: str, namespace: str, body: object) -> None:
        self._retry(lambda: self._apps.patch_namespaced_stateful_set(name, namespace, body))

    # -- pods --

    def list_pods(self, namespace: str | None = None) -> list[Mapping[str, object]]:
        """List pods as raw dicts in the API's camelCase JSON shape."""
        if namespace is None:
            pod_list = self._retry(lambda: self._core.list_pod_for_all_namespaces())
        else:
            pod_list = self._retry(lambda: self._core.list_namespaced_pod(namespace))
        return [_api_shape(pod.to_dict()) for pod in (pod_list.items or [])]

    def delete_pod(self, name: str, namespace: str) -> None:
        self._retry(lambda: self._core.delete_namespaced_pod(name, namespace))

    def read_pod(self, name: str, namespace: str) -> Mapping[str, object]:
        pod = self._retry(lambda: self._core.read_namespaced_pod(name, namespace))
        return _api_shape(pod.to_dict())

    def list_pod_events(self, namespace: str, pod_name: str) -> list[Mapping[str, object]]:
        events = self._retry(
            lambda: self._core.list_namespaced_event(
                namespace,
                field_selector=f"involvedObject.name={pod_name},involvedObject.kind=Pod",
            )
        )
        return [_api_shape(event.to_dict()) for event in (events.items or [])]

    # -- streaming --

    def read_pod_log(
        self,
        name: str,
        namespace: str,
        container: str | None,
        *,
        tail_lines: int,
        follow: bool,
    ) -> _LogStream:
        return self._retry(
            lambda: self._core.read_namespaced_pod_log(
                name=name,
                namespace=namespace,
                container=container,
                tail_lines=tail_lines,
                follow=follow,
                _preload_content=False,
            )
        )

    def exec_stream(
        self,
        name: str,
        namespace: str,
        *,
        command: list[str],
        container: str | None,
        tty: bool,
        stdin: bool,
    ) -> _ExecStream:
        return self._retry(
            lambda: stream(
                self._core.connect_get_namespaced_pod_exec,
                name,
                namespace,
                command=command,
                container=container,
                stderr=True,
                stdin=stdin,
                stdout=True,
                tty=tty,
                _preload_content=not tty,
            )
        )
