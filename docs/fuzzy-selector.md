# Fuzzy selector architecture

## Goal

Provide one reusable, keyboard-driven Textual selector for arbitrary typed Python objects. The framework must not know anything about Kubernetes, Argo CD, or any other consumer domain.

Dependencies point in one direction:

```text
consumer domain
    ↓
fuzzy_selector model + state + runtime
    ↓
fuzzy_selector Textual frontend
```

Domain code supplies behavior through typed objects and protocols; the framework never imports a consumer.

## Package layout

```text
fuzzy_selector/
├── __init__.py
├── matching.py          pure fuzzy matching
├── model.py             public contracts and events
├── state.py             mutable selector state
├── runtime.py           refresh/action/poll orchestration
└── textual/
    ├── __init__.py
    ├── app.py            Textual controller + table rendering
    ├── clipboard.py      platform clipboard adapter
    ├── screens.py        confirmation/help modals
    └── selection.py      select_one/select_many convenience API
```

## Core contracts

### `SelectorConfig[T, K]`

The composition root for one selector. It contains the source, stable key function, searchable projection, copy projection, columns, actions, hooks, polling policy, and framework bindings.

`K` is constrained to `Hashable`. Identity is never reconstructed from rendered table cells.

Configuration rejects duplicate column keys, duplicate action IDs, duplicate action key bindings, collisions between action bindings and framework bindings, and collisions among framework bindings themselves (accept, mark, copy, help, quit, backspace, and clear-filter as applicable).

### `ItemSource[T]`

```python
class ItemSource[T](Protocol):
    async def load(self) -> Sequence[T]: ...
```

All refresh paths use this contract: initial load, action refresh, completion polling, and optional idle refresh. Synchronous backends belong behind an adapter and can use `asyncio.to_thread` there.

### `Column[T]`

A column owns its render projection and optional style projection. Filtering is independent of visible columns and is driven by `search_text`.

### `SelectionAction[T]`

Actions are polymorphic objects, not string kinds dispatched through conditionals. Each action defines:

- stable `id`
- key binding
- label
- `RefreshMode`
- optional confirmation
- async `execute(items)` implementation
- optional completion-probe factory

The runtime only asks the selected action what it needs. It never switches on domain action names.

### `CompletionProbe[T]`

Polling completion is per selected item:

```python
class CompletionProbe[T](ABC):
    @abstractmethod
    def complete(self, current: T | None) -> bool: ...
```

A probe captures the pre-action baseline when it is created. The runtime reloads the source and feeds the latest item to the probe until all selected items complete or the generic timeout expires.

This supports arbitrary semantics: status transitions, generation changes, resource versions, job completion, API state, or disappearance of an item.

### `SelectorHooks[T]`

Lifecycle hooks exist only at architectural boundaries:

- `before_refresh`
- `after_refresh`
- `before_action`
- `after_action`
- `after_poll`
- `on_poll_timeout`
- `on_error`

`PollEvent` exposes the action ID, attempt number, pending count, completed count, and timeout state. Hooks are extension points, not the primary control flow.

## Runtime state

`SelectorState[T, K]` is independent of Textual and owns:

- current items
- query
- marked keys
- sort column and direction
- pending keys
- completed keys
- timed-out keys
- busy/status state

`SelectorRuntime[T, K]` owns filtering, sorting, selection resolution, refresh orchestration, action execution, and polling. These behaviors are unit-testable without a terminal UI.

The runtime is also the concurrency authority. Source loads are serialized, only one action may be active at a time, polling reloads use the same source-load lock as idle/user refreshes, and cancellation clears pending/busy state before propagating. The Textual layer reflects this state rather than coordinating backend concurrency itself.

## Textual frontend

`FuzzySelectorApp[T, K]` is a generic view/controller over `SelectorRuntime`.

It owns UI concerns only:

- table rendering
- filter keystrokes
- cursor selection
- mark-and-advance behavior
- dynamic action bindings
- confirmation/help screens
- clipboard invocation
- progress animation
- header-click sorting

`select_many()` and `select_one()` use the same application in selection-return mode. CLI consumers therefore do not need a second selector implementation.

## Polling model

There is exactly one action-refresh orchestration path:

```text
action
  ├─ NONE → finish immediately
  ├─ ONCE → reload source once
  └─ POLL → build probes → reload source → evaluate probes → emit PollEvent → repeat
```

Domain completion semantics live exclusively inside probes. Optional idle refresh uses the same `ItemSource.load()` and refresh hooks with `RefreshReason.IDLE`. A timeout moves still-pending keys to `timed_out` rather than `done`; disappearance is intentionally passed to the consumer probe as `None`, so each domain defines whether a missing item means completion.

## Argo adapter

Argo CD is a consumer, not part of the framework:

```text
sphr2k_cli/argo/
├── model.py      ArgoApplication dataclass
├── parser.py     raw Kubernetes object → typed model
├── client.py     Kubernetes SDK I/O + auth retry + mutations
├── source.py     async ItemSource adapter
├── actions.py    actions + completion probes
└── ui.py         columns + selector composition
```

Raw Kubernetes response dictionaries stop at the parser/client boundary. Everything above it uses `ArgoApplication`.

Argo-specific completion rules live in `SyncCompletionProbe` and `RefreshCompletionProbe`; the generic runtime is unaware of Argo operation phases or resource versions.

## Genericity proof

Tests include a second typed consumer built around a frozen `Process(pid, name, cpu)` dataclass with three columns, stable integer keys, multi-selection, and its own `SelectionAction[Process]`. It uses only the public selector contracts and runtime; no Argo/Kubernetes types or special subclassing are involved.

## Non-negotiable rules

- No raw `dict` domain objects outside backend parsing boundaries.
- No `Any` in the public framework API.
- No action-kind string dispatch chains.
- No consumer imports from `fuzzy_selector`.
- No Textual imports in matching/model/state/runtime modules.
- Stable typed keys define identity.
- All refreshes go through `ItemSource`.
- All completion polling goes through `CompletionProbe`.
- Actions own action behavior; columns own presentation projections.
- Hooks observe extension points; they do not replace the normal control flow.
- Framework behavior is tested independently from consumer behavior.
