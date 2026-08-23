from __future__ import annotations

from sphr2k_cli.kube import KubeSession

from .model import Pod, PodDetails
from .parser import parse_pod, parse_pod_details


class PodClient:
    """Non-interactive Kubernetes pod object access (list/delete/describe).

    Raises :class:`~sphr2k_cli.kube.KubeConfigError` on construction if the
    kubeconfig cannot be loaded, and :class:`~sphr2k_cli.kube.KubeApiError`
    on API failures. Never terminates the process.
    """

    def __init__(self) -> None:
        self.kube = KubeSession()

    def list_pods(self, namespace: str | None = None) -> list[Pod]:
        return [parse_pod(item) for item in self.kube.list_pods(namespace)]

    def delete_pod(self, pod: Pod) -> None:
        self.kube.delete_pod(pod.name, pod.namespace)

    def describe(self, pod: Pod) -> PodDetails:
        pod_obj = self.kube.read_pod(pod.name, pod.namespace)
        events = self.kube.list_pod_events(pod.namespace, pod.name)
        return parse_pod_details(pod_obj, events)
