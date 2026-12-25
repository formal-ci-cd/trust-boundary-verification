"""Separate selection trials from independent larger runs and keep censored times explicit."""

import sys

from solver387 import FLAGS, HERE, LEVELS, rank, read, require, source


def format_time(r):
    if r.get("unknown"):
        return "未完了（" + r["unknown"] + "）"
    return f"{r['elapsed_ms'] / 1000:,.2f}"


def report(trials):
    old = source()
    order = list(FLAGS)
    data = [
        "# 検査条件の選択と完全版の追試",
        "",
        "## 選択用の測定",
        "",
        "実時間は秒．両入力の全問に回答した方式だけで，遅い方の時間を比べた．単一の遷移関係はmono，閾値はfineが100，coarseが10,000，largeが100,000，iwlsはIWLS95の1,000．backwardは前向き計算の省略を指定した条件．",
        "",
        "|送信job数|方式|K|R|次の段階で採用|",
        "|---:|---|---:|---:|---|",
    ]
    for level, count in (("pilot", 3), ("medium", 1)):
        obj = trials[level]
        ranked = rank(obj, level, order)
        n = LEVELS[level][0][0]
        chosen = ranked[:count]
        for tag in order:
            vals = "|".join(
                format_time(obj["results"][f"{n}-wide-{t}_{tag}"]) for t in "KR"
            )
            data.append(f"|{n}|{tag}|{vals}|{'採用' if tag in chosen else '—'}|")
        order = chosen
    final = trials["large"]
    rank(final, "large", order)
    data += [
        "",
        "## 選択に使わなかった入力",
        "",
        "採用した方式は "
        + order[0]
        + "．以前の完全版と今回の実時間は秒，最大RSSはMiB．打切り値そのものを処理時間に置き換えない．",
        "",
        "|入力|以前の完全版|今回の完全版|以前の最大RSS|今回の最大RSS|以前／今回|縮約版との一致|",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for k in sorted(final["results"]):
        name = k.split("_")[0]
        new = final["results"][k]
        base = old["rows"][name]
        prev = base["full"]
        ratio = match = "—"
        if "answers" in new:
            require(new["answers"] == base["compact"]["answers"], "compact")
            match = "29/29"
            if "answers" in prev:
                ratio = f"{prev['elapsed_ms'] / new['elapsed_ms']:.2f}"
            elif prev["unknown"] == "timeout":
                ratio = f">{(4320000000 // new['elapsed_ms']) / 100:.2f}"
        data.append(
            f"|{name}|{format_time(prev)}|{format_time(new)}|{prev['rss_bytes'] / 2**20:.2f}|{new['rss_bytes'] / 2**20:.2f}|{ratio}|{match}|"
        )
    data += [
        "",
        "不等号は以前12時間で打ち切ったものに対する比較の下限を示す．実行日は異なり，負荷・同時実行数を揃えた独立反復ではない．",
    ]
    return "\n".join(data) + "\n"


if __name__ == "__main__":
    text = report(
        {name: read((HERE / (name + ".json")).read_bytes()) for name in LEVELS}
    )
    if sys.argv[1:] == ["--write"]:
        with (HERE / "table.md").open("x") as f:
            f.write(text)
    else:
        require((HERE / "table.md").read_text() == text, "table")
