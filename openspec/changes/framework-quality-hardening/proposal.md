# Proposal: Framework Quality Hardening

## Why

The review of `main` (see `ISSUES.md`) rates the CLI 7/10 and identifies concrete quality gaps: boolean-only polling completion that cannot distinguish success from failure, display-text-only sorting, duplicated Kubernetes auth/config/retry logic leaking broad Pyright suppressions into domain modules, a monolithic Textual app class, and a kpods resolution path that could operate on every pod. This change hardens the selector framework into a stable, generic, strictly typed v1 and makes Argo/kpods clean consumers.

Note: two of the originally identified gaps (kpods `_resolve()` delete-all bug, kubectl subprocess usage) were already fixed on `main` by `784f518`/`0b5b022`. This change verifies and locks those fixes with regression tests and adapts the remaining requirements to the current code (see `design.md`, "Stale spec sections").

## What Changes

- **BREAKING (framework API)**: `CompletionProbe.complete() -> bool` is replaced by an explicit outcome model (`ProbeState`/`ProbeResult`); all in-repo probes migrate in this change.
- **BREAKING (kpods internals)**: `K8sPodsClient` is split into object-access and interactive-session components; reusable infrastructure no longer calls `die()`.
- `Column[T]` gains an optional `sort_key` for display-independent sorting; rendered-text sorting remains the default.
- Runtime state separates `failed` terminal items from `timed_out` items; `PollEvent` carries success/failure/timeout counts; the TUI renders failures distinctly from timeouts and successes.
- New shared internal Kubernetes adapter owns kubeconfig loading (`KUBE_CONTEXT`), one-time 401 retry, and SDK typing containment; `ArgoClient` and the pod client stop duplicating it.
- Broad file-level Pyright suppressions are removed from domain modules and localized to the SDK adapter boundary.
- `FuzzySelectorApp` is decomposed: priority-binding installation, table presentation/row-key bookkeeping, and status/help formatting move to focused collaborators; Textual private binding access is isolated behind one documented compatibility wrapper with a regression test.
- `Protocol` vs `ABC` contracts are explicitly evaluated and the decision documented.
- Public exports and `docs/fuzzy-selector.md` are updated to the final API, including examples.

## Capabilities

### New Capabilities

- `fuzzy-selector`: generic selector framework contracts — display-independent sorting, explicit probe outcomes, failure/timeout state separation, poll event counts, Textual binding compatibility boundary, public API surface, domain independence.
- `kubernetes-adapter`: shared internal Kubernetes session boundary — kubeconfig/context loading, single 401 retry, error propagation, no partial initialization, SDK typing containment.
- `kpods`: pod CLI resolution and client architecture — workload resolution rules, no accidental delete-all, separation of object access from interactive sessions, no process termination in reusable infrastructure, explicit shell-not-found semantics.

### Modified Capabilities

(none — `cli-conventions` is already satisfied by the current Python-client implementation; no requirement changes)

## Impact

- `src/sphr2k_cli/fuzzy_selector/` (model, state, runtime, textual adapter, exports)
- `src/sphr2k_cli/argo/` (client, actions, probes)
- `src/sphr2k_cli/k8s_pods/` (client split, actions, mapping)
- `src/sphr2k_cli/tools/` (kpods/argo CLI entrypoints)
- new `src/sphr2k_cli/kube.py` (shared adapter)
- `tests/` (new regression and behavior tests across all areas)
- `docs/fuzzy-selector.md`, `pyproject.toml` (pyright include, ruff exclude for planning docs)