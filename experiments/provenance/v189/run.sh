#!/bin/bash
set -euo pipefail
v=experiments/provenance/v189/scaling189.py
dest=${1:?fresh destination}
binary=${2:?release binary}
case "${3:?group}" in
 short) sizes=0,12,24,48,72,96,120,144
        pin=588c175919b684c1851d77c5e0933625a412e75d15954d0c8facd16798e4b39e
        limit=1200 ;;
 long)  sizes=168,192,216,240,252
        pin=712683a38b78180f5d40d94c7daad26c7343f7af6868165d007875ede7c66f62
        limit=3600 ;;
 *) exit 2 ;;
esac
python3 -B "$v" "$dest" "$sizes" --freeze
for mode in measure audit; do
  opt=()
  if [[ $mode == audit ]]; then opt=(--audit); fi
  date -u
  python3 -u -B "$v" "$dest" "$sizes" --pin "$pin" --binary "$binary" --workers "${4:-12}" --limit "$limit" "${opt[@]}"
done
date -u
