"""Report per-input times only for two successes, and the peak RSS for all trials."""

from collections import Counter
from itertools import combinations
from statistics import mean, median

from partitions394 import CONFIGS, KEYS, D, check, read, require


def metrics():
    all_rows = {}
    for group in ("pilot", "main"):
        obj = read((D / f"{group}.json").read_bytes())
        check(obj, group)
        require(all_rows.keys().isdisjoint(obj["rows"]), "overlap")
        all_rows.update(obj["rows"])
    require(len(all_rows) == 64, "trials")
    names = {
        "default": "初期順・既定分割",
        "mono": "初期順・単一",
        "job": "job順・既定分割",
        "both": "job順・単一",
    }
    lines = [
        "# 変数順と遷移関係を別々に変えたときの実測",
        "",
        "両回とも検査を完了した場合は実時間の平均秒数を記す．未完了がある場合は理由と件数を記す．括弧内は未完了も含む2回のうち大きい方の最大RSS（MiB）．Kは最後の失敗を許容，Rは許容しない．",
        "",
        "|入力|" + "|".join(names.values()) + "|",
        "|---|---:|---:|---:|---:|",
    ]
    times = {}
    peaks = {}
    totals = Counter()
    for k in KEYS:
        cells = []
        for t in CONFIGS:
            runs = [all_rows[f"{k}_{t}_{i}"] for i in range(2)]
            peak = peaks[k, t] = max(r["rss_bytes"] for r in runs) / 2**20
            failures = Counter(r["unknown"] for r in runs if "unknown" in r)
            totals[t] += 2 - sum(failures.values())
            if failures:
                value = "，".join(
                    f"{n}×{count}" for n, count in sorted(failures.items())
                )
            else:
                avg = times[k, t] = mean(r["elapsed_ms"] for r in runs) / 1000
                value = f"{avg:.3f}"
            cells.append(f"{value} ({peak:.1f})")
        lines.append("|" + k + "|" + "|".join(cells) + "|")
    lines += [
        "",
        "|方式|完了試行／16|2回完了した入力／8|最大RSS（MiB）|",
        "|---|---:|---:|---:|",
    ]
    for t, label in names.items():
        lines.append(
            f"|{label}|{totals[t]}|{sum((k, t) in times for k in KEYS)}|{max(peaks[k, t] for k in KEYS):.1f}|"
        )
    lines += [
        "",
        "時間比は同じ入力を両方式で2回ずつ完了したものに限定した．",
        "",
        "|分子|分母|比較可能入力|時間比の中央値|範囲|",
        "|---|---|---:|---:|---:|",
    ]
    for a, b in combinations(CONFIGS, 2):
        ratios = [
            times[k, a] / times[k, b]
            for k in KEYS
            if (k, a) in times and (k, b) in times
        ]
        values = (
            f"{median(ratios):.3f}|{min(ratios):.3f}〜{max(ratios):.3f}"
            if ratios
            else "—|—"
        )
        lines.append(f"|{names[a]}|{names[b]}|{len(ratios)}|{values}|")
    print(totals, sum(totals.values()) * 29)
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    import sys

    p = D / "table.md"
    doc = metrics()
    if sys.argv[1:] == ["--write"]:
        with p.open("x") as dest:
            dest.write(doc)
    else:
        require(p.read_text() == doc, "report")
