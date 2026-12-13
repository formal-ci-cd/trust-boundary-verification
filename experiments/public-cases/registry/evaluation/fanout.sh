#!/bin/bash
# Existing frozen XEON evaluation. The original long/ is always read-only.
set -euo pipefail
umask 077
image=sha256:f1c49d9be782036d88309529706dcd820539c00ba6632337a0fd50cd21383c48
e=experiments/public-cases/registry/evaluation
root=$(pwd -P)
flags=(--pull=never --network=none --user "$(id -u):$(id -g)" --read-only --init
       --cap-drop ALL --security-opt=no-new-privileges --pids-limit=512
       --memory=144g --memory-swap=144g --tmpfs /tmp:rw,nosuid,size=512m
       --log-opt max-size=10m --log-opt max-file=2
       -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp -e PYTHONPATH="/src/$e"
       -v "$root/source:/src:ro" -v "$root/launcher:/launcher:ro"
       -v "$root/NuSMV-2.7.0-linux64:/solver:ro" -v "$root/build:/build:ro"
       -v "$root/packet:/packet:ro" -v "$root/long:/previous:ro" -v "$root/short:/short:ro")
cmd=("$image" bash -ec 'export PATH=/solver/bin:$PATH; exec python3 -u /launcher/fanout.py "$@"' _)
case "${1:-}" in
  check)
    sha256sum --quiet -c frozen.sha256
    python3 "source/$e/validate_xeon.py" short | tail -1
    docker run --rm "${flags[@]}" "${cmd[@]}" --preflight ;;
  start)
    sha256sum --quiet -c frozen.sha256
    for file in long/slot?/container; do
      test "$(docker inspect -f '{{.State.Running}}' "$(cat "$file")")" = false
    done
    awk '/^MemAvailable:/ {ok=$2>=154*1024*1024} END{exit !ok}' /proc/meminfo
    mkdir wide
    docker run -d --name "tbv-$(basename "$root")-parallel" "${flags[@]}" \
      -v "$root/wide:/output" "${cmd[@]}" >wide/container
    cat wide/container ;;
  status)
    docker inspect -f '{{.Name}} {{.State.Status}} exit={{.State.ExitCode}} OOM={{.State.OOMKilled}}' "$(cat wide/container)"
    docker logs --tail 3 "$(cat wide/container)"
    python3 launcher/progress.py wide/long ;;
  verify)
    python3 "source/$e/validate_xeon.py" wide/long ;;
  *) echo 'usage: bash launcher/fanout.sh check|start|status|verify' >&2; exit 2;;
esac
