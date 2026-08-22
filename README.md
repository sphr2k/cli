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
argo sync [WORKLOAD] [--force] [--yes] [--dry-run]        hard refresh + sync
argo disable-sync [WORKLOAD] [--yes] [--dry-run]          disable automated sync
argo enable-sync [WORKLOAD] [--yes] [--dry-run]           enable automated sync
argo scale {up|down|status} [--yes] [--dry-run]           scale Argo CD reconcilers
kpods [NAMESPACE]                      interactive pod table
kpods delete [WORKLOAD] [--yes] [--dry-run]               delete matched pods
kpods logs [WORKLOAD] [--yes] [--dry-run]                 tail logs for matched pods
```

When a subcommand omits `WORKLOAD`, it opens the generic multi-selector. `WORKLOAD` is a case-insensitive substring of `namespace/name`.

Flags:

- `--yes, -y` – skip confirmation for automation. Required for non-interactive bulk operations.
- `--dry-run` – print planned scope/targets and exit 0 without mutating.
- Multi-target safety: when `WORKLOAD` matches >1 item, the CLI prints the matched keys/count and
  requires confirmation. If stdout is not a TTY and `--yes` is not set, it exits 1 with
  `refusing to act on N items without --yes in non-interactive mode`. On a TTY it prompts `[y/N]`
  (reading stdin, handling EOF) and cancels unless the answer is `y`/`yes`.
- `argo scale down` (replicas 0) is destructive: it always requires confirmation even for a single
  target unless `--yes` is given, showing `argocd/argocd-application-controller (sts)` and
  `argocd-applicationset-controller (deploy)` with the same TTY/non-TTY rules.
- `argo scale up`/`down` support `--dry-run` (show planned action). `argo scale status` is read-only; `--dry-run` is a no-op that still prints the current reconciler pods.
- Per-item errors: each `client.*` call is wrapped; failures print operation, target key, API status/reason/body and a hint (kube context, permissions). Any failure exits 1: full failure or partial success both exit 1 with a summary; only all-success exits 0. `--dry-run` never calls the client.
- When `WORKLOAD` is empty and the selector would be used, a non-TTY without `--yes` exits 1 with a hint to pass a workload or use `--yes`.

Interactive bindings:

```text
Enter        sync selected / cursor row
Ctrl-F       force sync (no confirmation)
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
