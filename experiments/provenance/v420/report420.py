"""Compare measured counters, keeping omitted runs and one-sided censoring visible."""

import sys

from tuning420 import CONF, D, read, require, series


def table():
    last = "large" if (D / "large.json").is_file() else "holdout"
    series(D, last)
    lines = [
        "# BDDの内部設定と29問の費用",
        "",
        "キャッシュは計算結果の再利用に使うもの．メモリ量はNuSMVのピークRSS（MiB），経過時間は秒．項目は終了時の実測数，ヒット率と衝突率の分母は照会数．GCはガベージコレクション．",
        "",
        "|送信job|条件|実時間|最大RSS|項目数|照会数|ヒット率|衝突率|GC回数|GC秒|",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for stage in ["pilot", "medium", "holdout", "large"]:
        if stage == "large" and last != "large":
            break
        r = read((D / (stage + ".json")).read_bytes())["rows"]
        for key in sorted(
            r, key=lambda n: (n.split("_")[0], list(CONF).index(n.split("_")[1]))
        ):
            n, tag = key.split("_")
            rec = r[key]
            rss = f"{rec['rss_bytes'] / 2**20:,.1f}"
            if rec.get("unknown"):
                cells = [n, tag, rec["unknown"], rss] + ["—"] * 6
            else:
                s = rec["stats"]
                queries = s["Number of cache look-ups"]
                hits = s["Number of cache hits"]
                conflicts = s["Number of cache collisions"]
                require(0 <= conflicts <= queries and 0 <= hits <= queries, "cache")
                cells = [
                    n,
                    tag,
                    f"{rec['elapsed_ms'] / 1000:,.2f}",
                    rss,
                    f"{s['Number of cache entries']:,}",
                    f"{queries:,}",
                    f"{hits / queries:.2%}",
                    f"{conflicts / queries:.2%}",
                    str(s["Garbage collections so far"]),
                    f"{s['Time for garbage collection']:.2f}",
                ]
            lines.append("|" + "|".join(cells) + "|")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    result = table()
    out = D / "table.md"
    if "--write" in sys.argv:
        with out.open("x") as f:
            f.write(result)
    require(out.read_text() == result, "table")
