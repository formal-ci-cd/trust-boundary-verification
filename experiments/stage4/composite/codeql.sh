#!/bin/bash
# Read only the frozen regression fixtures. No workflow is executed.
set -euo pipefail
export HOME=/tmp/home PATH=/opt/tools/codeql:$PATH
mkdir "$HOME"
cp -R /opt/tools/codeql-home/.codeql "$HOME/"
cd /tmp
codeql version
for name in pre-incident mitigation; do
  root="/inputs/$name"
  test "$(find "$root" -type f | wc -l)" -eq 3
  mkdir "/results/$name"
  timeout 180 codeql database create "/tmp/$name" --language=actions --build-mode=none --source-root="$root" >"/results/$name/db.log" 2>&1
  for suite in default broad; do
    pack='codeql/actions-queries@0.6.41'
    if [[ $suite == broad ]]; then pack="$pack:codeql-suites/actions-security-and-quality.qls"; fi
    timeout 180 codeql database analyze "/tmp/$name" --threads=2 --ram=2300 --format=sarif-latest \
      --output="/results/$name/$suite.sarif" "$pack" >"/results/$name/$suite.log" 2>&1
    tail -3 "/results/$name/$suite.log"
  done
done
