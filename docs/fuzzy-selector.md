# Fuzzy selector framework

A reusable, keyboard-driven Textual selector for arbitrary typed Python objects.
The framework is generic and strictly typed (Python 3.14, strict Pyright) and
knows nothing about Kubernetes, Argo CD, or any other consumer domain.

## Dependency direction

Dependencies point in one direction only:

```text
public model / contracts          (model.py)
        ↓
state + runtime                   (state.py, runtime.py)
        ↓
UI adapters (Textual)             (textual/)
        ↑
consumer domains (argo, k8s_pods) depend on the public API — never the reverse
```

`model`, `state`, and `runtime` MUST NOT import Textual. The Textual package MAY
import framework model/runtime types. Consumers MAY depend on the public
framework API; the framework MUST NOT depend on any consumer.

## Package layout

```text
fuzzy_selector/
├── __init__.py          explicit public API exports
├── matching.py          pure fuzzy matching
├── model.py             public contracts, events, and config
├── state.py             mutable selector state
├── runtime.py           refresh/action/poll orchestration
└── textual/
    ├── __init__.py
    ├── app.py            Textual lifecycle + action orchestration
    ├── bindings.py       key-name translation + priority-binding compat wrapper
    ├── table.py          row/cell presentation + row-key bookkeeping
    ├── presenter.py      status line + help text formatting
    ├── clipboard.py      platform clipboard adapter
    ├── screens.py        confirmation/help modals
    └── selection.py      select_one/select_many convenience API
```

The Textual layer is an **adapter**, not framework core. `app.py` keeps the
Textual lifecycle and orchestration; `bindings.py`, `table.py`, and
`presenter.py` own focused presentation concerns (see
[Textual compatibility boundary](#textual-compatibility-boundary)).

## Core contracts

### `SelectorConfig[T, K]`

The composition root for one selector. It contains the source, stable key
function, searchable projection, copy projection, columns, actions, hooks,
polling policy, and framework bindings.

`K` is constrained to `Hashable`. Identity is never reconstructed from rendered
table cells.

Configuration rejects duplicate column keys, duplicate action IDs, duplicate
action key bindings, collisions between action bindings and framework bindings,
and collisions among framework bindings themselves (accept, mark, copy, help,
quit, backspace, and clear-filter as applicable).

### `ItemSource[T]`

```python
class ItemSource[T](Protocol):
    async def load(self) -> Sequence[T]: ...
```

A `Protocol` (structural typing): implement `load` on any class without
inheriting. All refresh paths use this contract: initial load, action refresh,
completion polling, and optional idle refresh. Synchronous backends belong
behind an adapter and can use `asyncio.to_thread` there. `StaticSource` is a
ready-made in-memory source.

### `Column[T]`

A column owns its display projection (`render`) and optional style projection.
Filtering is independent of visible columns and is driven by `search_text`.

Sorting is **separate from display**. A column may define an explicit
`sort_key` projection that is independent of the rendered text:

```python
Column(
    key="age",
    title="AGE",
    render=lambda item: item.age_human,  # "3d" for display
    sort_key=lambda item: item.age_seconds,  # int for correct ordering
)
```

- If `sort_key` is omitted, sorting falls back to the **case-insensitive
  rendered text** (the historical behavior).
- `sort_key` may return any value orderable with `<` (`str`, `int`, `float`,
  `datetime`, …) — see the `Sortable` protocol. This makes numeric and date
  sorting correct (`2 < 10`, not `"10" < "2"`).
- `sortable=False` disables sorting for the column regardless of whether a
  `sort_key` is present.

### `SelectionAction[T]`

Actions are polymorphic objects, not string kinds dispatched through
conditionals. `SelectionAction` is an **ABC** (retained deliberately — see
[Protocol vs ABC](#protocol-vs-abc)): it provides default implementations of
`confirmation()` and `completion_probe()` (both `None`) plus a class-attribute
contract. Each action defines:

- stable `id`
- key binding
- label
- `RefreshMode` (`NONE`, `ONCE`, or `POLL`)
- optional confirmation prompt
- async `execute(items)` implementation
- optional completion-probe factory (required when `refresh_mode` is `POLL`)

The runtime only asks the selected action what it needs. It never switches on
domain action names.

### `CompletionProbe[T]`

Polling completion is per selected item and expressed as an **explicit
outcome**, not a boolean:

```python
class ProbeState(Enum):
    PENDING = auto()  # still in progress; keep polling
    SUCCEEDED = auto()  # reached the desired end state
    FAILED = auto()  # reached a terminal error state (not retried)


@dataclass(frozen=True, slots=True)
class ProbeResult:
    state: ProbeState
    message: str | None = None  # optional human-readable detail


class CompletionProbe[T](Protocol):
    def probe(self, current: T | None) -> ProbeResult: ...
```

`CompletionProbe` is a `Protocol` (structural typing): implement `probe` on any
class without inheriting. A probe captures the pre-action baseline when it is
created. The runtime reloads the source and feeds the latest item (or `None` if
the item disappeared) to the probe until every selected item is `SUCCEEDED` or
`FAILED`, or the generic timeout expires.

This supports arbitrary semantics: status transitions, generation changes,
resource versions, job completion, API state, or disappearance of an item.
When a selected item is no longer returned by the source, the runtime passes
`None` to its probe — the probe (not the framework) decides what that means.
For a delete-style action a probe typically returns
`ProbeResult(ProbeState.SUCCEEDED, "item removed")` for `None`; for an
update-style action it may keep returning `PENDING` until the timeout.

### `SelectorHooks[T]`

Lifecycle hooks exist only at architectural boundaries. It is a base class with
no-op defaults — subclass and override only what you need:

- `before_refresh` / `after_refresh`
- `before_action` / `after_action`
- `after_poll`
- `on_poll_timeout`
- `on_error`

`PollEvent` exposes the action ID, attempt number, and per-attempt counts:
`pending` (still outstanding), `succeeded`, `failed`, and `timed_out`. Hooks
are extension points, not the primary control flow.

## Runtime state

`SelectorState[T, K]` is independent of Textual and owns:

- current items
- query
- marked keys
- sort column and direction
- `pending` keys (action in flight)
- `done` keys (probe `SUCCEEDED`)
- `failed` keys (probe `FAILED`, terminal — not retried)
- `timed_out` keys (still pending when the deadline expired)
- busy/status state

`failed` and `timed_out` are **distinct terminal states** (see
[Failure vs timeout](#failure-vs-timeout-semantics)).

`SelectorRuntime[T, K]` owns filtering, sorting, selection resolution, refresh
orchestration, action execution, and polling. These behaviors are unit-testable
without a terminal UI.

The runtime is also the concurrency authority. Source loads are serialized,
only one action may be active at a time, polling reloads use the same source-load
lock as idle/user refreshes, and cancellation clears pending/busy state before
propagating. The Textual layer reflects this state rather than coordinating
backend concurrency itself.

## Polling model

There is exactly one action-refresh orchestration path:

```text
action
  ├─ NONE → finish immediately (selected keys → done)
  ├─ ONCE → reload source once (selected keys → done)
  └─ POLL → build probes → loop:
              reload source
              evaluate each pending probe → SUCCEEDED / FAILED / PENDING
              move SUCCEEDED → done, FAILED → failed
              emit PollEvent(pending, succeeded, failed)
              repeat while pending and before the deadline
            on deadline: remaining pending → timed_out, emit on_poll_timeout
```

Domain completion semantics live exclusively inside probes. Optional idle
refresh uses the same `ItemSource.load()` and refresh hooks with
`RefreshReason.IDLE`.

## Failure vs timeout semantics

A polling item ends in exactly one of three terminal states, and the UI and
status line never render a failure or timeout as success:

| State       | Meaning                                   | Glyph | Color  |
| ----------- | ----------------------------------------- | ----- | ------ |
| `done`      | probe returned `SUCCEEDED`                | `✓`   | green  |
| `failed`    | probe returned `FAILED` (terminal, no retry) | `✗` | red    |
| `timed_out` | still `PENDING` when the deadline expired | `!`   | yellow |

The status line summarizes the outcome:

- all succeeded → `✓ <label>: complete`
- some failed → `<label>: N failed`
- some timed out → `<label>: N timed out`
- both → `<label>: N failed, M timed out`

`PollEvent` reports the per-attempt `succeeded` and `failed` counts so hooks can
observe partial success as partial success. A timeout is never reported as a
completion.

## Protocol vs ABC

The framework evaluates each contract against the rule: *prefer `Protocol` when
it improves third-party implementation ergonomics and strict typing stays clear;
retain an ABC when shared behavior or a controlled base-class contract is
genuinely useful.*

| Contract          | Kind      | Rationale |
| ----------------- | --------- | --------- |
| `ItemSource[T]`   | Protocol  | Single-method interface, no shared behavior. |
| `CompletionProbe[T]` | Protocol | Single-method interface, no shared behavior; consumers implement `probe` without a base class. |
| `SelectionAction[T]` | ABC     | Provides default `confirmation()`/`completion_probe()` and a ClassVar contract (`id`, `key`, `label`, `refresh_mode`); a Protocol cannot supply those defaults. |
| `SelectorHooks[T]` | base class | No-op defaults; consumers inherit and override a subset (a Protocol would force implementing every hook). |

## Textual compatibility boundary

Textual's public dynamic binding API does not expose a `priority` flag, but
configured selector keys (e.g. `tab` to mark, `enter` to act) MUST win over the
focused widget's own bindings and the focus system's default `tab`. The single
sanctioned workaround — calling the private `App._bindings.bind(...,
priority=True)` — is isolated in **one** place:

```python
# textual/bindings.py
def install_priority_binding(app, key, action, description) -> None: ...
```

`FuzzySelectorApp` calls `install_priority_binding(...)` and never touches
`_bindings` directly. A regression test asserts a configured binding wins over a
focused widget's conflicting binding, and a unit test locks the `priority=True`
flag. If a future Textual release exposes priority publicly, only the body of
`install_priority_binding` changes. No other Textual private API is used.

## Examples

The examples below use a generic `Process` domain (no Argo/Kubernetes types).

### Static / simple selection

```python
from dataclasses import dataclass
from sphr2k_cli.fuzzy_selector import Column, select_many


@dataclass(frozen=True, slots=True)
class Process:
    pid: int
    name: str


procs = (Process(42, "python"), Process(7, "sshd"))
chosen = select_many(
    procs,
    key=lambda p: p.pid,
    label=lambda p: f"{p.pid} {p.name}",
    title="Pick processes",
)
```

### Custom `ItemSource`

```python
import asyncio
from collections.abc import Sequence
from sphr2k_cli.fuzzy_selector import Column, FuzzySelectorApp, SelectorConfig


class ProcessSource:
    def __init__(self, client) -> None:
        self._client = client

    async def load(self) -> Sequence[Process]:
        return await asyncio.to_thread(self._client.list_processes)


config = SelectorConfig(
    title="Processes",
    source=ProcessSource(client),
    key=lambda p: p.pid,
    search_text=lambda p: f"{p.pid} {p.name}",
    copy_text=lambda p: str(p.pid),
    columns=(Column(key="name", title="NAME", render=lambda p: p.name),),
)
FuzzySelectorApp(config).run()
```

### Custom columns with `sort_key`

```python
from sphr2k_cli.fuzzy_selector import Column

columns = (
    Column(key="name", title="NAME", render=lambda p: p.name),
    Column(
        key="cpu",
        title="CPU",
        render=lambda p: f"{p.cpu:.1f}",
        sort_key=lambda p: p.cpu,  # numeric, not string, ordering
    ),
    Column(
        key="started",
        title="STARTED",
        render=lambda p: p.started.isoformat(),
        sort_key=lambda p: p.started,  # datetime ordering
    ),
)
```

### An action with `ONCE`

```python
import asyncio
from collections.abc import Sequence
from sphr2k_cli.fuzzy_selector import RefreshMode, SelectionAction


class RestartAction(SelectionAction[Process]):
    id = "restart"
    key = "r"
    label = "Restart"
    refresh_mode = RefreshMode.ONCE  # reload the source once after execute

    def __init__(self, client) -> None:
        self._client = client

    async def execute(self, items: Sequence[Process]) -> None:
        await asyncio.gather(*(asyncio.to_thread(self._client.restart, p) for p in items))
```

### An action with `POLL` and explicit probe outcomes

```python
import asyncio
from sphr2k_cli.fuzzy_selector import (
    CompletionProbe,
    ProbeResult,
    ProbeState,
    RefreshMode,
    SelectionAction,
)


class RestartProbe:
    """No base class — conforms to CompletionProbe[Process] structurally."""

    def __init__(self, initial_pid: int) -> None:
        self._initial_pid = initial_pid

    def probe(self, current: Process | None) -> ProbeResult:
        if current is None:
            return ProbeResult(ProbeState.SUCCEEDED, "process gone")
        if current.pid != self._initial_pid:
            return ProbeResult(ProbeState.SUCCEEDED, "restarted")
        if current.state == "error":
            return ProbeResult(ProbeState.FAILED, "restart failed")
        return ProbeResult(ProbeState.PENDING)


class PollRestartAction(SelectionAction[Process]):
    id = "restart-poll"
    key = "enter"
    label = "Restart"
    refresh_mode = RefreshMode.POLL

    def __init__(self, client) -> None:
        self._client = client

    async def execute(self, items) -> None:
        await asyncio.gather(*(asyncio.to_thread(self._client.restart, p) for p in items))

    def completion_probe(self, item: Process) -> CompletionProbe[Process]:
        return RestartProbe(item.pid)
```

### Custom bindings

```python
from sphr2k_cli.fuzzy_selector import SelectorBindings

bindings = SelectorBindings(
    toggle_mark="m",  # mark a row
    copy="y",  # copy selection
    help="h",
    quit=("q", "ctrl+c"),
    backspace="backspace",
    clear_filter="escape",
)
```

### Optional hooks

```python
from sphr2k_cli.fuzzy_selector import PollEvent, SelectorHooks


class LoggingHooks(SelectorHooks[Process]):
    async def after_poll(self, event: PollEvent) -> None:
        print(
            f"poll {event.attempt}: {event.succeeded} ok, {event.failed} failed, "
            f"{event.pending} pending"
        )

    async def on_error(self, error: Exception) -> None:
        print(f"selector error: {error}")
```

## Argo adapter

Argo CD is a consumer, not part of the framework:

```text
sphr2k_cli/argo/
├── model.py      ArgoApplication dataclass
├── parser.py     raw Kubernetes object → typed model
├── client.py     Kubernetes SDK I/O via the shared kube adapter
├── source.py     async ItemSource adapter
├── actions.py    actions + completion probes
└── ui.py         columns + selector composition
```

Raw Kubernetes response dictionaries stop at the parser/client boundary.
Everything above it uses `ArgoApplication`. Argo-specific completion rules live
in `SyncCompletionProbe` and `RefreshCompletionProbe`; the generic runtime is
unaware of Argo operation phases or resource versions.

## Genericity proof

Tests include a second typed consumer built around a frozen `Process(pid, name,
cpu)` dataclass with three columns, stable integer keys, multi-selection, and
its own `SelectionAction[Process]`. It uses only the public selector contracts
and runtime; no Argo/Kubernetes types or special subclassing are involved.

## Non-negotiable rules

- No raw `dict` domain objects outside backend parsing boundaries.
- No `Any` in the public framework API.
- No action-kind string dispatch chains.
- No consumer imports from `fuzzy_selector`.
- No Textual imports in matching/model/state/runtime modules.
- Stable typed keys define identity.
- All refreshes go through `ItemSource`.
- All completion polling goes through `CompletionProbe` with explicit outcomes.
- Actions own action behavior; columns own presentation projections.
- Hooks observe extension points; they do not replace the normal control flow.
- A failure or timeout is never rendered as success.
- Framework behavior is tested independently from consumer behavior.