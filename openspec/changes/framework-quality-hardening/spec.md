# OpenSpec: Framework Quality Hardening

## Change ID

`framework-quality-hardening`

## Status

Proposed

## Summary

Harden `sphr2k-cli` into a strongly typed, generic, idiomatic Python 3.14 selector framework with thin domain consumers. The implementation MUST preserve current functional behavior while addressing all quality gaps identified in the review of `main`, including the optional/generalization items.

The primary target is `sphr2k_cli.fuzzy_selector`. The Argo and Kubernetes pod CLIs are secondary targets and MUST become clean consumers of the framework rather than repositories for framework-like behavior or untyped infrastructure leakage.

## Goals

1. Preserve the current selector UX and all existing Argo/kpods behavior unless an existing behavior is explicitly identified as defective.
2. Keep the framework generic and independent of Argo, Kubernetes, kubectl, and any other domain.
3. Maintain strict Python 3.14 typing across the framework and move unavoidable third-party typing weaknesses behind explicit adapter boundaries.
4. Reduce responsibilities of the Textual adapter without introducing ceremonial abstraction layers.
5. Make sorting and action-completion semantics fully generic rather than string/display-oriented or boolean-only.
6. Remove duplicated Kubernetes authentication/retry/configuration logic from domain clients.
7. Fix known kpods CLI dead code / selection behavior.
8. Retain or improve testability, including deterministic runtime tests and Textual regression coverage.
9. Avoid nested conditionals and domain-specific branching in the framework core.
10. Leave the codebase in a state suitable for stabilizing a public v1 API.

## Non-goals

- Replacing Textual.
- Replacing Cyclopts.
- Replacing the Kubernetes Python SDK.
- Rewriting Argo CD behavior around the Argo CLI or REST API.
- Adding unrelated new end-user features.
- Introducing dependency injection containers or a layered architecture for its own sake.
- Splitting every small class into a separate module.
- Supporting Python versions older than 3.14.

---

# 1. Framework architecture

## 1.1 Required dependency direction

The framework MUST preserve this dependency direction:

```text
public model / contracts
        ↓
state + runtime
        ↓
UI adapters (Textual)
```

`model`, `state`, and `runtime` MUST NOT import Textual.

The Textual package MAY import framework model/runtime types.

Argo and kpods MAY depend on the public framework API but the framework MUST NOT depend on either consumer.

## 1.2 Public framework concepts

The public API MUST retain equivalents of the following concepts:

- `SelectorConfig[T, K]`
- `Column[T]`
- `ItemSource[T]`
- `SelectionAction[T]`
- completion/progress probing
- `SelectorHooks[T]`
- refresh configuration
- bindings configuration
- selector runtime
- Textual selector application
- simple `select_many(...)` convenience API

Breaking renames are allowed only when they materially improve the API and all in-repo consumers/tests/docs are migrated in the same change.

## 1.3 No unnecessary architecture inflation

The runtime MUST remain straightforward orchestration code. Do not introduce command buses, event buses, service locators, repositories, use-case classes, or dependency injection frameworks unless directly required by this spec.

---

# 2. Textual adapter decomposition

## Problem

`fuzzy_selector/textual/app.py` currently owns binding installation, raw key handling, query editing, table rendering, row/key mapping, sorting events, action orchestration, confirmation flow, worker lifecycle, spinner rendering, status rendering, help construction, and lifecycle setup.

The code is readable, but the class has too many independent reasons to change.

## Requirements

### 2.1 Reduce `FuzzySelectorApp` responsibilities

`FuzzySelectorApp` MUST remain the Textual lifecycle/composition boundary, but SHOULD delegate at least the following concerns to focused collaborators/modules:

- configured binding translation/installation
- table row/cell presentation and row-key bookkeeping
- presentation/status/help formatting where practical

A suggested layout is:

```text
fuzzy_selector/textual/
    app.py
    bindings.py
    table.py
    presenter.py      # optional if it earns its existence
    clipboard.py
    screens.py
    selection.py
```

Exact names are not normative.

### 2.2 Preserve simple event flow

Decomposition MUST NOT replace small readable methods with indirection-heavy class graphs.

### 2.3 Regression behavior

The following behavior MUST remain covered by tests:

- configured selector bindings override conflicting focused-widget bindings
- printable keys update the fuzzy query
- backspace edits the query
- escape clears the query
- sorting can be triggered through the table header
- marking retains expected cursor behavior
- action errors surface to the user without crashing the TUI
- spinner/progress state is rendered for pending items
- accept returns selected items

---

# 3. Textual binding compatibility boundary

## Problem

The current implementation intentionally calls Textual's private `self._bindings.bind(..., priority=True)` API because the public dynamic binding API does not expose the required priority semantics.

This is acceptable as a compatibility workaround but MUST NOT be scattered through application logic.

## Requirements

1. All use of Textual private binding internals MUST be isolated behind one small compatibility adapter/function/module.
2. The adapter MUST document why the private API is necessary.
3. The adapter MUST have a regression test that fails if the expected binding behavior no longer works after a Textual upgrade.
4. `FuzzySelectorApp` SHOULD call an internal public helper such as `install_priority_binding(...)` rather than directly touching `_bindings`.
5. No additional Textual private APIs may be introduced without an equivalent compatibility wrapper and test.

---

# 4. Generic sorting semantics

## Problem

`Column.render(item) -> str` currently provides both display text and the sort key. This makes numeric, date, duration, semantic, and domain-aware sorting incorrect or awkward.

## Requirements

### 4.1 Separate rendering from sorting

`Column[T]` MUST support an optional explicit sort key distinct from `render`.

The API SHOULD be conceptually equivalent to:

```python
@dataclass(frozen=True, slots=True)
class Column[T]:
    key: str
    title: str
    render: Callable[[T], str]
    sort_key: Callable[[T], object] | None = None
    ...
```

The exact type MAY use a more precise sortable protocol/type alias if it remains ergonomic under strict Pyright.

### 4.2 Backward-compatible default

If `sort_key` is omitted, sorting MUST retain current case-insensitive rendered-string behavior.

### 4.3 Explicit non-sortable behavior

`sortable=False` MUST prevent sorting regardless of whether `sort_key` exists.

### 4.4 Tests

Tests MUST cover:

- default rendered-text sorting
- reverse sorting
- numeric sort keys (`2 < 10`)
- a non-string sort key such as datetime or integer age
- non-sortable columns
- preserving sorting across refreshes

---

# 5. Explicit completion outcomes

## Problem

`CompletionProbe.complete(current) -> bool` can express only pending vs complete. It cannot distinguish successful completion, expected deletion, failure, or terminal failure details.

## Requirements

### 5.1 Introduce explicit probe outcome

Replace or evolve boolean completion into an explicit outcome model.

At minimum the model MUST distinguish:

- `PENDING`
- `SUCCEEDED`
- `FAILED`

The implementation MAY additionally distinguish `DELETED`, `CANCELLED`, or other terminal states if they improve domain clarity without complicating the framework.

A result object SHOULD permit an optional human-readable detail/message.

Conceptual example:

```python
class ProbeState(Enum):
    PENDING = auto()
    SUCCEEDED = auto()
    FAILED = auto()

@dataclass(frozen=True, slots=True)
class ProbeResult:
    state: ProbeState
    message: str | None = None
```

### 5.2 Runtime state

Runtime state MUST represent failed terminal items separately from timed-out items.

A likely state model is:

- `pending`
- `done`
- `failed`
- `timed_out`

### 5.3 UI

The Textual UI MUST visually distinguish failed items from timeouts and successes.

### 5.4 Poll event data

Polling hook/event data MUST expose enough information to know how many items:

- remain pending
- succeeded in the current attempt
- failed in the current attempt
- timed out

### 5.5 Compatibility/migration

All Argo probes MUST migrate to the new outcome model.

Current behavior where disappearance may count as completion MUST become an explicit domain decision in the relevant probe rather than implicit framework semantics.

### 5.6 Tests

Tests MUST cover:

- pending -> success
- pending -> failure
- multiple selected items with mixed success/failure
- disappeared item handling chosen by a consumer probe
- timeout remains distinct from failure
- hooks receive correct counts

---

# 6. Framework action contract

## Requirements

1. `SelectionAction` MUST remain generic over `T`.
2. Action identifiers and keys MUST remain validated for uniqueness and conflicts.
3. `RefreshMode.NONE`, `ONCE`, and `POLL` behavior MUST remain explicit.
4. Polling actions MUST be required to provide a probe.
5. Actions MUST remain asynchronous at the framework boundary.
6. Consumer actions MAY delegate blocking SDK calls through `asyncio.to_thread`.
7. Concurrent execution of more than one selector action MUST remain prevented unless a future explicit concurrency model is introduced.
8. Cancellation MUST leave runtime state consistent.

## Optional structural typing item — REQUIRED FOR EVALUATION

The implementation MUST explicitly evaluate converting action/source/probe contracts from ABC-based inheritance to `Protocol`-based structural typing where this reduces consumer boilerplate.

This point MUST NOT simply be ignored.

Decision rule:

- Prefer `Protocol` when it materially improves third-party implementation ergonomics and strict typing remains clear.
- Retain an ABC when shared behavior or a controlled base-class contract is genuinely useful.

Whichever choice is made MUST be documented in the OpenSpec implementation notes or code documentation and covered by type-checking examples/tests where practical.

---

# 7. Shared Kubernetes boundary

## Problem

`ArgoClient` and `K8sPodsClient` duplicate kubeconfig loading and 401 retry logic, while SDK typing problems leak through broad per-file Pyright suppressions.

## Requirements

### 7.1 Introduce a narrow Kubernetes infrastructure adapter

Create a small shared internal module responsible for Kubernetes client/session mechanics, including:

- kubeconfig loading with `KUBE_CONTEXT`
- reloading credentials/config after HTTP 401
- construction/access of typed-enough SDK API clients
- containment of unavoidable SDK typing casts/suppressions

The exact API is implementation-defined. It MUST remain small and MUST NOT turn into an application-wide service container.

### 7.2 Domain clients remain domain-specific

`ArgoClient` MUST continue to expose Argo operations.

`K8sPodsClient` (or its replacement) MUST expose Kubernetes pod operations.

Neither client SHOULD own duplicated kubeconfig/auth retry mechanics after this change.

### 7.3 Pyright suppression policy

Broad file-level Pyright disables MUST be removed from domain/business modules where feasible.

Any unavoidable suppressions MUST be:

- localized to the thin Kubernetes SDK adapter boundary, or
- expressed as narrow inline casts/ignores with a reason.

The desired architecture is:

```text
poorly typed kubernetes SDK
          ↓
small typed adapter boundary
          ↓
strictly typed domain code
```

### 7.4 Failure semantics

The shared adapter MUST retry an operation at most once after a 401 unless explicitly configured otherwise.

Non-401 `ApiException`s MUST propagate unchanged unless a domain operation intentionally translates them.

Kubeconfig load failures MUST surface through an explicit application error path and MUST NOT result in partially initialized clients.

---

# 8. kpods client separation

## Problem

The current pod client combines Kubernetes SDK access, SDK-to-domain mapping, kubectl subprocess behavior, shell probing, logs streaming, deletion, and UI-oriented termination through `die()`.

## Requirements

### 8.1 Separate API access from interactive process operations

Split responsibilities so that Kubernetes object retrieval/mutation and local interactive kubectl subprocess operations are not the same concern.

A conceptual split is:

```text
PodClient / PodRepository-like API
    - list_pods
    - delete_pod

PodProcessRunner / KubectlRunner
    - exec_shell
    - logs
    - shell probing
```

Names are not normative.

### 8.2 No UI termination in infrastructure code

Reusable clients/runners MUST NOT call `die()` for ordinary operational failures.

They MUST raise typed/domain-meaningful exceptions or return explicit results, with CLI/UI boundaries responsible for presentation and exit behavior.

### 8.3 Mapping cleanup

Pod SDK -> `Pod` domain mapping MUST be isolated into a focused function/module.

Imports such as `from .parser import format_age` MUST be module-level unless there is a demonstrated cycle or lazy-import requirement.

### 8.4 subprocess correctness

kubectl commands MUST continue to be constructed as argument arrays, not shell strings.

Interactive execution MUST preserve TTY behavior.

Return codes from subprocess operations MUST be handled intentionally; failures MUST NOT silently look like success.

### 8.5 shell probing

The existing fallback order (`bash`, then `sh`) MAY be retained.

Failure to find a viable shell MUST raise an explicit exception/result that the CLI/TUI can surface.

---

# 9. kpods CLI resolution bug

## Problem

Current `_resolve()` returns all pods immediately when `workload` is empty, making the later `select_many(...)` branch unreachable.

## Required behavior

1. Remove the unreachable code path.
2. Define `_resolve()` behavior consistently with the Argo CLI:
   - when a workload/filter is supplied, return all matching items directly;
   - when no workload is supplied in a command that requires choosing resources, invoke the selector rather than silently operating on every pod.
3. Destructive operations MUST NOT accidentally target all pods merely because the user omitted a workload.
4. Tests MUST specifically prevent regression of this behavior.

For `delete`, the safe default MUST be interactive selection rather than delete-all.

For `logs`, no-workload behavior SHOULD also select interactively.

The default `tui` command remains the full interactive pod browser.

---

# 10. Argo consumer cleanup

## Requirements

1. Preserve current Argo selector columns, styles, actions, multi-select behavior, polling, force sync, autosync toggle, refresh, and reconciler scaling behavior.
2. Migrate Argo actions/probes to the explicit probe outcome model.
3. Move Kubernetes config/auth retry mechanics to the shared adapter.
4. Keep `create_argo_selector(...)` declarative; domain UI configuration SHOULD remain a simple `SelectorConfig` composition.
5. `ArgoClient` MUST NOT absorb selector/runtime concerns.
6. Existing sync/refresh completion logic MUST remain covered by unit tests.
7. Force-sync suppression behavior around removing an existing operation MUST be preserved unless tests reveal incorrect behavior.

---

# 11. Error model and boundaries

## Requirements

1. Framework/runtime code MUST propagate operational exceptions after invoking `hooks.on_error` as appropriate.
2. Textual UI boundary MAY convert exceptions to status messages.
3. CLI entrypoints MAY convert application exceptions to `die(...)` / non-zero exit.
4. Reusable domain clients MUST NOT terminate the process themselves.
5. Exceptions intended to cross boundaries SHOULD use small typed exception classes where they add actionable semantics (for example `NoViableShellError`).
6. Do not create a deep exception hierarchy.

---

# 12. Public API and packaging

## Requirements

1. `sphr2k_cli.fuzzy_selector.__init__` MUST explicitly export the supported public API.
2. Internal Textual compatibility helpers MUST remain internal.
3. Public API names MUST be documented in `docs/fuzzy-selector.md`.
4. Examples MUST show:
   - static/simple selection
   - custom `ItemSource`
   - custom columns including `sort_key`
   - an action with `ONCE`
   - an action with `POLL` and explicit probe outcomes
   - custom bindings
   - optional hooks
5. Package metadata MUST continue to target Python `>=3.14` and strict Pyright.
6. No consumer-specific dependency may be imported by the framework package.

---

# 13. Testing requirements

## 13.1 Framework runtime

Tests MUST verify:

- initial load
- filter behavior
- selection with cursor only
- multi-selection
- selection preservation across refresh by stable key
- sort toggle and reverse sort
- explicit `sort_key`
- `RefreshMode.NONE`
- `RefreshMode.ONCE`
- `RefreshMode.POLL`
- mixed success/failure polling
- timeout
- cancellation
- action lock/concurrent action rejection
- hooks before/after refresh
- hooks before/after action
- poll hooks with correct event counts
- `on_error`
- binding collision validation
- duplicate action ID validation
- duplicate column key validation
- invalid polling config

## 13.2 Textual adapter

Tests MUST verify:

- priority binding compatibility wrapper
- query typing
- clear/backspace
- row marking
- cursor movement after marking
- sort header behavior
- rendering of pending/succeeded/failed/timed-out states
- confirmation flow
- error status rendering
- accepted return values

## 13.3 Kubernetes boundary

Tests MUST verify:

- `KUBE_CONTEXT` forwarding
- 401 -> reload -> one retry
- second 401 propagates
- non-401 exception propagates without retry
- clients are not partially initialized after config failure

## 13.4 Argo

Tests MUST verify existing action behavior plus migrated probe results.

## 13.5 kpods

Tests MUST verify:

- list/mapping behavior
- namespace filtering
- delete delegates correctly
- logs/exec runner command construction
- shell fallback behavior
- subprocess failure handling
- no-workload resolution invokes selector
- supplied workload bypasses selector and returns matches
- no destructive delete-all behavior caused by an omitted workload

---

# 14. Static quality gates

The final implementation MUST pass all of:

```bash
ruff check .
pyright
pytest
```

If formatting is configured, the formatter check MUST pass as well.

`pyright` MUST remain in strict mode for the framework and consumer modules.

Any exclusions/suppressions introduced by the implementation MUST be narrower than the current broad Kubernetes module suppressions and justified in code.

---

# 15. Documentation requirements

Update documentation to explain:

- architecture and dependency direction
- stable item keys
- display rendering vs `sort_key`
- action refresh modes
- explicit probe outcomes
- failure vs timeout semantics
- hooks and event lifecycle
- binding conflict rules
- Textual as an adapter rather than framework core

The docs MUST avoid Argo/Kubernetes terminology in generic framework examples.

---

# 16. Migration and implementation sequence

Implementation SHOULD proceed in this order to reduce risk:

1. Add/adjust tests around current runtime and CLI behavior.
2. Fix kpods `_resolve()` safety/selection bug.
3. Introduce shared Kubernetes auth/config/retry adapter.
4. Migrate Argo and pod clients to the shared adapter and remove broad suppressions.
5. Split pod SDK operations from kubectl subprocess operations and remove `die()` from reusable infrastructure.
6. Introduce generic `Column.sort_key` with compatibility behavior.
7. Introduce explicit probe outcomes and migrate runtime state/events/UI.
8. Migrate Argo completion probes.
9. Decompose Textual binding/table/presentation responsibilities.
10. Isolate Textual private binding access behind a compatibility wrapper.
11. Evaluate and document ABC vs `Protocol` contracts; implement the better public API.
12. Update public exports and docs.
13. Run full static/test gates.
14. Perform a final architecture review specifically checking that no domain logic migrated into the framework.

---

# 17. Tasks / TODO

## Framework API

- [ ] Add a separate generic column `sort_key` facility.
- [ ] Preserve rendered-string sorting as the default fallback.
- [ ] Add tests for numeric/non-string sorting.
- [ ] Replace boolean completion semantics with explicit probe outcomes.
- [ ] Add failed terminal state separate from timeout state.
- [ ] Extend poll events/hooks with success/failure/timeout counts.
- [ ] Migrate runtime polling to explicit outcomes.
- [ ] Update UI glyph/status rendering for failure vs timeout.
- [ ] Evaluate `Protocol` vs ABC for action/source/probe contracts and document the decision.
- [ ] Ensure public exports reflect the intended stable framework API.

## Textual adapter

- [ ] Extract priority-binding compatibility handling from `FuzzySelectorApp`.
- [ ] Add a regression test for configured binding priority over focused widget bindings.
- [ ] Extract table presentation / row-key bookkeeping where it reduces app responsibilities.
- [ ] Extract formatting/presenter logic where useful, without adding unnecessary indirection.
- [ ] Keep `FuzzySelectorApp` focused on Textual lifecycle and orchestration.
- [ ] Preserve all current key/filter/mark/sort/action UX.

## Kubernetes infrastructure

- [ ] Add a shared kubeconfig/context loader.
- [ ] Add a shared one-time 401 retry wrapper/session boundary.
- [ ] Localize Kubernetes SDK casts/type suppressions to this boundary.
- [ ] Remove duplicated auth/config retry code from `ArgoClient`.
- [ ] Remove duplicated auth/config retry code from pod client.
- [ ] Remove broad file-level Pyright suppressions from domain modules wherever possible.
- [ ] Test config failure and retry behavior.

## kpods

- [ ] Fix unreachable `select_many()` path in `_resolve()`.
- [ ] Make omitted workload use interactive selection for command operations.
- [ ] Ensure `delete` cannot become delete-all solely due to omitted workload.
- [ ] Split Kubernetes pod API access from kubectl process execution.
- [ ] Isolate SDK Pod -> domain `Pod` mapping.
- [ ] Move lazy parser import to normal module import unless a cycle is proven.
- [ ] Remove `die()` calls from reusable pod client/process runner code.
- [ ] Add explicit shell-not-found/process-failure semantics.
- [ ] Handle subprocess return codes intentionally.
- [ ] Add tests for kubectl command construction and fallback shells.

## Argo

- [ ] Migrate to shared Kubernetes adapter.
- [ ] Migrate sync completion probe to explicit outcomes.
- [ ] Migrate refresh completion probe to explicit outcomes.
- [ ] Preserve force-sync, autosync, refresh, scaling, and polling behavior.
- [ ] Keep selector construction declarative.
- [ ] Retain/expand existing Argo tests.

## Quality/documentation

- [ ] Update `docs/fuzzy-selector.md` for the final API.
- [ ] Add examples for custom sources, sort keys, actions, probes, bindings, and hooks.
- [ ] Document failure vs timeout semantics.
- [ ] Document Textual compatibility boundary.
- [ ] Run `ruff check .`.
- [ ] Run strict `pyright`.
- [ ] Run full `pytest` suite.
- [ ] Verify no broad new suppressions were introduced.
- [ ] Verify framework contains no Argo/Kubernetes imports or assumptions.
- [ ] Perform final dead-code/import cleanup.

---

# 18. Acceptance criteria

This change is complete only when all of the following are true:

1. All TODOs in this spec are complete or explicitly marked as rejected with a documented technical rationale that still satisfies the underlying requirement.
2. The selector library remains fully usable without importing Argo or Kubernetes modules.
3. `Column` supports display-independent sorting.
4. Polling distinguishes success, failure, and timeout.
5. Textual private binding access is isolated and regression-tested.
6. `FuzzySelectorApp` has materially fewer responsibilities than on the current `main` branch.
7. Argo and kpods share Kubernetes config/auth retry infrastructure.
8. Broad Kubernetes Pyright suppressions no longer leak across domain modules.
9. Pod SDK operations and interactive kubectl subprocess operations are separated.
10. Reusable infrastructure does not call `die()`.
11. kpods no-workload command resolution can no longer unintentionally operate on all pods.
12. Argo remains a declarative consumer of the framework.
13. Existing user-visible functionality is preserved except for the intentional kpods safety/selection bug fix.
14. `ruff check .`, strict `pyright`, and `pytest` pass.
15. Documentation reflects the final public API and architecture.

## Definition of done

The resulting code should read as a small reusable selector framework with a Textual frontend and two domain consumers, not as two CLIs sharing a pile of utility code. Additional abstraction is acceptable only where it creates a clear boundary, removes duplication, strengthens typing, or improves generic semantics.