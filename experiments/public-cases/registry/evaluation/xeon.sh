#!/bin/bash
# Run in the dedicated XEON directory. No workflow commands, no network inside Docker.
set -euo pipefail
umask 077
image=sha256:f1c49d9be782036d88309529706dcd820539c00ba6632337a0fd50cd21383c48
here=experiments/public-cases/registry/evaluation
root=$(pwd -P)
solver=$root/NuSMV-2.7.0-linux64
base=(--pull=never --network=none --cap-drop ALL --security-opt=no-new-privileges
      --user "$(id -u):$(id -g)" --read-only --init --pids-limit=256
      --cpus=2 --memory=24g --memory-swap=24g
      -v "$root/source:/src:ro" -v "$solver:/solver:ro" -w /src
      -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp)
case "${1:-}" in
build)
  mkdir build
  docker run --rm "${base[@]}" --tmpfs /tmp:rw,exec,nosuid,nodev,size=4g -v "$root/build:/result" "$image" bash -ec '
    export CARGO_HOME=/tmp/cargo CARGO_TARGET_DIR=/tmp/target
    mkdir "$CARGO_HOME"
    cp -R /usr/local/cargo/registry "$CARGO_HOME/"
    export PATH="/solver/bin:$PATH"
    rustc --version
    cargo build --locked --offline -j 2
    cargo test --offline --locked -j 2 --test regression observation_cases -- --test-threads=2
    cp "$CARGO_TARGET_DIR/debug/workflow-smv" /result/
  ' >build/build.log 2>&1 || { tail -25 build/build.log; exit 1; }
  tail -9 build/build.log
  find source packet -type f -print0 | sort -z | xargs -0 sha256sum > frozen.sha256
  sha256sum build/workflow-smv NuSMV-2.7.0-linux64/bin/NuSMV >> frozen.sha256
  ;;
short|long)
  sha256sum --quiet -c frozen.sha256
  seconds=8
  if [[ $1 == long ]]; then
    seconds=43200
    python3 "source/$here/validate_xeon.py" short
    # Avoid contention on a shared machine. A Docker limit applies separately to each worker.
    awk '/^MemAvailable:/ {ok=$2 >= 60*1024*1024} END {exit !ok}' /proc/meminfo
  fi
  mkdir "$1"
  for worker in 0 1; do
    unit="$1/slot$worker"
    mkdir "$unit"
    name="tbv-$(basename "$root")-$1-$worker"
    docker run -d --name "$name" "${base[@]}" --tmpfs /tmp:rw,nosuid,size=512m \
      --log-opt max-size=10m --log-opt max-file=2 \
      -v "$root/packet:/packet:ro" -v "$root/build:/build:ro" -v "$root/$unit:/output" \
      "$image" bash -ec 'export PATH=/solver/bin:$PATH; exec python3 -u "$@"' _ \
      "$here/xeon.py" /packet /build/workflow-smv /output/work --seconds "$seconds" --worker "$worker" \
      > "$unit/container"
    cat "$unit/container"
  done
  ;;
status)
  for unit in "${2:-long}"/slot[01]; do
    id=$(cat "$unit/container")
    docker inspect -f '{{.Name}} status={{.State.Status}} exit={{.State.ExitCode}} OOM={{.State.OOMKilled}}' "$id"
    docker logs --tail 3 "$id"
    find "$unit/work" -name progress.json | while read -r p; do
      if [[ ! -f ${p%/*}/run.json ]]; then echo "$p"; cat "$p"; fi
    done
  done
  ;;
*) echo "usage: bash $here/xeon.sh build|short|long|status [short|long]" >&2; exit 2;;
esac
