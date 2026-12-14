#!/bin/bash
# Run inside a new directory next to the existing frozen packet and solver.
set -euo pipefail
umask 077
here=$(pwd -P)
root=$(dirname "$here")
(cd "$root" && sha256sum --quiet -c frozen.sha256)
sha256sum --quiet -c inputs.sha256
mkdir data
image=sha256:f1c49d9be782036d88309529706dcd820539c00ba6632337a0fd50cd21383c48
docker run -d --name "tbv-run01-$(basename "$here")" --pull=never --network=none \
  --user "$(id -u):$(id -g)" --read-only --init --cap-drop ALL --security-opt=no-new-privileges \
  --tmpfs /tmp:rw,exec,nosuid,nodev,size=4g -w /src -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  -v "$here/source:/src:ro" -v "$root/NuSMV-2.7.0-linux64:/solver:ro" \
  -v "$root/packet:/packet:ro" -v "$here/data:/output" "$image" bash -ec '
    export CARGO_HOME=/tmp/cargo CARGO_TARGET_DIR=/tmp/target PATH="/solver/bin:$PATH"
    mkdir "$CARGO_HOME"
    cp -R /usr/local/cargo/registry "$CARGO_HOME/"
    rustc --version
    cargo build --locked --offline
    cp "$CARGO_TARGET_DIR/debug/workflow-smv" /output/
    e=experiments/public-cases/registry/evaluation
    python3 -u "$e/boundary.py" /output/workflow-smv /packet /output/run
    python3 "$e/boundary_audit.py" /packet /output/run /output/witness.csv
  ' > container
cat container
