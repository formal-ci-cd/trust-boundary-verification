#!/bin/bash
# Run from the existing run01 directory, with these three files in safety-v1/.
set -euo pipefail
umask 077
root=$(pwd -P)
e=experiments/public-cases/registry/evaluation
image=sha256:f1c49d9be782036d88309529706dcd820539c00ba6632337a0fd50cd21383c48
sha256sum --quiet -c frozen.sha256
awk '/^MemAvailable:/ {ok=$2>=154*1024*1024} END{exit !ok}' /proc/meminfo
mkdir safety-v1/data
docker run -d --name tbv-run01-safety-v1 --pull=never --network=none --user "$(id -u):$(id -g)" \
  --read-only --init --cap-drop ALL --security-opt=no-new-privileges --pids-limit=512 \
  --memory=144g --memory-swap=144g --tmpfs /tmp:rw,nosuid,size=512m \
  --log-opt max-size=10m --log-opt max-file=2 \
  -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp -e PYTHONPATH="/src/$e" \
  -v "$root/source:/src:ro" -v "$root/safety-v1:/launcher:ro" \
  -v "$root/NuSMV-2.7.0-linux64:/solver:ro" -v "$root/wide/long:/previous:ro" \
  -v "$root/safety-v1/data:/output" "$image" \
  bash -ec 'export PATH=/solver/bin:$PATH; exec python3 -u /launcher/safety_only.py /previous /output/run' \
  > safety-v1/container
cat safety-v1/container
