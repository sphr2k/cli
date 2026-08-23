# Delta: fuzzy-selector

## ADDED Requirements

### Requirement: Display-independent column sorting

`Column[T]` SHALL support an optional `sort_key` projection that is independent of the display `render` projection. When `sort_key` is omitted, sorting SHALL use the case-insensitive rendered text (current behavior). `sortable=False` SHALL disable sorting regardless of whether a `sort_key` is present.

#### Scenario: Numeric sort key

- **WHEN** a column renders values as `"2"`, `"10"`, `"3"` and provides `sort_key` returning the underlying integers
- **THEN** ascending sort orders the rows 2, 3, 10

#### Scenario: Non-string sort key

- **WHEN** a column provides a `sort_key` returning `datetime` or integer values
- **THEN** sorting uses those values, not the rendered text

#### Scenario: Default rendered-text sorting

- **WHEN** a column has no `sort_key`
- **THEN** sorting is case-insensitive over the rendered text, and toggling the same header reverses the order

#### Scenario: Non-sortable column

- **WHEN** a column is declared `sortable=False`
- **THEN** clicking its header does not change the sort state

#### Scenario: Sorting survives refresh

- **WHEN** the source is refreshed while a sort column and direction are active
- **THEN** the new items are displayed with the same sort column and direction

### Requirement: Explicit probe outcomes

Polling completion SHALL be expressed as an explicit outcome model distinguishing at least `PENDING`, `SUCCEEDED`, and `FAILED`, with an optional human-readable message. The boolean `complete()` contract SHALL be replaced; all in-repo probes SHALL migrate in the same change.

#### Scenario: Pending then success

- **WHEN** a probe returns `PENDING` and later `SUCCEEDED` for an item
- **THEN** the item moves from pending to done and is rendered as succeeded

#### Scenario: Pending then failure

- **WHEN** a probe returns `FAILED` for an item
- **THEN** the item moves to a terminal failed state, is not retried, and is rendered distinctly from success and timeout

#### Scenario: Disappearance is a domain decision

- **WHEN** a selected item no longer exists in the source and the probe is asked about `None`
- **THEN** the probe (not the framework) decides the outcome, e.g. `SUCCEEDED` with a message for deleted resources

### Requirement: Failure and timeout are distinct runtime states

Runtime state SHALL represent failed terminal items separately from timed-out items. A polling timeout SHALL never be represented as success.

#### Scenario: Mixed success and failure

- **WHEN** a polling action covers multiple items and some probes report `FAILED` while others report `SUCCEEDED`
- **THEN** the runtime records succeeded items as done, failed items as failed, and reports both counts

#### Scenario: Timeout is not failure

- **WHEN** the polling deadline expires with items still pending
- **THEN** those items are recorded as timed out (not failed) and the status reflects a timeout, not completion

### Requirement: Poll events carry outcome counts

`PollEvent` SHALL expose, per polling attempt, how many items remain pending, how many succeeded in that attempt, how many failed in that attempt, and whether the overall poll timed out.

#### Scenario: Hook receives correct counts

- **WHEN** a polling attempt completes 2 items successfully and 1 item fails
- **THEN** the `after_poll` event reports the remaining pending count, 2 succeeded, and 1 failed

### Requirement: Textual binding compatibility boundary

All use of Textual private binding internals SHALL be isolated behind a single documented compatibility function. Configured selector bindings SHALL take priority over conflicting focused-widget bindings.

#### Scenario: Configured binding wins over focused widget

- **WHEN** a configured selector binding (e.g. `tab` for mark) conflicts with the focused DataTable's own `tab` handling
- **THEN** the selector binding is invoked

#### Scenario: Compatibility wrapper regression

- **WHEN** the compatibility wrapper is exercised by its regression test
- **THEN** the test fails if the expected priority binding behavior no longer holds after a Textual upgrade

### Requirement: Stable public API surface

`sphr2k_cli.fuzzy_selector` SHALL explicitly export the supported public API, including the probe outcome types. Internal Textual compatibility helpers SHALL remain internal. The framework package SHALL NOT import Argo, Kubernetes, or any other consumer-specific dependency.

#### Scenario: Framework imports are domain-free

- **WHEN** the framework package is imported
- **THEN** no Argo or Kubernetes module is imported as a result