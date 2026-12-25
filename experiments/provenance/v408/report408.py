"""Require strict booleans for per-property negatives. Never time a partial comparison as a speedup."""

import math
import sys
from statistics import median

from primary408 import (
    LEVELS,
    MODES,
    PROPS,
    D,
    check,
    read,
    registration,
    require,
    selected,
)


def status(r, want):
    require(type(r["timeout"]) is bool and type(r["exit"]) is int, "return")
    require(
        len(bytes.fromhex(r["log"])) == 32
        and all(
            math.isfinite(r[n]) and r[n] > 0
            for n in ("elapsed_ms", "cpu_ms", "rss_bytes")
        ),
        "meter",
    )
    if r["timeout"] or r["exit"]:
        cause = "timeout" if r["timeout"] else "exit"
        require(r.get("unknown") == cause and "answers" not in r, "status")
        return False
    require(
        "unknown" not in r
        and set(r["answers"]) == set(PROPS)
        and all(r["answers"][k] is want[k] for k in PROPS),
        "answers",
    )
    return True


def table():
    require(read((D / "expected.json").read_bytes()) == registration(), "pin")
    records = {}
    for g in LEVELS:
        out = read((D / (g + ".json")).read_bytes())
        check(out, g)
        require(not records.keys() & out["rows"].keys(), "repeated")
        records.update(out["rows"])
    answer = {k: w for k, g, y, w in selected()}
    require(records.keys() == answer.keys() and len(records) == 40, "coverage")
    ratios = []
    counts = dict.fromkeys(MODES, 0)
    lines = [
        "# 第408回　標準ポリシーの2問を同じモデルで検査",
        "",
        "時間はNuSMVの実時間（秒），最大RSSはMiB．初期集合の非空確認と全域性を含み，変換・変数順の取得・反例表示を含まない．「可」は対応する禁止式が偽．結論は両方式が完了した行にだけ示す．",
        "",
        "|送信側・受信権限|復元|権限差あり|通常 秒|AG 秒|通常 MiB|AG MiB|通常／AG|",
        "|---|---|---|---:|---:|---:|---:|---:|",
    ]
    for key, row in sorted(records.items()):
        metrics = []
        paired = True
        for m in MODES:
            valid = status(row[m], answer[key])
            counts[m] += valid
            paired &= valid
            metrics.append(
                f"{row[m]['elapsed_ms'] / 1000:,.3f}" if valid else row[m]["unknown"]
            )
        metrics += [f"{row[m]['rss_bytes'] / 2**20:,.1f}" for m in MODES]
        if paired:
            require(row["ordinary"]["answers"] == row["ag"]["answers"], "pair")
            flags = ["可" if row["ag"]["answers"][k] else "不可" for k in PROPS]
            ratios.append(row["ordinary"]["elapsed_ms"] / row["ag"]["elapsed_ms"])
            ratio = f"{ratios[-1]:.3f}"
        else:
            flags = ["保留", "保留"]
            ratio = "—"
        lines.append("|" + "|".join([key, *flags, *metrics, ratio]) + "|")
    lines += [
        "",
        f"通常 {counts['ordinary']}/40，AG {counts['ag']}/40 が完了．共通 {len(ratios)}/40．",
    ]
    if ratios:
        lines.append(
            f"同一入力ごとの比の中央値 {median(ratios):.3f}．うち通常の方が短いもの {sum(v < 1 for v in ratios)}件．"
        )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    body = table()
    out = D / "table.md"
    if "--write" in sys.argv:
        with out.open("x") as f:
            f.write(body)
    require(out.read_text() == body, "table")
    print(body.splitlines()[-2:])
