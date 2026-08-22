# sphr2k-cli — Design

Date: 2026-08-22

## Goal

Tame the CLI sprawl in the personal scripts folder (mixed bash/sh/fish/python).
Consolidate daily helper CLIs into a single, uniform, git-managed Python project
with shared helpers, so every tool behaves consistently and is easy to install.

This repo is intentionally **not** homelab-specific (no overlap with the Go CLIs
`homelabctl` / `policyopsctl`, which keep their own Go standard).

## Stack

- **Python 3.12+**, managed with **uv** (`uv tool install .` for distribution).
- **Cyclopts** — argument parsing + command scaffolding; generates rich-formatted
  help out of the box (no separate `rich` help wiring needed).
- **rich** — console output, logging, error reporting.
- **iterfzf** — fuzzy selection (replaces the `fzf` binary; no external runtime dep).
- **kubernetes** — official Python client (replaces the `kubectl` binary; no external
  runtime dep). Context is taken from `KUBE_CONTEXT` env when set.

Result: at runtime neither `kubectl` nor `fzf` need to be installed.

## Repository layout

```
cli/                              # repo root (/Users/jan.werner/projects/cli)
├── pyproject.toml                # uv-managed; deps + console_scripts
├── README.md
├── .gitignore
├── docs/plans/                   # design + implementation plans
├── src/
│   └── sphr2k_cli/
│       ├── __init__.py
│       ├── console.py            # rich.Console, logger, die()
│       ├── deps.py               # require_commands(*names)
│       ├── kube.py              # K8s wrapper around kubernetes client
│       ├── fzf.py               # select_one / select_multi via iterfzf
│       ├── editor.py            # edit_temp() via $EDITOR
│       └── tools/
│           ├── __init__.py
│           └── argo.py          # v1 tool: `argo` command
└── tests/
    └── test_argo.py
```

Import package: `sphr2k_cli`. Tool entry points declared in `pyproject.toml`
under `[project.scripts]`, e.g. `argo = "sphr2k_cli.tools.argo:app"`.

## Shared library

### `console.py`
- `console = rich.console.Console()` and a stderr variant.
- `log` — rich logger.
- `die(msg: str, code: int = 1) -> NoReturn` — prints to stderr and exits.

### `deps.py`
- `require_commands(*names: str) -> None` — checks `shutil.which` for each; calls
  `die()` with a clear message if any are missing. Used by non-kube tools only
  (kube path uses the `kubernetes` client, not the `kubectl` binary).

### `kube.py`
- `class K8s` — wraps the `kubernetes` client.
  - Loads kubeconfig honoring `KUBE_CONTEXT` (`config.load_kube_config(context=...)`).
  - `list_applications(namespace=None)` — reads Argo CD `Application` CRDs
    (`argoproj.io/v1alpha1`, kind `Application`) via `CustomObjectsApi`; returns
    a list of dicts (`namespace`, `name`, `health`, `sync`, `autosync`, `revision`).
  - `patch(app, body)` — `patch_namespaced_custom_object` for spec/metadata changes
    (automated sync enable/disable, annotations).
  - `annotate(app, key, value)` — sets annotations (e.g. `argocd.argoproj.io/refresh=hard`).
  - `sync(app, force=False)` — hard refresh (annotate) + operation patch
    (`initiatedBy`, `sync.prune`); with `force` removes a running `/operation` first.
  - `disable_autosync(app)` — sets `spec.syncPolicy.automated.enabled=false` and the
    suspension annotations (`autosync-suspended-until` = now+1h, `autosync-suspended-by`).
  - `scale(reconciler, replicas)` / `status()` — for Argo CD controller
    deployments/statefulsets via `AppsV1Api` (used by `argo scale`).

### `fzf.py`
- `select_one(items, *, prompt, header, format)` and
  `select_multi(items, *, prompt, header, format)` — wrap `iterfzf`, returning the
  chosen objects (not raw strings). `format` maps an item to its display line.

### `editor.py`
- `edit_temp(initial: str) -> str` — writes `initial` to a temp file, opens `$EDITOR`
  (fallback `nano`), returns edited content. Used by future `kubectl-secret` migration.

## v1 tool: `argo`

One Cyclopts `App` exposing subcommands. Target selection uses a fuzzy `WORKLOAD`
positional (substring match on app name/namespace); if omitted, all apps are shown
via `iterfzf` multi-select.

```
argo sync [WORKLOAD] [--force]        # hard refresh + sync
argo disable-sync [WORKLOAD]          # disable automated sync
argo scale {up|down|status}           # scale Argo CD reconcilers (fixed deployments)
```

- `sync`: annotates `refresh=hard`, patches an operation with `sync.prune=true`.
  `--force` removes any running `/operation` first.
- `disable-sync`: the former `--disable-auto-sync` flag, now an explicit subcommand.
- `scale`: mirrors the old `argoscale` behavior — scales
  `argocd-applicationset-controller` (Deployment) and
  `argocd-application-controller` (StatefulSet) to 0/1, or prints status.

Interactive niceties (Ctrl-A toggle, Ctrl-F force) from the original `argosync` are
out of scope for v1; subcommands cover the same actions explicitly.

### Example shape

```python
from cyclopts import App
from sphr2k_cli.kube import K8s
from sphr2k_cli.fzf import select_multi
from sphr2k_cli.console import console

app = App(name="argo")

@app.command
def sync(workload: str = "", force: bool = False):
    k = K8s()
    apps = k.list_applications()
    chosen = [a for a in apps if workload.lower() in f"{a['namespace']}/{a['name']}".lower()] or select_multi(apps, ...)
    for a in chosen:
        k.sync(a, force=force)

@app.command
def disable_sync(workload: str = ""):
    ...

@app.command
def scale(action: str):  # up | down | status
    ...
```

## Out of scope for v1

The remaining bash/sh helpers (`kubectl-secret`, `codex-switch`, `ssh2`,
`randompass`, `docker-credential-gh-ghcr`, `kpodshell`, `argocd`) stay as-is and
are migrated later as additional `sphr2k_cli` tools, each reusing the shared lib.
Python helpers already in the scripts folder (`fftouch`, `md2html`, `mvdl`,
`treecat`, `brew-tap-manager`, `yt-dlp-*`) are separate and not part of this repo
unless later consolidated.

## Testing

- `pytest`.
- Kube client is monkeypatched (stub `CustomObjectsApi` / `AppsV1Api`) so tests run
  without a cluster.
- Unit tests for: fuzzy workload matching, `disable-sync` patch body, `scale`
  replica logic, and `deps.require_commands` behavior.

## Distribution

`uv tool install .` (or `uvx`/pipx equivalent) installs the `argo` script into
`~/.local/bin`. Adding more tools later = add a module + a `[project.scripts]` entry.
