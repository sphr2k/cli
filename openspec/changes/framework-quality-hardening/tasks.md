# Tasks: Framework Quality Hardening

## kpods resolution (spec §9 — behavior already fixed on main; lock with tests)

- [x] Add regression test: omitted workload in TTY invokes the selector (no silent all-pod operation)
- [x] Add regression test: supplied workload bypasses the selector and returns matches
- [x] Add regression test: `delete` with omitted workload cannot delete-all without explicit `--yes`

## Kubernetes infrastructure (spec §7)

- [x] Add shared kubeconfig/context loader with explicit `KubeConfigError` (no `die()`, no partial init)
- [x] Add shared one-time 401 retry session boundary (`KubeSession.call`)
- [x] Localize Kubernetes SDK casts/type suppressions to the adapter boundary
- [x] Migrate `ArgoClient` to the shared adapter; remove duplicated auth/config retry code
- [x] Migrate pod client to the shared adapter; remove duplicated auth/config retry code
- [x] Remove broad file-level Pyright suppressions from domain modules wherever possible
- [x] Test config failure, KUBE_CONTEXT forwarding, 401 retry, second-401 propagation, non-401 propagation

## kpods client separation (spec §8, §11)

- [x] Split Kubernetes pod object access (`PodClient`) from interactive stream sessions (`PodSession`)
- [x] Isolate SDK Pod -> domain `Pod` mapping into a focused module
- [x] Move `describe` rendering out of the client into the action/CLI boundary (client returns data)
- [x] Remove `die()` calls from reusable pod client/session code
- [x] Add explicit `NoViableShellError` shell-not-found semantics
- [x] Handle stream/session failures intentionally (no silent success)
- [x] Add tests for stream call construction, fallback shells, and failure handling

## Framework API (spec §4, §5, §6)

- [x] Add a separate generic column `sort_key` facility
- [x] Preserve rendered-string sorting as the default fallback
- [x] Add tests for numeric/non-string sorting, non-sortable columns, sort across refresh
- [x] Replace boolean completion semantics with explicit probe outcomes (`ProbeState`/`ProbeResult`)
- [x] Add failed terminal state separate from timeout state in runtime state
- [x] Extend poll events/hooks with success/failure/timeout counts
- [x] Migrate runtime polling to explicit outcomes
- [x] Update UI glyph/status rendering for failure vs timeout
- [x] Evaluate `Protocol` vs ABC for action/source/probe contracts and document the decision
- [x] Ensure public exports reflect the intended stable framework API

## Argo (spec §10)

- [x] Migrate to shared Kubernetes adapter
- [x] Migrate sync completion probe to explicit outcomes
- [x] Migrate refresh completion probe to explicit outcomes
- [x] Preserve force-sync, autosync, refresh, scaling, and polling behavior
- [x] Keep selector construction declarative
- [x] Retain/expand existing Argo tests

## Textual adapter (spec §2, §3)

- [x] Extract priority-binding compatibility handling into `bindings.py` with documented wrapper
- [x] Add a regression test for configured binding priority over focused widget bindings
- [x] Extract table presentation / row-key bookkeeping into `table.py`
- [x] Extract status/help formatting into `presenter.py`
- [x] Keep `FuzzySelectorApp` focused on Textual lifecycle and orchestration
- [x] Preserve all current key/filter/mark/sort/action UX (existing TUI tests stay green)

## Quality/documentation (spec §12, §14, §15)

- [x] Update `docs/fuzzy-selector.md` for the final API
- [x] Add examples for custom sources, sort keys, actions, probes, bindings, and hooks
- [x] Document failure vs timeout semantics
- [x] Document Textual compatibility boundary
- [x] Run `ruff check .` and `ruff format --check .`
- [x] Run strict `pyright`
- [x] Run full `pytest` suite
- [x] Verify no broad new suppressions were introduced
- [x] Verify framework contains no Argo/Kubernetes imports or assumptions
- [x] Perform final dead-code/import cleanup