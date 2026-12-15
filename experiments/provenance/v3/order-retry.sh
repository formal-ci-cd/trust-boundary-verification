#!/bin/sh
set -eu
solver=$PWD/NuSMV-2.7.0-linux64
echo "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f  $solver/bin/NuSMV" | sha256sum -c -
work=$(mktemp -d "$PWD/order-retry.XXXXXXXX")
cd "$work"
echo "${work##*/}"
tar xzf - 238.smv commands
echo '5f45d659dc9c2738969a6de2fb1d7391ae9d2dd97ead6bbf052e792057d6ab5a  238.smv' | sha256sum -c -
echo '76b42bdedca95540ea94d31f020bc174e1876195c981adb7b964793d57f23244  commands' | sha256sum -c -
ln -s 238.smv model.smv
rc=0
image=sha256:f1c49d9be782036d88309529706dcd820539c00ba6632337a0fd50cd21383c48
cat >run.sh <<'CONTAINER'
set -eu
rc=0
start=$(date +%s)
timeout -k 10 600 stdbuf -oL -eL /opt/nusmv/bin/NuSMV -int <commands >solver.log 2>&1 || rc=$?
echo "$rc $(($(date +%s)-start))" >stats
if test -r /sys/fs/cgroup/memory.peak; then cat /sys/fs/cgroup/memory.peak >>stats; fi
sha256sum solver.log >>stats
exit "$rc"
CONTAINER
docker run --rm --pull=never --network=none --read-only --memory=48g --memory-swap=48g --cpus=2 --ulimit stack=134217728:134217728 \
 --user "$(id -u):$(id -g)" --mount "type=bind,src=$solver,dst=/opt/nusmv,readonly" \
 --mount "type=bind,src=$work,dst=/work" -w /work "$image" sh run.sh || rc=$?
echo "$rc"
if test -f stats; then cat stats; fi
grep -E 'invariant !v3_wrong_order|invariant !v3_received|^ERROR|^error' solver.log |head -4
