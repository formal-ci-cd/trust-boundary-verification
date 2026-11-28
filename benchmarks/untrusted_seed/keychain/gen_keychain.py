#!/usr/bin/env python3
"""PR あり設定の untrusted latch へ強化帰納不変条件（key 鎖）を生成する。

使い方: python3 gen_keychain.py
  → <id>.keychain.smv と <id>.keychain.nusmv.txt を本ディレクトリに書く。
    （判定ログは outputs/rust/keychain/ に run.sh が tee する）

不変条件の形（構成ごとの aux は CONFIG に列挙、全て否定形の変数）:
  kc_aux := kc1 & ... & kcN                     -- DEFINE で展開
  INVARSPEC kc_aux;                             -- 補助鎖自身の閉包（診断）
  INVARSPEC kc_aux & !l1 & ... ;                -- 強化不変条件（本証明）
  INVARSPEC kc_aux -> (!l1 & ...);              -- 仕様形の含意（従属、参考）
単独では帰納的でない aux（例: object_1_untrusted）は前段（file_j8_untrusted
の FALSE、restore 腕の右辺 object_1_untrusted 経由）に依存するため、必ず
束（kc_aux）として与える。依存の根拠は README.md の鎖図。
"""
import sys

NUSMV = "/Applications/NuSMV-2.7.0-macos-universal/bin/NuSMV"

CONFIG = {
    # PR 由来の保存が restore 鍵鎖に到達しない側: event_r4 の域が {push} のみで
    # j8/j9/j10 の PR ゲートは定数 FALSE。restore 腕右辺 object_1_untrusted が
    # 鍵の連結点。j7 の possible 腕は file_j7_shared（自己参照のみ）で止まる。
    "oss-analytics-agent-full": {
        "model": "/Users/bob/Documents/GitHub/trust-boundary-verification/outputs/rust/ours-bmc-2119832/oss-analytics-agent-full.probe.smv",
        "latches": [
            "untrusted_transfer",
            "privileged_untrusted_download",
            "possible_privileged_untrusted_use",
        ],
        "aux": [
            "file_j8_v2f776f726b73706163652f64697374_untrusted",
            "object_1_untrusted",
            "file_j9_v2f776f726b73706163652f64697374_untrusted",
            "file_j10_v2f776f726b73706163652f64697374_untrusted",
            "file_j7_v2f72756e6e65722d686f6d652f2e6f6c6c616d612f6d6f64656c73_shared",
        ],
    },
    # 行列キャッシュ復元が privileged job の taint ファイルへ接続されない側:
    # possible 腕は file_jN_*_untrusted & file_jN_*_shared を要求するが、
    # 該当 job（j2..j7 build+Library、j8/j9 build）の shared の TRUE 源は
    # 同一 job 内（build↔Library）の opaque 自己参照のみ。PR 影響で untrusted
    # 自体は立ちうるが shared と組にならないため latch が成立しない。
    "NEG-matrix-keymismatch": {
        "model": "/Users/bob/Documents/GitHub/trust-boundary-verification/outputs/rust/ours-bmc-2119832/NEG-matrix-keymismatch.probe.smv",
        "latches": [
            "possible_privileged_untrusted_use",
        ],
        "aux": [
            "file_j2_v2f776f726b73706163652f6275696c64_shared",
            "file_j2_v2f776f726b73706163652f746573742d70726f6a6563742f4c696272617279_shared",
            "file_j3_v2f776f726b73706163652f6275696c64_shared",
            "file_j3_v2f776f726b73706163652f746573742d70726f6a6563742f4c696272617279_shared",
            "file_j4_v2f776f726b73706163652f6275696c64_shared",
            "file_j4_v2f776f726b73706163652f746573742d70726f6a6563742f4c696272617279_shared",
            "file_j5_v2f776f726b73706163652f6275696c64_shared",
            "file_j5_v2f776f726b73706163652f746573742d70726f6a6563742f4c696272617279_shared",
            "file_j6_v2f776f726b73706163652f6275696c64_shared",
            "file_j6_v2f776f726b73706163652f746573742d70726f6a6563742f4c696272617279_shared",
            "file_j7_v2f776f726b73706163652f6275696c64_shared",
            "file_j7_v2f776f726b73706163652f746573742d70726f6a6563742f4c696272617279_shared",
            "file_j8_v2f776f726b73706163652f6275696c64_shared",
            "file_j9_v2f776f726b73706163652f6275696c64_shared",
        ],
    },
    # POS-matrix-reroute download: reroute job の cache save 守護
    # `scope != default_branch` が event_r1=workflow_run + INIT 相等で定数 FALSE。
    # TRUE 源 4 本すべて object_1 か定数 FALSE ゲート経由 → 3 条束で閉じる。
    "POS-matrix-reroute-dl": {
        "model": "/Users/bob/Documents/GitHub/trust-boundary-verification/outputs/rust/ours-bmc-2119832/POS-matrix-reroute.probe.smv",
        "latches": ["privileged_untrusted_download"],
        "aux": ["object_1", "object_1_untrusted"],
        "eq": ["base_branch_r1 = default_branch_r1"],
    },
    # POS-matrix-reroute possible: opaque 旗積の TRUE 源を instance-2 全域で閉じる。
    # 束はRegex で機械導出（file/object/member の untrusted 全部 + r1 branch 相等）。
    # member 旗を載せないと restore 腕の書き込み先が仮題で自由に TRUE になる。
    "POS-matrix-reroute": {
        "model": "/Users/bob/Documents/GitHub/trust-boundary-verification/outputs/rust/ours-bmc-2119832/POS-matrix-reroute.probe.smv",
        "latches": [
            "privileged_untrusted_download",
            "possible_privileged_untrusted_use",
        ],
        "aux": [],
        "aux_regex": [
            r"file_j[2-9]\w*?_untrusted",
            r"object_\d+_untrusted",
            r"object_(?!0_)\d+_member\w*_untrusted",
        ],
        "aux_exclude": ["object_0_untrusted"],
        "eq": ["base_branch_r1 = default_branch_r1"],
    },
    # 2026-11-28 深夜: cache-mode: write bypass 入り再生成 corpus
    # （outputs/rust/ours-bmc-v4bypass、A2 裁定対応）の NEG 側 latch 証明。
    # download は素朴 INVARSPEC !privileged_untrusted_download 単独で k=1 に閉じた
    # （候補フィルタ 0 本の実測、ログ /tmp ではなく本節末尾参照）。possible は
    # 単独 k≤40 未決のままなので aux 束で閉じる。束は POS 型（file_j[2-9] 系 +
    # object_*_untrusted + member 旗）だが、bypass で TRUE になりうる
    #   object_1*（reroute の cache save 対象）と object_0*（PR artifact 脚）は
    # 入れない（file_j1_* は regex の j[2-9] で自然に除外）。
    "NEG-matrix-keymismatch-v4b": {
        "model": "/Users/bob/Documents/GitHub/trust-boundary-verification/outputs/rust/ours-bmc-v4bypass/NEG-matrix-keymismatch.probe.smv",
        "latches": [
            "privileged_untrusted_download",
            "possible_privileged_untrusted_use",
        ],
        "aux_regex": [
            r"file_j[2-9]\w*?_untrusted",
            r"object_\d+_untrusted",
            r"object_(?!0_|1_)\d+_member\w*_untrusted",
        ],
        "aux_exclude": ["object_0_untrusted", "object_1_untrusted"],
    },
}


def gen(cid, cfg):
    src = open(cfg["model"], errors="replace").read()
    lines = [l for l in src.splitlines()
             if not l.startswith("INVARSPEC") and not l.startswith("CTLSPEC")]
    text = "\n".join(lines) + "\n"
    import re
    aux_neg = list(cfg.get("aux", []))
    for pat in cfg.get("aux_regex", []):
        aux_neg += sorted(set(re.findall(pat, text)))
    for x in cfg.get("aux_exclude", []):
        if x in aux_neg:
            aux_neg.remove(x)
    eqs = cfg.get("eq", [])
    # aux/latch の実在確認（存在しない名前で NuSMV が落ちる前に ici で弾く）
    for v in aux_neg + cfg["latches"]:
        if f" {v} " not in text and f"({v})" not in text and f" {v}:" not in text:
            sys.exit(f"{cid}: variable {v} not found in model")
    out = []
    out.append("-- keychain strengthening invariant for " + cid)
    out.append("-- generated by gen_keychain.py; aux are all negated-form conjuncts")
    out.append("DEFINE")
    for i, v in enumerate(aux_neg, 1):
        out.append(f"  kc{i} := !{v};")
    n = len(aux_neg)
    for j, e in enumerate(eqs, 1):
        out.append(f"  kce{j} := ({e});")
    terms = [f"kc{i}" for i in range(1, n + 1)] + [f"kce{j}" for j in range(1, len(eqs) + 1)]
    # aux 無し（素朴 INVARSPEC だけで閉じるか試す構成）は kc_aux := TRUE
    conj = " & ".join(terms) if terms else "TRUE"
    out.append("  kc_aux := " + conj + ";")
    latch_conj = " & ".join(f"!{l}" for l in cfg["latches"])
    out.append(f"INVARSPEC kc_aux;")
    out.append(f"INVARSPEC kc_aux & {latch_conj};")
    out.append(f"INVARSPEC kc_aux -> ({latch_conj});")
    with open(f"{cid}.keychain.smv", "w") as f:
        f.write("\n".join(lines) + "\n")
        f.write("\n".join(out[2:]) + "\n")
    smv_path = f"/Users/bob/Documents/GitHub/trust-boundary-verification/benchmarks/untrusted_seed/keychain/{cid}.keychain.smv"
    with open(f"{cid}.keychain.nusmv.txt", "w") as f:
        f.write(f"read_model -i {smv_path}\ngo_bmc\nbmc_pick_state -r\ncheck_invar_bmc_inc -a zigzag -k 5\nquit\n")
    print(f"WROTE {cid}.keychain.smv ({n} aux, {len(eqs)} eq, {len(cfg['latches'])} latches)")


if __name__ == "__main__":
    for cid, cfg in CONFIG.items():
        gen(cid, cfg)
