#!/bin/sh
set -eu
solver=$PWD/NuSMV-2.7.0-linux64
echo "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f  $solver/bin/NuSMV" | sha256sum -c -
work=$(mktemp -d "$PWD/paths6.XXXXXXXX")
cd "$work"
echo "${work##*/}"
mkdir results inputs
cd inputs
tar xzf - --no-same-owner --no-same-permissions
count=${COUNT:?}
pin=${PIN:?}
echo "$pin  SHA256SUMS" | sha256sum -c -
sha256sum -c --quiet SHA256SUMS
test "$(wc -l <order)" = "$count"
cat >run.sh <<'CONTAINER'
set -eu
id=$1
case "$id" in ''|*[!0-9]*) exit 42;; esac
mkdir "/results/$id"
cd "/results/$id"
ln -s "/input/$id.smv" model.smv
start=$(date +%s%N)
rc=0
left=$(($END - $(date +%s)))
test "$left" -gt 0 || left=1
test "$left" -le "$LIMIT" || left=$LIMIT
request=/input/commands
if test -f "/input/$id.in"; then request="/input/$id.in"; fi
timeout -k 3 "$left" stdbuf -oL -eL /opt/nusmv/bin/NuSMV -int < "$request" > solver.log 2>&1 &
target=$!
(
 while kill -0 "$target" 2>/dev/null; do
   for pid in $(cat /proc/"$target"/task/"$target"/children 2>/dev/null);do
     awk -v t="$(date +%s)" '/^VmHWM:/{print t, $2}' /proc/"$pid"/status 2>/dev/null || :
   done
   if test $(($(date +%s%N)-start)) -lt 1200000000; then sleep .05; else sleep 2; fi
 done
) > rss-kib &
monitor=$!
wait "$target" || rc=$?
finish=$(date +%s%N)
wait "$monitor" || :
printf '%s %s\n' "$rc" "$(((finish-start)/1000000))" > status
sha256sum solver.log >>status
printf '%s %s\n' "$id" "$rc"
CONTAINER
cd ..
image=sha256:f1c49d9be782036d88309529706dcd820539c00ba6632337a0fd50cd21383c48
docker run --rm --ulimit stack=134217728:134217728 -e "END=${END:?}" -e "LIMIT=${LIMIT:-300}" -e "PARALLEL=${PARALLEL:-4}" --pull=never --network=none --read-only --memory="${MEMORY:-60g}" --memory-swap="${MEMORY:-60g}" --cpus="${CPUS:-5}" \
 --user "$(id -u):$(id -g)" --mount "type=bind,src=$solver,dst=/opt/nusmv,readonly" \
 --mount "type=bind,src=$work/inputs,dst=/input,readonly" \
 --mount "type=bind,src=$work/results,dst=/results" -w /results "$image" \
 sh -c 'xargs -a /input/order -P "$PARALLEL" -n 1 sh /input/run.sh' >progress
test "$(wc -l <progress)" = "$count"
tar czf traces.tgz -C results --exclude=model.smv .
sha256sum traces.tgz
sha256sum inputs/SHA256SUMS
cut -d' ' -f2 progress |sort|uniq -c
