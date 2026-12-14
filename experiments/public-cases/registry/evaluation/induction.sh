#!/bin/bash
# Copy induction*.py, strengthen.py, safety_only.py, xeon-results.csv and this script into each batch directory.
set -euo pipefail
umask 077
root=$(pwd -P)
e=experiments/public-cases/registry/evaluation
image=sha256:f1c49d9be782036d88309529706dcd820539c00ba6632337a0fd50cd21383c48
sha256sum --quiet -c frozen.sha256
awk '/^MemAvailable:/ {ok=$2>=64*1024*1024} END{exit !ok}' /proc/meminfo
case ${1:-zigzag} in
  zigzag) batch=induction-v1; extra=(); cmd=(/launcher/induction.py /previous) ;;
  dual) batch=induction-v2; extra=(-v "$root/induction-v1/data/run:/initial:ro")
        cmd=(/launcher/induction_dual.py /previous /initial) ;;
  strengthen) batch=induction-v3; extra=(-v "$root/induction-v1/data/run:/initial:ro")
        cmd=(/launcher/strengthen.py /previous /initial) ;;
  *) exit 2 ;;
esac
mkdir "$batch/data"
docker run -d --name "tbv-run01-$batch" --pull=never --network=none --user "$(id -u):$(id -g)" \
  --read-only --init --cap-drop ALL --security-opt=no-new-privileges --pids-limit=512 \
  --memory=12g --memory-swap=12g --tmpfs /tmp:rw,nosuid,size=512m \
  --log-opt max-size=10m --log-opt max-file=2 \
  -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp -e PYTHONPATH="/src/$e" \
  -v "$root/source:/src:ro" -v "$root/$batch:/launcher:ro" \
  -v "$root/NuSMV-2.7.0-linux64:/solver:ro" -v "$root/wide/long:/previous:ro" \
  "${extra[@]}" -v "$root/$batch/data:/output" "$image" \
  bash -ec 'export PATH=/solver/bin:$PATH; exec python3 -u "$@" /output/run' _ "${cmd[@]}" \
  > "$batch/container"
cat "$batch/container"
