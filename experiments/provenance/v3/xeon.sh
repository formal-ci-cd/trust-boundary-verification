#!/bin/sh
# Run from the previous Xeon work root. Never executes the archived workflow.
set -eu
baseline=$PWD/provenance-resolve.RLUSyNju
case ${TRIAL:-original} in
  original)
    source=$baseline
    pin=967ce5e837aaa111322d94e686517c53616e06a322e11ffb439eedcc8047ec32;;
  constraint)
    source=$(mktemp -d "$PWD/priority-source.XXXXXXXX")
    gzip -dc > "$source/model.smv"
    pin=9ccdb9e93e977098acb6be68129d26d4e4d61dcf4af22cdb0a300814386aac02;;
  *) exit 2;;
esac
solver=$PWD/NuSMV-2.7.0-linux64
echo "$pin  $source/model.smv" | sha256sum -c -
echo "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f  $solver/bin/NuSMV" | sha256sum -c -
out=$(mktemp -d "$PWD/recheck-structure.XXXXXXXX")
cd "$out"
echo "${out##*/}"
printf '%s\n' 'read_model -i model.smv' go_bmc 'check_ltlspec_bmc_onepb -p "FALSE" -k 1 -l X' quit > request.txt
cmp request.txt "$baseline/request.txt"
image=sha256:f1c49d9be782036d88309529706dcd820539c00ba6632337a0fd50cd21383c48
cat >run.sh <<'CONTAINER'
set -eu
cd /work
rc=0
start=$(date +%s)
timeout -k 10 43200 /opt/nusmv/bin/NuSMV -int <request.txt >solver.log 2>&1 || rc=$?
printf 'exit=%s elapsed=%s\n' "$rc" "$(($(date +%s)-start))" >stats.txt
if test -r /sys/fs/cgroup/memory.peak; then cat /sys/fs/cgroup/memory.peak >cgroup-peak-bytes; fi
sha256sum solver.log >>stats.txt
exit "$rc"
CONTAINER
cid=$(docker run --detach --pull=never --network=none --read-only --memory=96g --memory-swap=96g --cpus=2 \
  --user "$(id -u):$(id -g)" --mount "type=bind,src=$solver,dst=/opt/nusmv,readonly" \
  --mount "type=bind,src=$source/model.smv,dst=/work/model.smv,readonly" \
  --mount "type=bind,src=$PWD,dst=/work" -w /work "$image" sh run.sh)
echo "$cid" >cid
docker wait "$cid" >exit
docker inspect --format '{{.State.ExitCode}} {{.State.OOMKilled}}' "$cid" >docker-state
cat docker-state
if test -f stats.txt; then cat stats.txt; fi
if test -f cgroup-peak-bytes; then cat cgroup-peak-bytes; fi
grep -E 'specification FALSE|-> State:|^\*\*\* This is NuSMV|^ERROR|^error' solver.log |head -5
