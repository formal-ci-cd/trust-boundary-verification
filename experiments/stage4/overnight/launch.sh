#!/bin/bash
# From a fresh subdirectory of the XEON study. Only frozen models and offline scripts.
set -euo pipefail
umask 077
here=$(pwd -P)
root=$(dirname "$here")
image=sha256:f1c49d9be782036d88309529706dcd820539c00ba6632337a0fd50cd21383c48
(cd "$root/boundary-v3" && sha256sum --quiet -c inputs.sha256)
sha256sum --quiet -c inputs.sha256
mkdir data
docker run -d --name "tbv-run01-$(basename "$here")" --pull=never --network=none \
   --user "$(id -u):$(id -g)" --read-only --init --cap-drop ALL --security-opt=no-new-privileges \
   --tmpfs /tmp:rw,nosuid,nodev,size=1g -w /study -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
   -e PYTHONPATH=/src/experiments/public-cases/registry/evaluation \
   -v "$root/boundary-v3/source:/src:ro" -v "$root/NuSMV-2.7.0-linux64:/solver:ro" \
   -v "$here/source:/study:ro" \
   -v "$here/data:/output" "$image" bash -ec '
     export PATH=/solver/bin:$PATH
     exec python3 -u sensitivity.py launch /study/prepared /output/run
   ' > container
cat container
