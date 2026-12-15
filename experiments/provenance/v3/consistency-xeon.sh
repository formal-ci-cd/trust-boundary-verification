#!/bin/sh
set -eu
solver=$PWD/NuSMV-2.7.0-linux64
echo "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f  $solver/bin/NuSMV" | sha256sum -c -
work=$(mktemp -d "$PWD/save-consistency.XXXXXXXX")
cd "$work"
echo "${work##*/}"
mkdir results inputs
cd inputs
tar xzf - --no-same-owner --no-same-permissions
count=107
case ${TRIAL:-original} in
original) pin=8bc45d580a201818160b595aea063b14dbbc802fc8629e3110dfbf21182afe0b;;
inductive) pin=e32ca653daa460a06aa0d2eaa0873f374035ba1622eedcf9335f1065d9af6039;;
activation) pin=bbc7abc7dbb7d9ef1888d9baf598cbbb31932ad161a23299e37bd14859a55447; count=11;;
receipt) pin=f04f57bd8f4fead01338707bb6cb58565de657f5ad7b40187ad47b935b0f34ff; count=5;;
objects) pin=7f647755c6e8b6d26f3803253eaaed1c467797d0a04adfc5ffa0a56f99fec2e8; count=37;;
deep) pin=48dddd99479f25d967f22ae8a6e1136320100f2a172e02661d89b60889c9f474; count=14;;
short) pin=98217e70579210d646c723535ec547d293841801a0c46a8b29d2708e9217ce05; count=2;;
*) exit 2;;
esac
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
start=$(date +%s)
rc=0
timeout -k 3 "${LIMIT:-90}" stdbuf -oL -eL /opt/nusmv/bin/NuSMV -int < /input/commands > solver.log 2>&1 || rc=$?
printf '%s %s\n' "$rc" "$(($(date +%s)-start))" > status
sha256sum solver.log >>status
printf '%s %s\n' "$id" "$rc"
CONTAINER
cd ..
image=sha256:f1c49d9be782036d88309529706dcd820539c00ba6632337a0fd50cd21383c48
docker run --rm -e "LIMIT=${LIMIT:-90}" -e "PARALLEL=${PARALLEL:-4}" --pull=never --network=none --read-only --memory="${MEMORY:-60g}" --memory-swap="${MEMORY:-60g}" --cpus="${CPUS:-5}" \
 --user "$(id -u):$(id -g)" --mount "type=bind,src=$solver,dst=/opt/nusmv,readonly" \
 --mount "type=bind,src=$work/inputs,dst=/input,readonly" \
 --mount "type=bind,src=$work/results,dst=/results" -w /results "$image" \
 sh -c 'xargs -a /input/order -P "$PARALLEL" -n 1 sh /input/run.sh' >progress
test "$(wc -l <progress)" = "$count"
tar czf traces.tgz -C results --exclude=model.smv .
sha256sum traces.tgz
cut -d' ' -f2 progress |sort|uniq -c
