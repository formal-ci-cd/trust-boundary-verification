#!/bin/sh
set -eu
V=experiments/provenance
D=${1:?directory with the v16 base run}
ruby "$V/v6/sites.rb" outputs/provenance-study-v1/selection.json outputs/provenance-v2/files ab36cd700d31fd712bdd8ee0fc0f8b6069d313af731cde42ee0b6005e265cc9f step-aliases > "$D/dev.jsonl"
ruby "$V/v6/sites.rb" outputs/provenance-v6/holdout/selection.json outputs/provenance-v6/holdout/files bc3fca911042c041f3ba9a4512d1a415169ab0c5a3c1620478253f327345a684 step-aliases > "$D/confirm.jsonl"
