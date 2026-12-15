#!/bin/sh
# Offline structure check only. The only input is an already generated SMV.
set -eu
solver=$(pwd)/NuSMV-2.7.0-linux64
test -x "$solver/bin/NuSMV"
work=$(mktemp -d "$PWD/provenance-resolve.XXXXXXXX")
cd "$work"
printf '%s\n' "${work##*/}"
gzip -dc > model.smv
echo '967ce5e837aaa111322d94e686517c53616e06a322e11ffb439eedcc8047ec32  model.smv' | sha256sum -c -
sha256sum "$solver/bin/NuSMV"
printf '%s\n' 'read_model -i model.smv' go_bmc 'check_ltlspec_bmc_onepb -p "FALSE" -k 1 -l X' quit > request.txt
image=sha256:f1c49d9be782036d88309529706dcd820539c00ba6632337a0fd50cd21383c48
rc=0
start=$(date +%s)
docker run --rm --pull=never --network=none --read-only --memory=64g --memory-swap=64g \
  --mount "type=bind,src=$solver,dst=/opt/nusmv,readonly" \
  --mount "type=bind,src=$PWD,dst=/work,readonly" -w /work -i "$image" \
  timeout -k 10 360 /opt/nusmv/bin/NuSMV -int <request.txt >solver.log 2>&1 || rc=$?
printf 'exit=%s elapsed=%s\n' "$rc" "$(($(date +%s)-start))"
sha256sum solver.log
grep -E 'specification FALSE|-> State:|^\*\*\* This is NuSMV|^ERROR|^error' solver.log |head -6
exit "$rc"
