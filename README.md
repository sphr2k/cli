# sphr2k-cli

Personal CLI toolkit (Python 3.14, uv-managed).

## Install

    uv tool install .

## Tools

### argo

    argo                                 # interactive table (textual TUI, needs a TTY)
    argo sync [WORKLOAD] [--force]        # hard refresh + sync
    argo disable-sync [WORKLOAD]          # disable automated sync
    argo enable-sync [WORKLOAD]           # enable automated sync
    argo scale {up|down|status}           # scale Argo CD reconcilers

`WORKLOAD` is a fuzzy substring on `namespace/name`; omitted -> fzf multi-select
(for the subcommands) or the full interactive table (for plain `argo`).

In the interactive TUI: `Enter` sync, `Ctrl-F` force sync, `Ctrl-A` disable-sync,
`Ctrl-E` enable-sync, `Space` mark rows, `r` refresh, `q` quit.

Context is taken from `$KUBE_CONTEXT`.
