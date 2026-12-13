#!/bin/bash
# Run inside the offline container. Only the artificial YAML is extracted.
set -euo pipefail
export HOME=/tmp/home PATH=/opt/tools/codeql:$PATH
mkdir "$HOME"
cp -R /opt/tools/codeql-home/.codeql "$HOME/"
cd /tmp
codeql version
codeql resolve packs | grep 'actions-queries' || true
for c in /experiment/cases/*; do
  id=${c##*/}
  mkdir "/result/$id" "$id"
  mkdir -p "$id/.github/workflows"
  cp "$c"/*.yml "$id/.github/workflows/"
  match=''
  for prev in /tmp/{artifact,cache}-*; do
    if [[ "$prev" != "/tmp/$id" && -s "/result/${prev##*/}/results.sarif" ]] && diff -qr "$prev" "$id" >/dev/null; then
      match=${prev##*/}
      break
    fi
  done
  if [[ -n "$match" ]]; then
    echo "$match" >"/result/$id/reuse"
    continue
  fi
  echo "$id"
  start=$(date +%s%N)
  rc=0
  timeout 180 bash -ec '
    codeql database create "/tmp/db-$1" --language=actions --build-mode=none --source-root="/tmp/$1"
    codeql database analyze "/tmp/db-$1" --threads=2 --ram=2300 --format=sarif-latest --output="/result/$1/results.sarif" codeql/actions-queries@0.6.41
  ' _ "$id" >"/result/$id/tool.log" 2>&1 || rc=$?
  echo "$rc $((($(date +%s%N)-start)/1000000))" >"/result/$id/status"
  if [[ "$rc" != 0 && "$rc" != 124 ]]; then tail -15 "/result/$id/tool.log"; exit "$rc"; fi
done
