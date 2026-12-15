#!/bin/sh
# Two fixed generated models only. No YAML, action, credentials or live services.
set -eu
solver=$PWD/NuSMV-2.7.0-linux64
echo "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f  $solver/bin/NuSMV" | sha256sum -c -
work=$(mktemp -d "$PWD/bounded-priority.XXXXXXXX")
cd "$work"
echo "${work##*/}"
tar xf - 238/model.smv.gz 328/model.smv.gz
image=sha256:f1c49d9be782036d88309529706dcd820539c00ba6632337a0fd50cd21383c48
for i in 328 238; do
  cd "$work/$i"
  gzip -dc model.smv.gz > model.smv
  if [ "$i" = 238 ]; then h=396823052a1c42c01ba088743c1325b026ff084bf6b322b98622416b6412535c
  else h=9bc69904b6f66f998c542210936636de498c4fa871ec838daf5c83ff46a8076a
  fi
  echo "$h  model.smv" | sha256sum -c -
  printf '%s\n' 'read_model -i model.smv' go_bmc 'echo EDGE' 'check_ltlspec_bmc_onepb -p "FALSE" -k 1 -l X' 'echo ENTER' 'check_ltlspec_bmc_onepb -p "X !v3_entered" -k 1 -l X' 'echo END' quit > request
  echo '9c303656b72b130389939b4c0ed44d39e0a83e151dff56a358b414119d630247  request' | sha256sum -c -
  cat >run.sh <<'CONTAINER'
set -eu
rc=0
start=$(date +%s)
timeout -k 10 600 /opt/nusmv/bin/NuSMV -int <request >solver.log 2>&1 || rc=$?
echo "$rc $(($(date +%s)-start))" >stats
if test -r /sys/fs/cgroup/memory.peak; then cat /sys/fs/cgroup/memory.peak >>stats; fi
sha256sum solver.log >>stats
exit "$rc"
CONTAINER
  rc=0
  docker run --rm --pull=never --network=none --read-only --memory=60g --memory-swap=60g --cpus=2 \
    --user "$(id -u):$(id -g)" --mount "type=bind,src=$solver,dst=/opt/nusmv,readonly" \
    --mount "type=bind,src=$PWD,dst=/work" -w /work "$image" sh run.sh || rc=$?
  echo "$i $rc"
  if test -f stats; then cat stats; fi
  grep -E 'specification|State: [12].[12]|pc_j[0-9]+ = s0|^ERROR|^error' solver.log |head -15
done
