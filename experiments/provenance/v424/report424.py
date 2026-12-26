"""Matched, single-run comparisons. Do not convert censored times to exact ratios."""

import sys

from pair424 import CONF, D, check, read, require, source


def table():
    data = read((D / "results.json").read_bytes())
    check(data)
    rows = data["rows"]
    lines = [
        "# 同じNuSMVコマンドを使った4条件の測定値",
        "",
        "時間は秒．RSSはプロセスごとのピーク（MiB）．既定比は既定の実時間を各条件の実時間で割った値．",
        "",
        "|入力|設定|実時間|CPU|最大RSS|既定比|照会数|衝突／照会|GC秒|",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    total = 0
    for k in sorted({n.split("_")[0] for n in rows}):
        base = rows[k + "_base"]
        for tag in CONF:
            r = rows[k + "_" + tag]
            rss = f"{r['rss_bytes'] / 2**20:,.1f}"
            if "answers" not in r:
                cols = [k, tag, r["unknown"], "—", rss, "—", "—", "—", "—"]
            else:
                require(
                    r["answers"] == source()["rows"][k]["compact"]["answers"],
                    "projection",
                )
                total += 1
                stats = r["stats"]
                hits = stats["Number of cache look-ups"]
                count = stats["Number of cache collisions"]
                require(0 <= count <= hits, "stats")
                ratio = (
                    "—"
                    if tag == "base" or "answers" not in base
                    else f"{base['elapsed_ms'] / r['elapsed_ms']:.3f}"
                )
                cols = [
                    k,
                    tag,
                    f"{r['elapsed_ms'] / 1000:,.2f}",
                    f"{r['cpu_ms'] / 1000:,.2f}",
                    rss,
                    ratio,
                    f"{hits:,}",
                    f"{count / hits:.2%}",
                    f"{stats['Time for garbage collection']:.2f}",
                ]
            lines.append("|" + "|".join(cols) + "|")
    lines += [
        "",
        f"完了 {total}/16，判定した延べ回答 {29 * total}．16試行の起動準備開始の開きは {data['span_ms']:.1f} ms．",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    body = table()
    out = D / "table.md"
    if "--write" in sys.argv:
        with out.open("x") as f:
            f.write(body)
    require(out.read_text() == body, "report")
    print(body.splitlines()[-1])
