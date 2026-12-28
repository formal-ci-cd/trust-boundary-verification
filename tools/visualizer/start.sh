#!/bin/sh
# Run only on loopback. Keep uploaded definitions, models and logs outside git.
set -eu
cd "$(dirname "$0")/../.."
dir=outputs/visualizer-next
mkdir -p "$dir/runs"
solver=${VIZ_NUSMV:-$(command -v NuSMV || true)}
if [ ! -x "$solver" ]; then
    echo 'NuSMV が見つかりません．VIZ_NUSMV で実行物を指定してください．' >&2
    exit 1
fi
if [ -z "${VIZ_COMPILER:-}" ]; then
    cargo build --locked --release --target-dir "$dir/build"
    VIZ_COMPILER="$dir/build/release/workflow-smv"
fi
python="$dir/venv/bin/python"
if [ ! -x "$python" ]; then
    uv venv --python '>=3.11' "$dir/venv"
fi
if ! "$python" -c 'import yaml' 2>/dev/null; then
    uv pip install --python "$python" 'pyyaml==6.0.3'
fi
exec "$python" -B tools/visualizer/server.py --compiler "$VIZ_COMPILER" --nusmv "$solver" \
    --host 127.0.0.1 --port "${VIZ_PORT:-8765}" --work-dir "$dir/runs"
