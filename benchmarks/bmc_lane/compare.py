#!/usr/bin/env python3
"""旧(baseline)→新(ours-bmc-2119832/*.probe.log)の BMC 判定比較表を出す.

使い方: python3 compare.py  (パスはスクリプト位置からリポジトリルートを解決)
旧ログのパス表 OLD_LOGS と baseline-old.jsonl はこのディレクトリに同梱。
"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from collect import collect, PROPS

OLD_LOGS = {
    "BASE-publish-alone": "outputs/rust/mut-bmc-head/BASE-publish-alone.probe.log",
    "NEG-reroute-keymismatch": "outputs/rust/mut-bmc-head/NEG-reroute-keymismatch.probe.log",
    "NEG-scope-pr-direct": "outputs/rust/mut-bmc-head/NEG-scope-pr-direct.probe.log",
    "NEG-trusted-source": "outputs/rust/mut-bmc-head/NEG-trusted-source.probe.log",
    "POS-reroute-unity": "outputs/rust/mut-bmc-head/POS-reroute-unity.probe.log",
    "oss-analytics-agent": "outputs/rust/oss-bmc/oss-analytics-agent.probe.log",
    "oss-analytics-agent-full": "outputs/rust/unity-bmc/oss-analytics-agent-full.probe.log",
    "oss-unity-mac": "outputs/rust/unity-bmc/oss-unity-mac.probe.log",
    "oss-unity-windows": "outputs/rust/unity-bmc/oss-unity-windows.probe.log",
    "POS-matrix-reroute": "tmp-v4/POS-matrix-reroute.probe.log",
    "BASE-unity-mac": "tmp-v4/BASE-unity-mac.probe.log",
    # NEG-matrix-keymismatch: 旧 BMC 非実施 (mutation-bmc-v4.md §2)
}
# 旧 probe が INVARSPEC 3 本のみで走らせた構成 (残 4 性質は not-run 扱い)
V4_ONLY3 = {"POS-matrix-reroute", "BASE-unity-mac"}
SUMMARY_MD = {  # benchmarks/results/summary.md 記載 (8321fa5 世代)
    "NEG-reroute-keymismatch": "到達3・不達証明2",
    "NEG-scope-pr-direct": "到達2・不達証明2",
    "NEG-trusted-source": "到達1・不達証明2",
    "POS-reroute-unity": "到達3・不達証明2",
    "oss-analytics-agent-full": "到達2・不達証明2",
    "oss-unity-mac": "到達0・不達証明5",
    "oss-unity-windows": "到達0・不達証明5",
}
ROOT = Path(__file__).resolve().parents[2]
NEW = ROOT / "outputs/rust/ours-bmc-2119832"


def fmt(v):
    s = v["verdict"]
    if s == "reachable" and v.get("k") is not None:
        s += f"(k={v['k']})"
    return {"reachable": "到達", "proven-unreachable": "不達証明",
            "undecided": "未決"}.get(s.split("(")[0], s) + (
            f"(k={v['k']})" if s.startswith("到達") else "")


def main():
    lines = []
    changes = []
    for cfg, oldpath in OLD_LOGS.items():
        newlog = NEW / f"{cfg}.probe.log"
        old = collect(ROOT / oldpath)
        rows = []
        if newlog.is_file():
            new = collect(newlog)
        else:
            new = None
        for p in PROPS:
            ov = old["props"][p]["verdict"]
            if ov == "undecided" and cfg in V4_ONLY3 and p not in (
                    "transfer", "untrusted_saved", "untrusted_transfer"):
                ov = "not-run"
            ok = old["props"][p].get("k")
            if new:
                nv, nk = new["props"][p]["verdict"], new["props"][p].get("k")
            else:
                nv, nk = "pending", None
            mark = " ←変更" if (nv != ov and ov != "not-run") else ""
            if mark:
                changes.append(f"{cfg}/{p}: {ov}(k={ok}) → {nv}(k={nk})")
            rows.append(f"| {p} | {ov}" + (f"(k={ok})" if ov == 'reachable' and ok is not None else "") +
                        f" | {nv}" + (f"(k={nk})" if nv == 'reachable' and nk is not None else "") +
                        f" |{mark}")
        hdr = f"\n## {cfg}"
        if new:
            hdr += (f"  exit={new['exit']} maxk={new['max_bound_reached']}"
                    f" 警告={new['warning_lines']} {new['warning_vars'] or ''}")
        else:
            hdr += "  (新: 未実行)"
        if cfg in SUMMARY_MD:
            hdr += f"  [summary.md: {SUMMARY_MD[cfg]}]"
        lines.append(hdr)
        lines.append("| 性質 | 旧 | 新 | |")
        lines.append("|---|---|---|---|")
        lines.extend(rows)
        if new:
            n_reach = sum(1 for p in PROPS if new["props"][p]["verdict"] == "reachable")
            n_prov = sum(1 for p in PROPS if new["props"][p]["verdict"] == "proven-unreachable")
            lines.append(f"新カウント: 到達{n_reach}・不達証明{n_prov}")
    print("\n".join(lines))
    print("\n## 変更一覧")
    print("\n".join(f"- {c}" for c in changes) if changes else "- なし(全構成・全性質 不変)")


if __name__ == "__main__":
    main()
