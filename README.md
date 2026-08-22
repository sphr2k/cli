# sphr2k-cli

Personal CLI toolkit (Python 3.14, uv-managed).

## Install

    uv tool install .

## Tools

### argo

    argo sync [WORKLOAD] [--force]     # hard refresh + sync
    argo disable-sync [WORKLOAD]        # disable automated sync
    argo scale {up|down|status}         # scale Argo CD reconcilers

`WORKLOAD` is a fuzzy substring on `namespace/name`; omitted -> fzf multi-select.
Context is taken from `$KUBE_CONTEXT`.
