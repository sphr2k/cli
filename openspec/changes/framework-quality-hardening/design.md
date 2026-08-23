# Design: Framework Quality Hardening

## Context

The full requirements live in `spec.md` (sections 1–18). This document records the decisions made while adapting that spec to the current state of `main`, where two previously identified defects (kpods `_resolve()` delete-all, kubectl subprocess usage) were already fixed by `784f518` and `0b5b022`.

## Stale spec sections (adapted, not re-implemented)

- **§8 "kubectl subprocess behavior"**: predates the `cli-conventions` compliance commit. The current pod client uses the official `kubernetes` Python bindings (`kubernetes.stream`) for exec/logs — no subprocesses exist. The §8 split is therefore implemented as **SDK object access vs interactive stream sessions**, and §8.4 "argument arrays" is satisfied vacuously (no shell strings anywhere).
- **§9 `_resolve()` bug**: already fixed on `main` (empty workload now routes to `select_many` / `--yes` / TTY refusal). This change adds the regression tests §9.4 requires and verifies the safe defaults.
- **§13.5 "kubectl command construction"**: replaced by tests of the `kubernetes.stream` call construction (command arrays, TTY flags, container selection).

## Decisions

### D1: Shared Kubernetes adapter — `src/sphr2k_cli/kube.py`

One small module, not a package:

- `KubeConfigError(Exception)` — raised when kubeconfig loading fails; carries the underlying error. No `die()` here.
- `load_kube_config()` — reads `KUBE_CONTEXT`, calls `config.load_kube_config(context=...)`, raises `KubeConfigError` on failure.
- `KubeSession` — owns the loaded-config lifecycle and typed API clients:
  - `core: client.CoreV1Api`, `apps: client.AppsV1Api`, `custom: client.CustomObjectsApi` (constructed only after a successful config load — no partial initialization).
  - `call(operation)` — runs a blocking SDK operation; on `ApiException` with status 401, reloads config once and retries the operation once; a second 401 or any non-401 `ApiException` propagates unchanged.
- All unavoidable SDK typing casts/suppressions live in this module (and the thin mapping functions that touch SDK objects). Domain modules stay strictly typed without file-level suppressions.
- CLI entrypoints catch `KubeConfigError` and convert it to `die(...)` (explicit application error path).

`ArgoClient` and the pod components hold a `KubeSession` instead of duplicating `_load_config`/`_with_auth_retry`.

### D2: kpods client split

- `PodClient` — SDK object access: `list_pods(namespace)`, `delete_pod(pod)`, `read_pod_details(pod) -> PodDetails` (data only, no printing).
- `PodSession` — interactive stream operations: `exec_shell(pod, container)`, `logs(pod, container, follow)`, shell probing.
- `pod_from_sdk(item: client.V1Pod) -> Pod` — isolated SDK→domain mapping in `k8s_pods/mapping.py` (module-level `format_age` import).
- `NoViableShellError(Exception)` — raised when neither `bash` nor `sh` probes succeed; CLI/TUI surface it.
- `K8sPodsClient` is removed; `PodsSource`, actions, and the TUI are updated to the new components. `describe` rendering (console output) moves to the action/CLI boundary; `PodClient` returns a `PodDetails` dataclass.
- Neither component calls `die()`; both raise typed exceptions or return explicit results.

### D3: `Column.sort_key`

- `Column[T]` gains `sort_key: Callable[[T], object] | None = None`.
- Runtime sorting: `sort_key(item)` when present, else `render(item).casefold()` (current behavior).
- `sortable=False` disables sorting regardless of `sort_key`.
- Sort state (column + direction) already survives refreshes via `SelectorState`; tests lock that in.

### D4: Explicit probe outcomes

- `ProbeState(Enum)`: `PENDING`, `SUCCEEDED`, `FAILED`. (No `DELETED`/`CANCELLED` — the three states cover all current consumers; extra states would be speculative.)
- `ProbeResult` (frozen dataclass): `state: ProbeState`, `message: str | None = None`.
- `CompletionProbe[T].probe(current: T | None) -> ProbeResult` replaces `complete() -> bool` (rename is material: a method named `complete` returning "still pending" is misleading). All in-repo probes migrate in this change.
- `SelectorState` gains `failed: set[K]`; `timed_out` keeps its meaning. A probe returning `FAILED` moves the key to `failed` (terminal, not retried).
- `PollEvent` gains `succeeded: int` and `failed: int` (keeps `pending`, `attempt`, `timed_out`).
- Status text distinguishes: all succeeded → `✓ <label>: complete`; failures → `<label>: N failed`; timeout → `<label>: N timed out`; both → `<label>: N failed, M timed out` (never rendered as success).
- TUI: `failed_glyph: str = "✗"` (red) added to `SelectorConfig`, distinct from `timeout_glyph` (yellow) and `done_glyph` (green).
- Argo probes: disappearance (`current is None`) is an explicit domain decision → `SUCCEEDED(message="application disappeared")`. Sync failure states (`Failed`/`Error` operation phase without a new operation) → `FAILED`.
- `DeletePodProbe`: gone → `SUCCEEDED("pod deleted")`; still present → `PENDING`.

### D5: Textual adapter decomposition

```text
fuzzy_selector/textual/
    app.py         lifecycle, key handling, action orchestration, worker/spinner lifecycle
    bindings.py    key-name translation + install_priority_binding() compat wrapper
    table.py       row/cell presentation + row-key bookkeeping (TableRowPresenter)
    presenter.py   status line + help text formatting
    clipboard.py   (unchanged)
    screens.py     (unchanged)
    selection.py   (unchanged)
```

- `bindings.install_priority_binding(app, key, action, description)` is the **only** place that touches Textual's private `app._bindings.bind(..., priority=True)`. It documents why (public dynamic binding API lacks priority semantics) and has a regression test asserting a configured binding wins over a focused widget's conflicting binding.
- `table.py` owns `_row_id_by_key` bookkeeping, activity/mark/column cell construction, and row insertion. `app.py` keeps lifecycle, `on_key`, action orchestration, spinner/status timers.
- No new class graph: collaborators are small classes/functions with explicit dependencies, no service locators.

### D6: Protocol vs ABC (spec §6 — evaluated, decision recorded)

- `ItemSource[T]`: **Protocol** (unchanged) — pure interface, no shared behavior.
- `CompletionProbe[T]`: **Protocol** — single-method interface, no shared behavior; structural typing lets consumers implement `probe()` without inheriting a framework base class.
- `SelectionAction[T]`: **ABC** (retained) — it carries genuinely useful shared behavior (`confirmation()` default `None`, `completion_probe()` default `None`) and a controlled class-attribute contract (`id`, `key`, `label`, `refresh_mode`). A Protocol cannot provide those defaults, so converting would push boilerplate into every consumer.
- Documented here, in `model.py` docstrings, and in `docs/fuzzy-selector.md`.

### D7: Error model

- Small typed exceptions only where they add actionable semantics: `KubeConfigError`, `NoViableShellError`. No deep hierarchy.
- Framework/runtime: propagate after `hooks.on_error`. Textual boundary: exceptions → status messages. CLI entrypoints: exceptions → `die(...)`/non-zero exit. Reusable domain clients: never terminate the process.

### D8: Packaging/static gates

- `fuzzy_selector.__init__` exports the stable public API explicitly (adds `ProbeState`, `ProbeResult`); Textual compat helpers stay internal.
- `pyproject.toml`: pyright `include` gains `src/sphr2k_cli/kube.py`; ruff `extend-exclude` gains `openspec` (planning docs contain illustrative Python blocks that are not project code).
- Gates: `ruff check .`, `ruff format --check .`, strict `pyright`, `pytest`.

## Risks / trade-offs

- Renaming `complete()` → `probe()` breaks external consumers of the 0.1.0 API; acceptable pre-v1 and required by §5.1 ("replace or evolve").
- `KubeSession` constructs all three API clients eagerly; cheap (no I/O) and keeps the adapter small.
- The priority-binding wrapper depends on a Textual private API; the regression test is the safety net until Textual exposes priority in its public API.