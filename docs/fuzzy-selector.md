# Fuzzy selector architecture

## Goal

Provide one reusable, keyboard-driven Textual selector for arbitrary typed Python objects. The framework must not know anything about Kubernetes, Argo CD, or any other consumer domain.

The architecture is intentionally split into three layers:

```text
consumer domain
    ↓
fuzzy_selector model + runtime
    ↓
fuzzy_selector Textual frontend
```

Dependencies only point downward. Domain code supplies behavior through typed objects and protocols; the framework never imports a consumer.

## Core concepts

### `SelectorConfig[T, K]`

The composition root for one selector. It contains the source, stable key function, searchable projection, copy projection, columns, actions, hooks, polling policy, and bindings.

`K` is constrained to `Hashable` because keys are used for selection and progress tracking. The UI does not reconstruct identity from rendered table cells.

### `ItemSource[T]`

```python
class ItemSource[T](Protocol):
    async def load(self) -> Sequence[T]: ...
```

All refresh paths use the same source contract: initial load, explicit refresh, action refresh, completion polling, and optional idle polling.

Synchronous APIs belong behind a source adapter and can use `asyncio.to_thread` there.

### `Column[T]`

A column owns its render projection and optional style projection. Filtering is independent of visible columns and is driven by `search_text`.

### `SelectionAction[T]`

Actions are polymorphic objects, not string kinds dispatched through conditionals.

Each action defines:

- stable `id`
- key binding
- label
- `RefreshMode`
- optional confirmation
- async `execute(items)` implementation
- optional completion probe factory

The framework only asks the selected action what it needs. It never switches on domain action names.

### `CompletionProbe[T]`

Polling completion is per selected item:

```python
class CompletionProbe[T](ABC):
    @abstractmethod
    def complete(self, current: T | None) -> bool: ...
```

The probe captures the pre-action baseline when it is created. The runtime then reloads the source and feeds the latest item to the probe until all selected items complete or the generic timeout expires.

This supports arbitrary semantics: status transitions, generation changes, resource versions, job completion, API state, or disappearance of an item.

### `SelectorHooks[T]`

Lifecycle hooks exist at architectural boundaries:

- `before_refresh`
- `after_refresh`
- `before_action`
- `after_action`
- `on_error`

Hooks are extension points, not the primary control flow. Normal behavior belongs in sources, actions, probes, columns, and the runtime.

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

The runtime owns filtering, sorting, selection resolution, refresh orchestration, action execution, and polling. This makes the behavior directly unit-testable without a terminal UI.

## Textual frontend

`FuzzySelectorApp[T, K]` is a generic renderer/controller over `SelectorRuntime`.

It owns only UI concerns:

- table rendering
- filter keystrokes
- cursor movement
- mark-and-advance behavior
- dynamic action bindings
- confirmation modal
- help modal
- clipboard integration
- progress glyph animation
- header-click sorting

It contains no consumer-specific branching.

`select_many()` and `select_one()` use the same application in selection-return mode, so CLI subcommands do not need a second selector implementation.

## Polling model

There is exactly one polling orchestration path in `SelectorRuntime`.

```text
action
  ├─ NONE → finish immediately
  ├─ ONCE → reload source once
  └─ POLL → build probes → reload source → evaluate probes → repeat
```

Domain semantics live exclusively inside the probes.

Optional idle polling uses the same `ItemSource.load()` and lifecycle hooks with a distinct `RefreshReason.IDLE`.

## Argo adapter

Argo CD is a consumer, not part of the framework.

```text
sphr2k_cli/argo/
├── model.py      ArgoApplication dataclass
├── client.py     Kubernetes API boundary + raw-object parsing
├── source.py     async ItemSource adapter
├── actions.py    sync / force / autosync / refresh actions + probes
└── ui.py         columns + selector composition
```

Raw Kubernetes response dictionaries stop in `client.py`. Everything above that boundary uses `ArgoApplication`.

Argo-specific polling rules are implemented as `SyncCompletionProbe` and `RefreshCompletionProbe`; the generic runtime is unaware of Argo operation phases or resource versions.

## Non-negotiable design rules

- No raw `dict` domain objects outside backend parsing boundaries.
- No `Any` in the public framework API.
- No action-kind string dispatch chains.
- No consumer imports from `fuzzy_selector`.
- No Textual imports in domain/runtime modules.
- Stable typed keys define identity.
- All refreshes go through `ItemSource`.
- All polling goes through `CompletionProbe`.
- Actions own action behavior; columns own presentation projections.
- Framework behavior is unit-tested independently from consumer behavior.
