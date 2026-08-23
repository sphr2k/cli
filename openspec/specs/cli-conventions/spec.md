# CLI Conventions Specification

## Purpose

Binding project conventions for the sphr2k CLI: how confirmations work and how the CLI talks to external systems. These rules exist because agents have repeatedly re-introduced the forbidden behaviors; they are final.

## Requirements

### Requirement: No confirmation prompt for force sync

The argo CLI SHALL NOT present a yes/no confirmation for force sync. In the TUI, `ForceSyncAction` MUST NOT override `confirmation()` (the base class default returning `None` is the only acceptable implementation). On the CLI, `argo sync --force` MUST NOT add a force-sync-specific prompt beyond the standard multi-target safety rules that apply to all operations. The operator's explicit choice to force sync (Ctrl-F, `--force`) is itself the confirmation.

#### Scenario: Force sync from the TUI

- **WHEN** the user triggers force sync with Ctrl-F on one or more selected applications
- **THEN** the force sync executes immediately without a confirmation screen

#### Scenario: Force sync from the CLI

- **WHEN** the user runs `argo sync <workload> --force`
- **THEN** no force-sync-specific yes/no prompt is shown

### Requirement: Kubernetes access via Python bindings

The CLI SHALL access Kubernetes through the official Python `kubernetes` bindings and MUST NOT shell out to or wrap `kubectl`.

#### Scenario: Kubernetes operation

- **WHEN** the CLI needs to read or mutate Kubernetes state
- **THEN** it does so via the Python `kubernetes` client, not by invoking `kubectl`

### Requirement: No wrapping external CLIs

The CLI SHALL implement functionality with native Python libraries and MUST NOT wrap external command-line tools as a substitute, unless no library equivalent exists and the exception is called out in a spec change.

#### Scenario: External tool would be convenient

- **WHEN** a task could be solved by shelling out to an external CLI
- **THEN** the implementation uses a Python library instead

#### Exception: System clipboard access

The `fuzzy_selector/textual/clipboard.py` module invokes the platform clipboard command (`pbcopy` on macOS, `xclip`/`wl-copy` on Linux) via `subprocess` because no pure-Python library provides reliable cross-platform system clipboard access. This is a permitted exception to the "No wrapping external CLIs" requirement.