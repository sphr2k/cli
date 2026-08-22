# sphr2k-cli Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Build v1 of the `sphr2k-cli` repo: a single `argo` command (Cyclopts) with `sync`, `disable-sync`, and `scale` subcommands, sharing a small Python library (console, deps, kube, fzf).

**Architecture:** One uv-managed Python 3.14 package `sphr2k_cli` under `src/`. The `argo` tool is a Cyclopts `App` exposed as a `console_script`. Kube access goes through the official `kubernetes` Python client (no `kubectl` binary); selection goes through `iterfzf` (no `fzf` binary). Tests monkeypatch the kube client so they run without a cluster.

**Tech Stack:** Python 3.14, uv, cyclopts, rich, iterfzf, kubernetes, pytest.

---

## Task 1: Scaffold the project

**Files:**
- Create: `pyproject.toml`
- Create: `.python-version`
- Create: `src/sphr2k_cli/__init__.py`
- Create: `src/sphr2k_cli/tools/__init__.py`

**Step 1: Write `pyproject.toml`**

```toml
[project]
name = "sphr2k-cli"
version = "0.1.0"
description = "Personal CLI toolkit"
requires-python = ">=3.14"
dependencies = [
    "cyclopts>=3",
    "rich>=13",
    "iterfzf>=1",
    "kubernetes>=30",
]

[project.scripts]
argo = "sphr2k_cli.tools.argo:app"

[dependency-groups]
dev = ["pytest>=8", "ruff>=0.6"]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/sphr2k_cli"]
```

**Step 2: Write `.python-version`**

```
3.14
```

**Step 3: Create package markers**

`src/sphr2k_cli/__init__.py` and `src/sphr2k_cli/tools/__init__.py`: empty files.

**Step 4: Install and verify env**

Run: `cd /Users/jan.werner/projects/cli && uv sync`
Expected: uv creates venv and installs deps without error.

**Step 5: Commit**

```bash
git add pyproject.toml .python-version src/sphr2k_cli/__init__.py src/sphr2k_cli/tools/__init__.py
git commit -m "chore: scaffold sphr2k-cli package"
```

---

## Task 2: console + deps helpers (TDD)

**Files:**
- Create: `src/sphr2k_cli/console.py`
- Create: `src/sphr2k_cli/deps.py`
- Test: `tests/test_deps.py`

**Step 1: Write failing test**

```python
import sphr2k_cli.deps as deps

def test_require_commands_missing(monkeypatch):
    monkeypatch_which(monkeypatch, {"kubectl": None, "jq": "/usr/bin/jq"})
    import shutil
    # ensure die() raises SystemExit
    import pytest
    with pytest.raises(SystemExit):
        deps.require_commands("kubectl", "jq")
```

**Step 2: Write `console.py`**

```python
import logging
import sys

from rich.console import Console
from rich.logging import RichHandler

console = Console()
err_console = Console(stderr=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(message)s",
    datefmt="[%X]",
    handlers=[RichHandler(console=console, rich_tracebacks=True)],
)
log = logging.getLogger("sphr2k")


def die(msg: str, code: int = 1) -> None:
    err_console.print(f"[red]Error:[/red] {msg}")
    raise SystemExit(code)
```

**Step 3: Write `deps.py`**

```python
import shutil

from .console import die


def require_commands(*names: str) -> None:
    missing = [n for n in names if shutil.which(n) is None]
    if missing:
        die(f"missing required command(s): {', '.join(missing)}")
```

**Step 4: Run tests**

Run: `uv run pytest tests/test_deps.py -v`
Expected: PASS.

**Step 5: Commit**

```bash
git add src/sphr2k_cli/console.py src/sphr2k_cli/deps.py tests/test_deps.py
git commit -m "feat: add console + deps helpers"
```

---

## Task 3: fzf wrapper (TDD)

**Files:**
- Create: `src/sphr2k_cli/fzf.py`
- Test: `tests/test_fzf.py`

**Step 1: Write failing test**

```python
import sphr2k_cli.fzf as fzf

def test_select_multi_maps_back(monkeypatch):
    items = [{"name": "a"}, {"name": "b"}]
    monkeypatch.setattr(fzf.iterfzf, "iterfzf", lambda labels, **kw: [labels[1]])
    out = fzf.select_multi(items, fmt=lambda i: i["name"])
    assert out == [{"name": "b"}]

def test_select_one_none(monkeypatch):
    monkeypatch.setattr(fzf.iterfzf, "iterfzf", lambda labels, **kw: None)
    assert fzf.select_one([{"name": "a"}]) is None
```

**Step 2: Write `fzf.py`**

```python
from collections.abc import Iterable, Callable, Any
from iterfzf import iterfzf


def _labels(items, fmt):
    return [fmt(i) if fmt else str(i) for i in items]


def select_multi(items: Iterable[Any], *, prompt: str = "", header: str = "", fmt: Callable[[Any], str] | None = None) -> list[Any]:
    items = list(items)
    if not items:
        return []
    labels = _labels(items, fmt)
    chosen = list(iterfzf(labels, multi=True, prompt=prompt, header=header))
    return [dict(zip(labels, items))[c] for c in chosen]


def select_one(items: Iterable[Any], *, prompt: str = "", header: str = "", fmt: Callable[[Any], str] | None = None) -> Any | None:
    items = list(items)
    if not items:
        return None
    labels = _labels(items, fmt)
    chosen = iterfzf(labels, prompt=prompt, header=header)
    if not chosen:
        return None
    return dict(zip(labels, items))[chosen]
```

**Step 3: Run tests**

Run: `uv run pytest tests/test_fzf.py -v`
Expected: PASS.

**Step 4: Commit**

```bash
git add src/sphr2k_cli/fzf.py tests/test_fzf.py
git commit -m "feat: add iterfzf selection wrapper"
```

---

## Task 4: kube wrapper (TDD)

**Files:**
- Create: `src/sphr2k_cli/kube.py`
- Test: `tests/test_kube.py`

**Step 1: Write failing test**

```python
import sphr2k_cli.kube as kube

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

def test_list_applications_parses(monkeypatch):
    fake = type("F", (), {"list_cluster_custom_object": lambda *a, **k: APP_FIXTURE})()
    monkeypatch.setattr(kube.client, "CustomObjectsApi", lambda: fake)
    monkeypatch.setattr(kube, "config", type("C", (), {"load_kube_config": lambda **k: None})())
    k = kube.K8s()
    apps = k.list_applications()
    assert apps[0]["name"] == "envoy" and apps[0]["autosync"] == "on"
    assert apps[1]["autosync"] == "off"

def test_disable_autosync_patch_body(monkeypatch):
    captured = {}
    fake = type("F", (), {"patch_namespaced_custom_object": lambda self, *a, **k: captured.update(k)})()
    monkeypatch.setattr(kube.client, "CustomObjectsApi", lambda: fake)
    monkeypatch.setattr(kube, "config", type("C", (), {"load_kube_config": lambda **k: None})())
    k = kube.K8s()
    k.disable_autosync({"namespace": "argocd", "name": "envoy"})
    assert captured["body"]["spec"]["syncPolicy"]["automated"]["enabled"] is False
    assert "ops.homelab.sphr2k.io/autosync-suspended-until" in captured["body"]["metadata"]["annotations"]
```

**Step 2: Write `kube.py`**

```python
import datetime
import os

from kubernetes import client, config

from .console import die

GROUP = "argoproj.io"
VERSION = "v1alpha1"
PLURAL = "applications"


class K8s:
    def __init__(self) -> None:
        try:
            ctx = os.environ.get("KUBE_CONTEXT")
            config.load_kube_config(context=ctx)
        except Exception as e:  # pragma: no cover - needs real kubeconfig
            die(f"failed to load kubeconfig: {e}")
        self.custom = client.CustomObjectsApi()
        self.apps = client.AppsV1Api()

    def list_applications(self, namespace: str | None = None) -> list[dict]:
        if namespace:
            obj = self.custom.list_namespaced_custom_object(GROUP, VERSION, namespace, PLURAL)
        else:
            obj = self.custom.list_cluster_custom_object(GROUP, VERSION, PLURAL)
        out = []
        for it in obj.get("items", []):
            meta = it["metadata"]
            spec = it.get("spec", {})
            status = it.get("status", {})
            auto = spec.get("syncPolicy", {}).get("automated")
            autosync = "off" if (auto is None or auto.get("enabled") is False) else "on"
            out.append({
                "namespace": meta["namespace"],
                "name": meta["name"],
                "health": status.get("health", {}).get("status", "Unknown"),
                "sync": status.get("sync", {}).get("status", "Unknown"),
                "autosync": autosync,
                "revision": status.get("sync", {}).get("revision", "-"),
            })
        return out

    def _patch(self, app: dict, body: dict) -> None:
        self.custom.patch_namespaced_custom_object(
            GROUP, VERSION, app["namespace"], PLURAL, app["name"], body
        )

    def annotate_refresh(self, app: dict) -> None:
        self._patch(app, {"metadata": {"annotations": {"argocd.argoproj.io/refresh": "hard"}}})

    def sync(self, app: dict, force: bool = False) -> None:
        if force:
            try:
                self.custom.patch_namespaced_custom_object(
                    GROUP, VERSION, app["namespace"], PLURAL, app["name"],
                    [{"op": "remove", "path": "/operation"}],
                )
            except Exception:
                pass
        self.annotate_refresh(app)
        self._patch(app, {
            "operation": {
                "initiatedBy": {"username": "argosync-force" if force else "argosync"},
                "sync": {"prune": True},
            }
        })

    def disable_autosync(self, app: dict) -> None:
        now = datetime.datetime.now(datetime.timezone.utc)
        until = (now + datetime.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        actor = os.environ.get("USER", "unknown")
        self._patch(app, {
            "spec": {"syncPolicy": {"automated": {"enabled": False}}},
            "metadata": {"annotations": {
                "ops.homelab.sphr2k.io/autosync-suspended-until": until,
                "ops.homelab.sphr2k.io/autosync-suspended-by": actor,
            }},
        })

    def scale_reconcilers(self, replicas: int) -> None:
        body = {"spec": {"replicas": replicas}}
        self.apps.patch_namespaced_deployment("argocd-applicationset-controller", "argocd", body)
        self.apps.patch_namespaced_stateful_set("argocd-application-controller", "argocd", body)

    def reconciler_status(self):
        dep = self.apps.read_namespaced_deployment("argocd-applicationset-controller", "argocd")
        sts = self.apps.read_namespaced_stateful_set("argocd-application-controller", "argocd")
        return dep, sts
```

**Step 3: Run tests**

Run: `uv run pytest tests/test_kube.py -v`
Expected: PASS.

**Step 4: Commit**

```bash
git add src/sphr2k_cli/kube.py tests/test_kube.py
git commit -m "feat: add kubernetes client wrapper"
```

---

## Task 5: `argo` tool (TDD)

**Files:**
- Create: `src/sphr2k_cli/tools/argo.py`
- Test: `tests/test_argo.py`

**Step 1: Write failing test**

```python
import sphr2k_cli.tools.argo as argo


def test_match_apps():
    apps = [{"namespace": "argocd", "name": "envoy"}, {"namespace": "x", "name": "other"}]
    assert argo.match_apps(apps, "envoy") == [apps[0]]
    assert argo.match_apps(apps, "") == apps


def test_scale_invalid_action(monkeypatch):
    import pytest
    monkeypatch.setattr(argo, "K8s", lambda: object())
    with pytest.raises(SystemExit):
        argo.scale("sideways")
```

**Step 2: Write `argo.py`**

```python
from cyclopts import App

from sphr2k_cli.console import console, die
from sphr2k_cli.fzf import select_multi
from sphr2k_cli.kube import K8s

app = App(name="argo", help="Argo CD helper CLI")


def match_apps(apps: list[dict], workload: str) -> list[dict]:
    if not workload:
        return apps
    wl = workload.lower()
    return [a for a in apps if wl in f"{a['namespace']}/{a['name']}".lower()]


def _resolve(k: K8s, workload: str) -> list[dict]:
    apps = k.list_applications()
    matched = match_apps(apps, workload)
    if not matched:
        die("no applications match that workload" if workload else "no applications found")
    if workload:
        return matched
    return select_multi(
        matched,
        prompt="argo> ",
        header="Select applications",
        fmt=lambda a: f"{a['namespace']}/{a['name']}",
    )


@app.command
def sync(workload: str = "", force: bool = False) -> None:
    """Hard refresh + sync matched applications."""
    k = K8s()
    for a in _resolve(k, workload):
        console.print(f"Refreshing and syncing {a['namespace']}/{a['name']} ...")
        k.sync(a, force=force)


@app.command
def disable_sync(workload: str = "") -> None:
    """Disable automated sync for matched applications."""
    k = K8s()
    for a in _resolve(k, workload):
        console.print(f"Disabling autosync for {a['namespace']}/{a['name']} ...")
        k.disable_autosync(a)


@app.command
def scale(action: str) -> None:
    """Scale Argo CD reconcilers: up | down | status."""
    k = K8s()
    if action == "status":
        dep, sts = k.reconciler_status()
        console.print(f"applicationset-controller: {dep.spec.replicas}")
        console.print(f"application-controller: {sts.spec.replicas}")
        return
    if action not in ("up", "down"):
        die("action must be up | down | status")
    replicas = 1 if action == "up" else 0
    k.scale_reconcilers(replicas)
    console.print(f"Scaled Argo CD reconcilers to {replicas}")
```

**Step 3: Run tests**

Run: `uv run pytest tests/test_argo.py -v`
Expected: PASS.

**Step 4: Full test suite**

Run: `uv run pytest -v`
Expected: all PASS.

**Step 5: Commit**

```bash
git add src/sphr2k_cli/tools/argo.py tests/test_argo.py
git commit -m "feat: add argo tool (sync, disable-sync, scale)"
```

---

## Task 6: README + final verification

**Files:**
- Create: `README.md`

**Step 1: Write `README.md`**

```markdown
# sphr2k-cli

Personal CLI toolkit (Python 3.14, uv-managed).

## Install

    uv tool install .

## Tools

### argo

    argo sync [WORKLOAD] [--force]     # hard refresh + sync
    argo disable-sync [WORKLOAD]        # disable automated sync
    argo scale {up|down|status}         # scale Argo CD reconcilers

`WORKLOAD` is a fuzzy substring on `namespace/name`; omitted -> fzf multi-select.
Context is taken from `$KUBE_CONTEXT`.
```

**Step 2: Final check**

Run: `uv run pytest -q && uv run ruff check src tests`
Expected: no errors.

**Step 3: Commit**

```bash
git add README.md
git commit -m "docs: add README"
```
