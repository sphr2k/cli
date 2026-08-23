# Delta: kubernetes-adapter

## ADDED Requirements

### Requirement: Shared kubeconfig loading with context

A single shared internal adapter SHALL own Kubernetes configuration loading, honoring the `KUBE_CONTEXT` environment variable. Domain clients SHALL NOT duplicate kubeconfig loading logic.

#### Scenario: KUBE_CONTEXT forwarding

- **WHEN** `KUBE_CONTEXT` is set and the adapter loads configuration
- **THEN** the kubeconfig is loaded for that context

#### Scenario: Config failure is explicit

- **WHEN** kubeconfig loading fails
- **THEN** the adapter raises an explicit configuration error and no partially initialized client/session is exposed

### Requirement: Single 401 retry

The shared adapter SHALL retry an operation at most once after an HTTP 401, reloading configuration before the retry. Non-401 API exceptions SHALL propagate unchanged.

#### Scenario: 401 then success

- **WHEN** an operation fails with 401 and succeeds after configuration reload
- **THEN** the operation is retried exactly once and returns the result

#### Scenario: Second 401 propagates

- **WHEN** an operation fails with 401, is retried, and fails with 401 again
- **THEN** the second 401 propagates to the caller

#### Scenario: Non-401 propagates without retry

- **WHEN** an operation fails with a non-401 API exception
- **THEN** the exception propagates unchanged and no retry or config reload occurs

### Requirement: SDK typing containment

Unavoidable Kubernetes SDK typing casts and Pyright suppressions SHALL be localized to the thin adapter boundary (and the thin SDK-object mapping functions). Domain and business modules SHALL NOT carry broad file-level Pyright suppressions for SDK typing.

#### Scenario: Domain modules stay strict

- **WHEN** the project is type-checked in strict mode
- **THEN** domain modules (argo, k8s_pods, tools) pass without file-level suppression comments