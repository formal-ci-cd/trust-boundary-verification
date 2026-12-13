#!/bin/bash
# Offline container. Only generated synthetic YAML is mounted as analyzer input.
set -euo pipefail
export HOME=/tmp/home PATH=/opt/tools/codeql:$PATH
mkdir "$HOME"
cp -R /opt/tools/codeql-home/.codeql "$HOME/"
cd /tmp
codeql version | tee /results/version.txt
for src in /inputs/*; do
  id=${src##*/}
  [[ "$id" == *-split ]] && continue
  echo "$id"
  mkdir -p "/tmp/$id/.github/workflows" "/results/$id"
  cp "$src"/.github/workflows/*.yml "/tmp/$id/.github/workflows/"
  cd "/results/$id"
  sha256sum "/tmp/$id/.github/workflows/"*.yml > hashes.txt
  if ! timeout 180 codeql database create "/tmp/db-$id" --language=actions --build-mode=none --source-root="/tmp/$id" >db.log 2>&1; then
    tail -10 db.log
    continue
  fi
  for suite in default broad; do
    pack='codeql/actions-queries@0.6.41'
    if [[ $suite == broad ]]; then pack="$pack:codeql-suites/actions-security-and-quality.qls"; fi
    if timeout 180 codeql database analyze "/tmp/db-$id" --threads=2 --ram=2300 --format=sarif-latest --output="$suite.sarif" "$pack" >"$suite.log" 2>&1; then
      touch "$suite.ok"
    else
      tail -10 "$suite.log"
    fi
  done
done
