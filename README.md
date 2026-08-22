# sphr2k-cli

Python 3.14 CLI toolkit with a reusable, strongly typed fuzzy selector TUI built on Textual.

## Install

```bash
uv tool install .
```

## Fuzzy selector framework

`src/sphr2k_cli/fuzzy_selector/` is application-agnostic. Consumers provide typed items plus:

- an async `ItemSource[T]`
- a stable typed key function
- searchable text and table `Column[T]` definitions
- `SelectionAction[T]` objects with their own key bindings
- optional per-item `CompletionProbe[T]` objects for polling actions
- lifecycle hooks for refreshes, actions, errors, and background polling

The framework owns filtering, sorting, cursor selection, multi-select, status/spinner rendering, confirmations, copy/help UX, polling orchestration, and optional selection-return mode. Domain adapters never need to modify the Textual application.

See `docs/fuzzy-selector.md` for the API and architecture.

## Argo tool

Argo CD is the first consumer of the generic framework:

```text
argo                                  interactive application table
argo sync [WORKLOAD] [--force]       hard refresh + sync
argo disable-sync [WORKLOAD]         disable automated sync
argo enable-sync [WORKLOAD]          enable automated sync
argo scale {up|down|status}           scale Argo CD reconcilers
```

When a subcommand omits `WORKLOAD`, it opens the generic multi-selector. `WORKLOAD` is a case-insensitive substring of `namespace/name`.

Interactive bindings:

```text
Enter        sync selected / cursor row
Ctrl-F       force sync (confirmation)
Ctrl-A       toggle autosync
Tab          mark row and advance
Ctrl-R       refresh selected / cursor row
c            copy application name(s)
?            help
Type         fuzzy filter
Backspace    delete filter character
Esc          clear filter
q / Ctrl-C   quit
```

Column headers are sortable. Sync, force-sync, and refresh actions show per-row progress and use Argo-specific completion probes while the framework performs the polling.

Kubernetes context is taken from `$KUBE_CONTEXT` when set.

## Quality gates

```bash
uv run ruff check .
uv run pyright
uv run pytest
```

The reusable framework and Argo adapter are checked with strict Pyright settings. Textual behavior is covered with headless `run_test()` tests.
