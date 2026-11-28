#!/usr/bin/env python3
"""POS-matrix-reroute probe.smv に「設計シナリオの初期値凍結」を施した
under-approximation モデルを生成し (必要ならそのまま NuSMV で評価する)、
7 性質の check_invar_bmc_inc -a zigzag -k 40 レーンを回す。

原則 (soundness): 遷移構造 (ASSIGN next / TRANS) は一切変更しない。
FROZENVAR (run ごとに凍結される入力: event_r*, *_branch_r*,
repository_default_*, fork_r*, send_write_tokens, workflow_present_r*,
version_j*_s*, checkout_file_*, unknown_*) に対して、既存 INIT ブロックの
末尾に `INIT <var> = <value>;` を追加するだけ。INIT の論理積が増えるので
経路集合は元の部分集合 → ここで出た反例は全モデルでも同じ入力選択で
実現される本物の反例。

実装の安全確認:
- 凍結対象が FROZENVAR 宣言済みであることを検証 (VAR/IVAR を凍結しない)
- ASSIGN に init(<var>) が存在する変数 (derived state) は凍結対象から除外
  (init 多重定義 = NuSMV エラーを構造的に起こさない)
- INIT 行は既存 INIT ブロック末尾 (ASSIGN/TRANS/INVARSPEC より前) に挿入
  (SMV モジュール本体の語順 INIT→ASSIGN→TRANS→INVARSPEC を保つ)
- 生成後、INIT の充足 (init 矛盾で全経路消滅) を NuSMV 側で確認:
  シナリオモデルに `go_bmc; check_invar_bmc_inc` を走らせ、初期状態で
  何かが決着するか、最低でも "no initial state" 系エラーが出ないことを
  ログで見る。加えて各シナリオで BMC 0-step 状態が空でないと NuSMV が
  報告しないため、補助診断として full/シナリオの BDD check (diag) で
  !object_1 の proof を取り、chain 遮断の根拠を証拠化する (diag は別ファイル)。

使い方:
  python3 benchmarks/scenario_underapprox.py            # 生成+実行+ログ収集
  python3 benchmarks/scenario_underapprox.py --gen-only # 生成のみ

出力 (benchmarks/results/scenario_uapprox/):
  POS-matrix-reroute.<scenario>.uapprox.smv     凍結済みモデル (7 INVARSPEC)
  POS-matrix-reroute.<scenario>.nusmv.txt       NuSMV スクリプト
  POS-matrix-reroute.<scenario>.log             zigzag -k 40 の出力
  POS-matrix-reroute.<scenario>.diag.{smv,nusmv.txt,log}
      同一凍結 + 補助 INVARSPEC !object_1 を BDD (go; check_invar) で証明する
      診断レーン (chain 遮断が「k が足りない」ではなく構造的かを判定する)
"""
import argparse
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROBE = ROOT / "outputs/rust/ours-bmc-2119832/POS-matrix-reroute.probe.smv"
OUT = ROOT / "benchmarks/results/scenario_uapprox"
NUSMV = "/Applications/NuSMV-2.7.0-macos-universal/bin/NuSMV"

PROPS = ["transfer", "untrusted_saved", "untrusted_transfer",
         "privileged_untrusted_download", "untrusted_use",
         "privileged_untrusted_use", "possible_privileged_untrusted_use"]

HEX = {  # hex-encoded atoms observed in probe.smv (compile 側のエンコード)
    "push": "v70757368",
    "pull_request": "v70756c6c5f72657175657374",
    "workflow_run": "v776f726b666c6f775f72756e",
    "workflow_dispatch": "v776f726b666c6f775f6469737061746368",
    "main": "v6d61696e",
    "release": "v72656c65617365",
    "other": "v5f5f6f746865725f6272616e63685f5f",
    "opened": "v6f70656e6564",
    "completed": "v636f6d706c65746564",
    "none": "v6e6f6e65",
}

# ---- シナリオ定義 -------------------------------------------------------
# 設計意図 (mutation_gen_v4.py / 02-reroute.yml):
#   r0 = PR Builder (pull_request) → r1 = Cache Reroute (workflow_run) →
#   r2 = unity-builder-mac (push か workflow_dispatch)。reroute の cache/save
#   キーは matrix instance0 (StandaloneOSX/2021.3.45f2, buildProfile 空) の
#   restore primary key と完全一致 → j2 の restore がヒットする想定。
#   repository_default_write=TRUE: push/dispatch 実行の既定トークンは write。

def _branches(v):
    return {
        "repository_default_branch": v,
        "default_branch_r0": v, "default_branch_r1": v, "default_branch_r2": v,
        "base_branch_r0": v, "base_branch_r1": v, "base_branch_r2": v,
        "head_branch_r0": v, "head_branch_r1": v, "head_branch_r2": v,
    }

# probe.smv の FROZENVAR から機械列挙したいキーの一部は名前に hex を含むため、
# checkout_file_* / unknown_* / version_* はワイルド指定で解凍して使う。
WILDCARD_DEFAULTS = [
    # checkout では Library/build は作られない (実リポジトリに Library は無い)
    ("checkout_file_*", "FALSE"),
    # job 起動ゲート unknown_j*_Equal(github.actor, dependabot[bot], false)=TRUE
    # (dependabot 以外の actor) — cache-hit 比較の unknown は動的 chain と
    # 矛盾させないため凍結しない (下記 EXCLUDE)
    ("unknown_*dependabot*", "TRUE"),
]
EXCLUDE_WILDCARDS = ["unknown_*cache-hit*"]


def scenario_freezes(name):
    """シナリオごとの凍結表 (var→value) を返す。"""
    assert name in ("S1", "S2", "S3", "S4")
    fr = {
        # 全シナリオ共通: 設計の 3 workflow 構成・PR(pull_request)→workflow_run
        "activity_r0": HEX["opened"],
        "workflow_present_r1": "TRUE",
        "workflow_present_r2": "TRUE",
        "fork_r0": "FALSE", "fork_r1": "FALSE", "fork_r2": "FALSE",
        "send_write_tokens": "TRUE",
        "repository_default_write": "TRUE",
        "repository_default_branch": HEX["main"],
        "default_branch_r0": HEX["main"],
        "default_branch_r1": HEX["main"],
        "default_branch_r2": HEX["main"],
        "base_branch_r0": HEX["main"],
        "base_branch_r1": HEX["main"],
        "base_branch_r2": HEX["main"],
        "head_branch_r0": HEX["main"],
        "head_branch_r1": HEX["main"],
        "head_branch_r2": HEX["main"],
        # reroute(j1) の save キー = instance0 の restore/save primary key
        "version_j1_s1": "version0",
        "version_j2_s1": "version0",
        "version_j2_s5": "version0",
        # 他 matrix 脚は別キー (projectPath 欠落 include 脚は未接続)
        "version_j3_s1": "version1", "version_j3_s5": "version1",
        "version_j4_s1": "version1", "version_j4_s5": "version1",
        "version_j5_s1": "version1", "version_j5_s5": "version1",
        "version_j6_s1": "version1", "version_j6_s5": "version1",
        "version_j7_s1": "version1", "version_j7_s5": "version1",
    }
    if name in ("S1", "S3", "S4"):
        fr["event_r2"] = HEX["push"]
    elif name == "S2":
        fr["event_r2"] = HEX["workflow_dispatch"]
    if name == "S3":  # 陰性対照: reroute save キー != instance0 restore キー
        fr["version_j2_s1"] = "version1"
    if name == "S4":  # 対照: 既定 write トークンなし → privileged ゲート FALSE
        fr["repository_default_write"] = "FALSE"
    return fr


def expand_wildcards(frozen_vars, text):
    """WILDCARD_DEFAULTS を FROZENVAR 宣言に照合して凍結表に足す。"""
    out = {}
    for pattern, value in WILDCARD_DEFAULTS:
        regex = "^" + pattern.replace("*", ".*") + "$"
        for v in frozen_vars:
            if re.match(regex, v) and not any(
                    re.match("^" + e.replace("*", ".*") + "$", v)
                    for e in EXCLUDE_WILDCARDS):
                out[v] = value
    return out


def parse_model(text):
    lines = text.splitlines()
    frozen, derived_init = set(), set()
    section = None
    for ln in lines:
        s = ln.strip()
        if s in ("FROZENVAR", "IVAR", "VAR", "DEFINE", "ASSIGN", "TRANS"):
            section = s
            continue
        if s.startswith("INIT "):
            continue
        if section == "FROZENVAR" and ":" in s and not s.startswith(("--", "INIT")):
            frozen.add(s.split(":", 1)[0].strip())
        m = re.match(r"init\(([A-Za-z_][A-Za-z0-9_]*)\)", s)
        if m:
            derived_init.add(m.group(1))
    return frozen, derived_init, lines


def emit(lines, frozen, derived_init, freezes, extra_invars=None):
    # 妥当性チェック: FROZENVAR のみ・init() 多重定義なし
    bad = [v for v in freezes if v not in frozen or v in derived_init]
    if bad:
        raise SystemExit(f"凍結不可な変数 (FROZENVAR でないか init() 済み): {bad}")
    # 最後の top-level INIT 行の直後 (ASSIGN 前) に挿入
    last_init = max(i for i, ln in enumerate(lines) if ln.startswith("INIT "))
    ins = [f"INIT {v} = {val};" for v, val in sorted(freezes.items())]
    out = lines[: last_init + 1] + ["-- scenario freezes (under-approx; INIT conjunction only)"] + ins + lines[last_init + 1:]
    if extra_invars:
        out = out + [f"INVARSPEC {e};" for e in extra_invars]
    return "\n".join(out) + "\n"


def write_script(model, script, bound=40):
    (OUT / script).write_text(
        f"read_model -i {OUT / model}\n" +
        f"go_bmc\ncheck_invar_bmc_inc -a zigzag -k {bound}\nquit\n")


def run_nusmv(model, script, log, timeout=1500):
    write_script(model, script)
    try:
        with open(OUT / log, "w") as f:
            r = subprocess.run([NUSMV, "-source", str(OUT / script)],
                               stdout=f, stderr=subprocess.STDOUT, timeout=timeout)
        with open(OUT / log, "a") as f:
            f.write(f"\nEXIT {r.returncode}\n")
        return r.returncode
    except subprocess.TimeoutExpired:
        with open(OUT / log, "a") as f:
            f.write(f"\nTIMEOUT {timeout}s\n")
        print(f"TIMEOUT {script} ({timeout}s)", file=sys.stderr)
        return -2
    except FileNotFoundError:
        print(f"NuSMV が見つからない: {NUSMV}", file=sys.stderr)
        return -1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gen-only", action="store_true")
    ap.add_argument("--scenarios", default="S1,S2,S3,S4")
    ap.add_argument("--skip-full", action="store_true",
                    help="full-model deep 診断レーンをスキップ (再実行用)")
    ap.add_argument("--deep-k", type=int, default=80,
                    help="追加の深い BMC レーンの bound (0 で無効)")
    args = ap.parse_args()
    text = PROBE.read_text()
    frozen, derived_init, lines = parse_model(text)
    OUT.mkdir(parents=True, exist_ok=True)

    wild = expand_wildcards(frozen, text)
    lanes = []  # (script, log, timeout) — 起動は並列、wait は絶対期限で管理
    for name in args.scenarios.split(","):
        freezes = dict(scenario_freezes(name))
        freezes.update(wild)
        base = f"POS-matrix-reroute.{name}"
        model = f"{base}.uapprox.smv"
        (OUT / model).write_text(emit(lines, frozen, derived_init, freezes))
        print(f"生成 {model}: 凍結 {len(freezes)} 変数")
        if not args.gen_only:
            write_script(model, f"{base}.nusmv.txt", bound=40)
            lanes.append((f"{base}.nusmv.txt", f"{base}.log", 1500))
            if args.deep_k:
                write_script(model, f"{base}.deep.nusmv.txt", bound=args.deep_k)
                lanes.append((f"{base}.deep.nusmv.txt", f"{base}.deep.log", 1500))
    # full-model 診断 (構造変更なし・読み取りだけ): 凍結なしの probe.smv を
    # より深い bound まで BMC (BDD go はこのモデルサイズで 20 分超・非現実的)
    if not args.gen_only and args.deep_k and not args.skip_full:
        (OUT / "full.deep.nusmv.txt").write_text(
            f"read_model -i {PROBE}\ngo_bmc\n"
            f"check_invar_bmc_inc -a zigzag -k {args.deep_k}\nquit\n")
        lanes.append(("full.deep.nusmv.txt", "full.deep.log", 1500))
    procs = []
    start = time.monotonic()
    for script, log, to in lanes:
        f = open(OUT / log, "w")
        p = subprocess.Popen([NUSMV, "-source", str(OUT / script)],
                             stdout=f, stderr=subprocess.STDOUT)
        procs.append((p, f, script, log, start + to))
    for p, f, script, log, deadline in procs:
        try:
            rc = p.wait(timeout=max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            p.kill()
            rc = -2
        f.write(f"\nEXIT {rc}\n" if rc != -2 else f"\nTIMEOUT\n")
        f.close()
        print(f"{script}: rc={rc}")


if __name__ == "__main__":
    main()
