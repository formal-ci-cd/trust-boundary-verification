"""Join historical and new measurements by input, then by question, without duplicating answers."""

import sys

from cli423 import LEVELS, NAME, D, check, read, require, source


def table():
    rows = {}
    for phase in LEVELS:
        doc = read((D / (phase + ".json")).read_bytes())
        check(doc, phase)
        require(not rows.keys() & doc["rows"].keys(), "duplicate")
        rows.update(doc["rows"])
    lines = [
        "# 同じ20設定の1問・29問の追試",
        "",
        "今回の値はCLI起動から終了までの秒数．旧版の時間切れは検査条件ごとに残した．反例数は29問の出力だけを数える．",
        "",
        "|設定|以前の1問|今回の1問 秒|以前の29問|今回の29問 秒|29問の反例数|",
        "|---|---:|---:|---:|---:|---:|",
    ]

    def timing(row):
        if "unknown" in row:
            return row["unknown"]
        return f"{row['elapsed_ms'] / 1000:,.2f}"

    recovered = 0
    baseline = source()["rows"]
    require(len(rows) == 2 * len(baseline) == 40, "settings")
    for k, old in sorted(baseline.items()):
        single, full = rows[k + "_one"], rows[k + "_all"]
        if "answers" in single and "answers" in full:
            require(single["answers"][NAME] is full["answers"][NAME], "same question")
        cells = [k]
        for tag, obs in [("single", single), ("full", full)]:
            if old[tag].get("unknown") == "timeout":
                cells.append("12時間打切り")
                recovered += int("answers" in obs)
            else:
                cells.append("完了")
            cells.append(timing(obs))
        cells.append(str(len(full["lengths"])) if "lengths" in full else "—")
        lines.append("|" + "|".join(cells) + "|")
    lines += ["", f"以前の時間切れから回答できた試行は {recovered}/6．"]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    txt = table()
    output = D / "table.md"
    if "--write" in sys.argv:
        with output.open("x") as f:
            f.write(txt)
    require(output.read_text() == txt, "summary")
