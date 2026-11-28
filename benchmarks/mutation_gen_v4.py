#!/usr/bin/env python3
"""実在 unity-builder-mac を無変異のまま本体に据えた変異コーパス v4 を生成する.

v3 (benchmarks/mutation_gen.py) は consumer 側の cache key/path を静的化して
matrix 解決の未移植域を回避していた再現だった. v4 の狙いは回避しないこと:
consumer (unity-builder-mac) はバイト単位で実ファイルのまま置き, reroute 側
(actions/download-artifact → actions/cache/save) だけを実 matrix key 空間の
実値へ接合する. キーは本スクリプトが YAML から解決規則どおり計算する:

- matrix 展開: axes の直積 + include 行 (既存 combination を共有キーで満たす
  ものはマージ, そうでないものは新規 combination として追加)
- `${{ matrix.X }}` の描画: 宣言済み scalar は値, object 派生のない欠損は空
  (GitHub の描画と一致, docs/verification-scope.md 項目 7)
- 壊れ include 行 (projectPath 欠落) は path が `/Library` となり workspace
  外 → workspace-path 診断で追跡語彙に接続しない. この instance の key は
  reroute の接続先に使わない.

出力: benchmarks/corpus-mut-v4/<case>/.github/workflows/*.yml
      benchmarks/results/mutation_labels_v4.tsv (v3 行には触れない)
"""
import shutil
from itertools import product
from pathlib import Path

from mutation_gen import PR_BUILDER, REROUTE  # v3 と同一の Cacheract 骨格を再利用

ROOT = Path(__file__).resolve().parent.parent
MAC = ROOT / "benchmarks/corpus/oss-unity-mac/.github/workflows/unity-builder-mac.yml"
OUT = ROOT / "benchmarks/corpus-mut-v4"

# A2 裁定 (2026-11-28): workflow_run 起動は low-trust で、既定では default branch
# scope の cache 書き込みが read-only ゲート（src/compiler.rs:2235-2256）に不発する。
# cache 脚を生かす公式手段は bypass 宣言 `cache-mode: write` で、解析は job レベル
# 優先 → workflow レベルのフォールバック（src/parser.rs:774 `job.get("cache-mode")
# .or(raw.get("cache-mode"))`、値検査 :832-841）。よって位置は workflow レベル
# （`jobs:` と同-indent のトップレベル key）。v3 テンプレート（mutation_gen.py）は
# 凍結なので、v4 側で注入した副本を作る（corpus-mut の YAML は再生成しない）。
REROUTE_BYPASS = REROUTE.replace("\njobs:", "\ncache-mode: write\njobs:", 1)
assert REROUTE_BYPASS != REROUTE, "cache-mode: write 注入に失敗"


def _scalar(text):
    """YAML の 1 スカラーを素の値へ (コメント除去・quoting 剥がし・trim)."""
    text = text.strip()
    if text.startswith(("'", '"')):
        quote = text[0]
        end = text.rfind(quote)
        return text[1:end]
    if " #" in text:
        text = text.split(" #", 1)[0]
    return text.strip()


def expand_matrix(mac_text):
    """strategy.matrix を GitHub の include 規則で実 combination 列へ展開する.

    この corpus ファイルの構造 (axes はスカラー list, include は dict list) に
    限定した行パーサ. 期待する骨格から外れていれば例外で失敗する.
    """
    lines = mac_text.splitlines()
    axes = {}
    includes = []
    section = None  # None | "matrix" | "include"
    current_axis = None
    current_include = None
    for raw in lines:
        if not raw.strip() or raw.strip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip())
        stripped = raw.strip()
        if indent == 4 and stripped == "strategy:":
            continue
        if indent == 6 and stripped == "matrix:":
            section = "matrix"
            continue
        if section in ("matrix", "include") and indent < 8:
            section = None  # matrix/include を囲む兄弟セクション (例: steps:) で終了
            continue
        if section == "matrix" and indent == 8:
            if stripped == "include:":
                section = "include"
                continue
            if stripped.endswith(":"):
                current_axis = stripped[:-1]
                axes[current_axis] = []
                continue
        if section == "matrix" and indent == 10 and current_axis:
            axes[current_axis].append(_scalar(stripped.lstrip("- ")))
            continue
        if section == "include" and indent >= 10:
            if stripped.startswith("- "):
                current_include = {}
                includes.append(current_include)
                stripped = stripped[2:]
            if current_include is None:
                raise AssertionError("include 行の形が想定外")
            key, _, value = stripped.partition(":")
            current_include[key.strip()] = _scalar(value)
            continue
    require_matrix_shape(axes, includes)
    combos = []
    for values in product(*[axes[axis] for axis in ("projectPath", "unityVersion", "targetPlatform")]):
        combos.append(dict(zip(("projectPath", "unityVersion", "targetPlatform"), values)))
    base_count = len(combos)
    for inc in includes:
        # マージ判定は元の axes combination に対して行う (include 追加分は照合対象に
        # 含めない)。一致なしの include は新規 combination として追加。
        match = [c for c in combos[:base_count]
                 if all(c.get(k) == v for k, v in inc.items() if k in c)]
        if match:
            for c in match:
                c.update(inc)
        else:
            combos.append(dict(inc))
    return combos


def require_matrix_shape(axes, includes):
    got = {axis: len(values) for axis, values in axes.items()}
    assert got == {"projectPath": 1, "unityVersion": 3, "targetPlatform": 2}, got
    assert len(includes) == 2 and all("projectPath" not in inc for inc in includes), includes


def render(template, combo):
    """`${{ matrix.X }}` を宣言済み値または空へ描画 (欠損 scalar → 空)."""
    import re

    def sub(match):
        expr = match.group(1).strip()
        assert expr.startswith("matrix."), expr
        return combo.get(expr[len("matrix."):], "")

    return re.sub(r"\$\{\{\s*([^}]*?)\s*\}\}", sub, template)


def restore_contract(mac_text, combos):
    """restore step の key/path テンプレートを解決し instance 契約を返す.

    返り値: [(key, path, wired)]。wired=False は解決後 path が workspace/temp/
    home 外 (壊れ include 行の `/Library`) で追跡語彙に接続しないこと。
    """
    key_line = next(line for line in mac_text.splitlines()
                    if line.strip().startswith("key: Library-v2-"))
    path_line = next(line for line in mac_text.splitlines()
                     if line.strip().startswith("path: ${{ matrix.projectPath }}"))
    key_tpl = key_line.split("key:", 1)[1].strip()
    path_tpl = path_line.split("path:", 1)[1].strip()
    out = []
    for combo in combos:
        key = render(key_tpl, combo)
        path = render(path_tpl, combo)
        wired = not path.startswith("/") and path == "test-project/Library"
        out.append((key, path, wired))
    return out


def write_case(cid, desc, expected, files):
    d = OUT / cid / ".github" / "workflows"
    d.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (d / name).write_text(content)
    return (cid, desc, expected)


def main():
    mac_text = MAC.read_text()
    combos = expand_matrix(mac_text)
    contract = restore_contract(mac_text, combos)
    wired = [(key, path) for key, path, ok in contract if ok]
    broken = [(key, path) for key, path, ok in contract if not ok]
    assert len(contract) == 8 and len(wired) == 6 and len(broken) == 2
    assert len({key for key, _ in wired}) == 6, "wired instance の key が重複"

    # reroute の接合先: 完全バインド (projectPath あり) の 1 番目 instance。
    key, path = wired[0]
    # NEG: 保存キーを 1 文字ずらす (Library-v2 → Library-v3)。
    key_neg = key.replace("Library-v2-", "Library-v3-", 1)
    assert key_neg != key and len(key_neg) == len(key)

    if OUT.is_dir():
        shutil.rmtree(OUT)

    rows = [
        write_case(
            "BASE-unity-mac",
            "実 unity-builder-mac の無変異コピー (matrix 1x3x2 + projectPath 欠落 include 2 = 8 instance; "
            "壊れ include 2 は workspace-path で非接続). 接続する 6 脚は instance ごとに鍵が異なり, "
            "同一 job では restore が save に先行, 各 workflow は 1 run 断片のみ → 反例なしが期待",
            "transfer=unreachable;untrusted_transfer=unreachable",
            {"unity-builder-mac.yml": mac_text}),
        write_case(
            "POS-matrix-reroute",
            "無変異 unity-builder-mac へ, PR artifact を workflow_run 中継が受け取り restore primary key の "
            "完全一致 literal (instance0=${key}) で cache/save する Cacheract 級陽性を接合。"
            "run 順序は 01<02<10 で reroute の save が mac の restore より先行 (単一世代量子化を通過)。"
            "consumer の key/path は実 matrix 解のまま (v3 の静的化なし)。"
            "reroute は workflow_run 起動のため既定は low-trust read-only。"
            "cache 脚は公式 bypass `cache-mode: write` 依存 (2026-11-28 A2 裁定)".format(key=key),
            "transfer=reachable;untrusted_saved=reachable;untrusted_transfer=reachable",
            {"01-pr-builder.yml": PR_BUILDER,
             "02-reroute.yml": REROUTE_BYPASS.format(key=key),
             "10-unity-builder-mac.yml": mac_text}),
        write_case(
            "NEG-matrix-keymismatch",
            "POS の save key を 1 文字ずらした陰性 (Library-v2→Library-v3). "
            "否定の主眼は cache 脚 (reroute save → mac restore) の遮断。"
            "artifact 脚 (PR upload → reroute download) は Cacheract 骨格固有で transfer/untrusted_transfer は到達のまま (v3 実測の慣習に従う)",
            "transfer=reachable;untrusted_transfer=reachable;possible_privileged_untrusted_use=unreachable",
            {"01-pr-builder.yml": PR_BUILDER,
             "02-reroute.yml": REROUTE_BYPASS.format(key=key_neg),
             "10-unity-builder-mac.yml": mac_text}),
    ]

    labels = ROOT / "benchmarks/results/mutation_labels_v4.tsv"
    with labels.open("w") as f:
        f.write("case\tdescription\texpected\n")
        for cid, desc, exp in rows:
            f.write(f"{cid}\t{desc}\t{exp}\n")

    print(f"生成: {len(rows)} 構成 → {OUT}")
    print("instance 契約 (matrix 解決後):")
    for i, ((k, p, ok), combo) in enumerate(zip(contract, combos)):
        print(f"  [{i}] wired={ok} path={p}")
        print(f"      key={k}")
    print(f"POS key: {key!r}")
    print(f"NEG key: {key_neg!r}")
    print(f"save path: {path!r}")
    print(f"labels: {labels}")


if __name__ == "__main__":
    main()
