#!/usr/bin/env bash
# リモート（iisec-ml, x86_64 251GB）での大メモリ検証の展開と見届け.
# 画像転送 → Windows原本フルCTL（96g上限）→ BMC深追い（k=500）→ 完了までpoll.
set -uo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
R=iisec@iisec-ml
BASE=/mnt/1ssd/ito/tbv

echo "[1/5] リモート準備"
ssh -o BatchMode=yes $R "mkdir -p $BASE/win-ctl $BASE/bmc" || exit 1

echo "[2/5] dev画像転送とload"
if ssh $R "docker image inspect tbv-rust-dev:local >/dev/null 2>&1"; then
  echo "画像は既にある"
else
  docker save tbv-rust-dev:local | gzip -1 | ssh $R 'gunzip | docker load' || exit 1
fi

echo "[3/5] モデルとスクリプト配置"
scp -q "$ROOT/outputs/rust/windows-recheck-e7811c5/model.smv" $R:$BASE/win-ctl/model.smv || exit 1
ssh $R "cat > $BASE/run_ctl.sh" <<'REMOTE'
#!/usr/bin/env bash
cd /mnt/1ssd/ito/tbv/win-ctl
docker run --rm -v /mnt/1ssd/ito/tbv:/work -w /work --memory 96g --cpus 14 \
  tbv-rust-dev:local bash -c '/tmp/target/debug/workflow-smv verify /work/win-ctl/model.smv --log /work/win-ctl/check.log --timeout 604800 > /work/win-ctl/result.json' \
  > /work/win-ctl/run.log 2>&1
echo $? > /work/win-ctl/done.txt
REMOTE

echo "[4/5] CTL開始（96 GiB上限・実質タイムアウトなし）"
ssh $R "test -f $BASE/win-ctl/done.txt || { setsid nohup bash $BASE/run_ctl.sh >/dev/null 2>&1 & echo started; }"

echo "[5/5] 完了までpoll（5分ごと, 最大14時間）"
for i in $(seq 1 168); do
  sleep 300
  st=$(ssh -o BatchMode=yes $R "cat $BASE/win-ctl/done.txt 2>/dev/null || echo running; grep -cE 'is true|is false' $BASE/win-ctl/check.log 2>/dev/null || true")
  echo "[$(date +%H:%M)] CTL: $(echo "$st" | tr '\n' ' ')"
  if [ "$(echo "$st" | head -1)" != "running" ]; then
    echo "=== CTL終了 ==="
    scp -q $R:$BASE/win-ctl/result.json "$ROOT/outputs/rust/windows-remote-ctl-result.json" || true
    scp -q $R:$BASE/win-ctl/check.log "$ROOT/outputs/rust/windows-remote-ctl-check.log" || true
    head -30 "$ROOT/outputs/rust/windows-remote-ctl-result.json" 2>/dev/null
    exit 0
  fi
done
echo "14時間経過しても未完了（リモートで継続中）"
