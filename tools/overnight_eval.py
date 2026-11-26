#!/usr/bin/env python3
"""固定68構成評価のオーバーナイト並列実行器.

使い方:
  python3 tools/overnight_eval.py                       # 全68構成, 6並列, 期限まで継続
  python3 tools/overnight_eval.py --cases 01 20 ...     # 構成番号の絞り込み
  python3 tools/overnight_eval.py --maxpar 6 --deadline "2026-11-27 08:00"

各構成は `python3 experiments/evaluate.py fixed <id>` を新しいdevコンテナ1つで実行する.
実行中のコンテナ数とDockerの実メモリ使用量で発進を制御し, 使用量が危険域なら最も
大きい実行を停止して再キューする. timeoutや異常終了はメモリ上限を上げて再試行し,
基準との恒久的な判定差は再試行せずに記録する. 期限以降は新規発進をやめ, 実行中を
見届けて report.md を書く. 全構成が解決した場合は期限を待たずに終了する.
"""
import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CASES_ALL = [f"{i:02d}" for i in range(1, 69)]
# 試行回数ごとのコンテナメモリ上限. 再試行のたびに上げる.
CAPS = ["1536m", "2560m", "3584m", "3584m", "3584m"]
MAX_ATTEMPTS = 5          # timeout/異常終了の再試行上限
WALL_LIMIT = 1800         # 1構成の総経過時間の上限(秒). ハング防止用で評価の--timeoutとは別
LAUNCH_PAUSE_MIB = 5400   # evコンテナ合計の実使用量がこれを超えると新規発進を保留
KILL_MIB = 6650           # 超が3回続くと最大の実行を停止して再キュー
HOST_FREE_MIN = 12        # ホスト空き%がこれ未満なら新規発進を保留
KILLS_BACKOFF = {4: 3, 8: 2}  # 累積kill回数で並列度を落とす

UNIT = {"B": 1, "KIB": 1024, "MIB": 1024**2, "GIB": 1024**3, "TIB": 1024**4}


def parse_mem(text):
    m = re.fullmatch(r"([\d.]+)\s*(KiB|MiB|GiB|TiB|B)", text.strip())
    return float(m.group(1)) * UNIT[m.group(2).upper()] if m else 0.0


def docker_mem():
    """docker statsから (ev合計MiB, 全コンテナ合計MiB, ev個別{名: bytes}) を取る."""
    try:
        r = subprocess.run(["docker", "stats", "--no-stream", "--format",
                            "{{.Name}}\t{{.MemUsage}}"],
                           capture_output=True, text=True, timeout=60)
    except (subprocess.TimeoutExpired, OSError):
        return None, None, {}
    ev, total, per = 0.0, 0.0, {}
    for line in r.stdout.splitlines():
        if "\t" not in line:
            continue
        name, usage = line.split("\t", 1)
        used = parse_mem(usage.split("/")[0])
        total += used
        if name.startswith("ev26-"):
            ev += used
            per[name] = used
    return ev / 2**20, total / 2**20, per


def host_free_pct():
    try:
        r = subprocess.run(["memory_pressure", "-Q"], capture_output=True, text=True, timeout=20)
    except (subprocess.TimeoutExpired, OSError):
        return 100
    m = re.search(r"free percentage: (\d+)%", r.stdout)
    return int(m.group(1)) if m else 100


def log(msg, logf):
    line = f"[{datetime.now():%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    logf.write(line + "\n")
    logf.flush()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", nargs="*", default=CASES_ALL)
    ap.add_argument("--maxpar", type=int, default=6)
    ap.add_argument("--deadline", default="2026-11-27 08:00")
    ap.add_argument("--out", default="overnight-20261126")
    args = ap.parse_args()

    out = REPO / "outputs/rust" / args.out
    logs = out / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    logf = (out / "run.log").open("a")
    deadline = time.mktime(datetime.strptime(args.deadline, "%Y-%m-%d %H:%M").timetuple())

    queue = list(args.cases)
    attempts = {c: 0 for c in queue}
    running = {}   # name -> dict(case, attempt, proc, logf_handle, logpath, start)
    final = {}     # case -> {result, status, attempts, dir}
    maxpar = args.maxpar
    kills = 0
    over_budget = 0
    last_mem = time.monotonic() - 60
    ev_mib = total_mib = None
    ev_per = {}
    free = 100
    stopped = False

    def on_term(signum, frame):
        nonlocal stopped
        stopped = True

    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)

    def launch(case):
        nonlocal attempts
        n = attempts[case] + 1
        attempts[case] = n
        name = f"ev26-{case}-a{n}"
        logpath = logs / f"{case}-a{n}.log"
        cmd = ["docker", "compose", "-f", "compose.yaml", "-f", "compose.overnight.yaml",
               "run", "--rm", "-T", "--no-deps", "--name", name,
               "dev", "python3", "experiments/evaluate.py", "fixed", case]
        fh = open(logpath, "w")
        env = dict(os.environ, EV_MEMORY_LIMIT=CAPS[min(n - 1, len(CAPS) - 1)])
        proc = subprocess.Popen(cmd, cwd=REPO, stdout=fh, stderr=subprocess.STDOUT, env=env)
        running[name] = {"case": case, "attempt": n, "proc": proc,
                         "fh": fh, "logpath": logpath, "start": time.monotonic()}
        log(f"開始 {case} 試行{n} name={name} cap={CAPS[min(n-1,len(CAPS)-1)]} "
            f"並行{len(running)}/{maxpar} ev={ev_mib if ev_mib is not None else '?'}MiB", logf)

    def classify(case, name):
        """完了した試行を判定して final/queue に反映する."""
        r = running.pop(name)
        r["fh"].close()
        rc = r["proc"].returncode
        txt = ""
        try:
            txt = r["logpath"].read_text(errors="replace")
        except OSError:
            pass
        m = re.search(r"出力先: (\S+)", txt)
        evaldir = m.group(1) if m else ""
        status, matches = None, None
        if m:
            summary = REPO / evaldir / "summary.json"
            if summary.is_file():
                row = json.loads(summary.read_text()).get(case, {})
                status, matches = row.get("status"), row.get("matches_baseline")
        n = r["attempt"]
        if matches is True:
            final[case] = {"result": "PASS", "status": status, "attempts": n, "dir": evaldir}
            log(f"合格 {case} (試行{n}, status={status})", logf)
        elif status and "timeout" in str(status):
            disposition = "再キュー" if n < MAX_ATTEMPTS else "再試行上限"
            if n < MAX_ATTEMPTS:
                queue.append(case)
            else:
                final[case] = {"result": "TIMEOUT-EXHAUSTED", "status": status,
                               "attempts": n, "dir": evaldir}
            log(f"NuSMV timeout {case} 試行{n} → {disposition}", logf)
        elif matches is False:
            # completed系のstatusで基準と判定差 → 決定的な差として記録し再試行しない
            final[case] = {"result": "MISMATCH", "status": status, "attempts": n, "dir": evaldir}
            log(f"判定差(恒久) {case} status={status} → 記録. ログ: {r['logpath']}", logf)
        else:
            build_fail = bool(re.search(r"error\[E\d+\]|could not compile", txt))
            if build_fail:
                final[case] = {"result": "BUILDFAIL", "status": None, "attempts": n, "dir": evaldir}
                log(f"ビルド失敗 {case} rc={rc} → 再試行せず記録. ログ: {r['logpath']}", logf)
            elif n < MAX_ATTEMPTS:
                queue.append(case)
                log(f"異常終了 {case} 試行{n} rc={rc} summaryなし → 再キュー", logf)
            else:
                final[case] = {"result": "NO-SUMMARY-EXHAUSTED", "status": None,
                               "attempts": n, "dir": evaldir}
                log(f"異常終了 {case} rc={rc} 試行上限到達 → 記録", logf)

    log(f"=== オーバーナイト評価開始 構成{len(queue)}件 並列{maxpar} 期限 {args.deadline} ===", logf)
    while True:
        if stopped:
            for name in list(running):
                subprocess.run(["docker", "kill", name], capture_output=True)
            break
        now = time.monotonic()
        deadline_passed = time.time() >= deadline
        # 完了の回収
        for name in [k for k, v in running.items() if v["proc"].poll() is not None]:
            classify(running[name]["case"], name)
        # ハングした実行の強制停止(壁時計)
        for name, r in list(running.items()):
            if now - r["start"] > WALL_LIMIT:
                subprocess.run(["docker", "kill", name], capture_output=True)
                if r["proc"].poll() is None:
                    try:
                        r["proc"].wait(timeout=60)
                    except subprocess.TimeoutExpired:
                        running.pop(name)["fh"].close()
                        final[r["case"]] = {"result": "WALL-EXHAUSTED", "status": None,
                                            "attempts": r["attempt"], "dir": ""}
                else:
                    classify(r["case"], name)
        # メモリ計測(15秒ごと)
        if now - last_mem > 15:
            last_mem = now
            ev_mib, total_mib, ev_per = docker_mem()
            free = host_free_pct()
            if ev_mib is not None and ev_mib > KILL_MIB:
                over_budget += 1
            else:
                over_budget = 0
            if over_budget >= 3 and running:
                victim = max((n for n in running), key=lambda n: ev_per.get(n, 0))
                kills += 1
                over_budget = 0
                log(f"メモリ危険域 ev={ev_mib:.0f}MiB → 最大実行を停止し再キュー name={victim} "
                    f"累積kill={kills}", logf)
                subprocess.run(["docker", "kill", victim], capture_output=True)
                newpar = max(v for k, v in KILLS_BACKOFF.items() if kills >= k) if any(
                    kills >= k for k in KILLS_BACKOFF) else maxpar
                if newpar != maxpar:
                    maxpar = newpar
                    log(f"並列度を {maxpar} に引き下げ", logf)
        # 発進制御
        paused = (ev_mib is not None and ev_mib > LAUNCH_PAUSE_MIB) or free < HOST_FREE_MIN
        while (not stopped and not deadline_passed and queue and len(running) < maxpar
               and not paused):
            launch(queue.pop(0))
        # ライブ状態
        (out / "status.json").write_text(json.dumps({
            "time": datetime.now().isoformat(timespec="seconds"),
            "passed": sum(1 for v in final.values() if v["result"] == "PASS"),
            "recorded": sum(1 for v in final.values() if v["result"] != "PASS"),
            "pending": len(queue), "running": sorted(
                r["case"] + f"@a{r['attempt']}" for r in running.values()),
            "maxpar": maxpar, "kills": kills,
            "ev_mib": ev_mib, "total_mib": total_mib, "host_free_pct": free,
            "deadline_passed": deadline_passed,
        }, ensure_ascii=False, indent=2) + "\n")
        if not queue and not running:
            break
        if deadline_passed and not running:
            for case in queue:
                final[case] = {"result": "NOT-RUN-DEADLINE", "status": None,
                               "attempts": attempts[case], "dir": ""}
            break
        time.sleep(10)

    # 最終レポート
    order = {c: i for i, c in enumerate(args.cases)}
    rows = sorted(final.items(), key=lambda kv: order.get(kv[0], 999))
    passed = sum(1 for _, v in rows if v["result"] == "PASS")
    md = [f"# 固定68構成 オーバーナイト評価 {datetime.now():%Y-%m-%d %H:%M}", "",
          f"- 対象リビジョン: {(subprocess.run(['git','rev-parse','--short','HEAD'], cwd=REPO, capture_output=True, text=True).stdout or '').strip()}",
          f"- 結果: 合格 {passed} / {len(rows)} (その他はMISMATCH・timeout上限・未実行)",
          f"- 累積kill: {kills} 最終並列度: {maxpar}", "",
          "| 構成 | 結果 | status | 試行 | 評価ディレクトリ |", "|---|---|---|---|---|"]
    for case, v in rows:
        md.append(f"| {case} | {v['result']} | {v['status']} | {v['attempts']} | {v['dir']} |")
    (out / "report.md").write_text("\n".join(md) + "\n")
    (out / "report.json").write_text(json.dumps(final, ensure_ascii=False, indent=2) + "\n")
    log(f"=== 終了 合格{passed}/{len(rows)} レポート: {out/'report.md'} ===", logf)
    return 0 if passed == len(args.cases) else 1


if __name__ == "__main__":
    sys.exit(main())
