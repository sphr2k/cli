# Delta: kpods

## ADDED Requirements

### Requirement: Workload resolution rules

Command operations SHALL resolve targets as follows: when a workload/filter is supplied, all matching pods are returned directly without a selector; when no workload is supplied, the command SHALL invoke interactive selection rather than silently operating on every pod; `--yes` with no workload SHALL act on all pods explicitly.

#### Scenario: Supplied workload bypasses selector

- **WHEN** a workload is supplied and matches pods
- **THEN** the matching pods are returned directly and no selector is invoked

#### Scenario: Omitted workload selects interactively

- **WHEN** no workload is supplied in a TTY session without `--yes`
- **THEN** the interactive selector is invoked to choose pods

#### Scenario: Omitted workload without TTY refuses

- **WHEN** no workload is supplied, `--yes` is not given, and the session is not a TTY
- **THEN** the command fails with an actionable error and performs no operation

### Requirement: No accidental delete-all

A destructive operation SHALL NOT target all pods merely because the user omitted a workload. The safe default for `delete` with an omitted workload SHALL be interactive selection.

#### Scenario: Delete with omitted workload

- **WHEN** `delete` is run without a workload in a TTY session
- **THEN** the user must select pods interactively; no pod is deleted before a selection is made

#### Scenario: Delete-all requires explicit --yes

- **WHEN** `delete` is run without a workload
- **THEN** all pods are targeted only if `--yes` was explicitly provided

### Requirement: Separation of object access and interactive sessions

Kubernetes pod object retrieval/mutation SHALL be separated from interactive stream operations (shell exec, log streaming, shell probing) so that each concern is independently testable.

#### Scenario: Object access is non-interactive

- **WHEN** pods are listed or deleted
- **THEN** only non-interactive SDK object operations are used

#### Scenario: Interactive sessions are isolated

- **WHEN** a shell is opened or logs are streamed
- **THEN** the interactive session component is used, preserving TTY behavior for exec

### Requirement: No process termination in reusable infrastructure

Reusable pod clients and session runners SHALL NOT call `die()` (or otherwise terminate the process) for ordinary operational failures. They SHALL raise typed exceptions or return explicit results; CLI/UI boundaries are responsible for presentation and exit behavior.

#### Scenario: Shell not found

- **WHEN** neither `bash` nor `sh` can be verified in the pod
- **THEN** an explicit shell-not-found exception is raised for the caller to surface

#### Scenario: Operational failure

- **WHEN** a pod operation fails (e.g. API error)
- **THEN** the failure is raised/returned, not converted into a process exit inside the reusable component

### Requirement: Isolated SDK-to-domain mapping

The mapping from Kubernetes SDK pod objects to the domain `Pod` model SHALL be isolated into a focused function/module with module-level imports.

#### Scenario: Mapping is testable in isolation

- **WHEN** an SDK pod object is mapped to the domain model
- **THEN** the mapping is exercised by a dedicated test without a live cluster