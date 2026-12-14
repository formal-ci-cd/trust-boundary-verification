#!/bin/bash
set -euo pipefail
umask 077
here=$(pwd -P)
root=$(dirname "$here")
image=sha256:f1c49d9be782036d88309529706dcd820539c00ba6632337a0fd50cd21383c48
sha256sum --quiet -c inputs.sha256
mkdir data
docker run -d --name "tbv-run01-$(basename "$here")" --pull=never --network=none \
   --user "$(id -u):$(id -g)" --read-only --init --cap-drop ALL --security-opt=no-new-privileges \
   --tmpfs /tmp:rw,exec,nosuid,nodev,size=4g -w /src -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
   -v "$root/NuSMV-2.7.0-linux64:/solver:ro" -v "$here/source:/src:ro" \
   -v "$here/data:/output" "$image" bash -ec '
     export PATH=/solver/bin:$PATH CARGO_HOME=/tmp/cargo CARGO_TARGET_DIR=/tmp/target
     mkdir "$CARGO_HOME"
     cp -R /usr/local/cargo/registry "$CARGO_HOME/"
     cargo build --offline --locked
     cp "$CARGO_TARGET_DIR/debug/workflow-smv" /output/
     python3 -u matrix.py /output/workflow-smv /src/predictions.json /output/run
   ' > container
cat container
