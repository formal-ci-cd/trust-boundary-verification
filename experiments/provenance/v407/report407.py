"""Recover the relative cost of phases while keeping query order and shared caches explicit."""

from profile407 import KEYS, MODES, D, check, read, require


def load():
    rows = {}
    for group in ("pilot", "main"):
        data = read((D / (group + ".json")).read_bytes())
        check(data, group)
        require(not set(rows).intersection(data["rows"]), "rows")
        rows.update(data["rows"])
    return rows


def report(rows):
    text = [
        "# 明示実行した各処理のCPU時間",
        "",
        "単位は秒．構築は読込みと順序書出しを含む．前提は全到達集合・全域性・初期確認の合計．29問は記載順で，前の問までの計算結果を共有する．端数処理で合計が異なることがある．実時間と最大RSSは外側で測定した．",
        "",
        "|入力|先に行う処理|構築|前提|29問|プロセスCPU|実時間|最大RSS（MiB）|",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    cost = {}
    for k in KEYS:
        for mode in MODES:
            v = rows[k + "_" + mode]
            action = "到達集合" if mode == "reachable" else "全域性"
            a = f"|{k}|{action}|"
            if "unknown" in v:
                text.append(
                    a
                    + f"—|—|{v['unknown']}|{v['cpu_ms'] / 1000:.3f}|{v['elapsed_ms'] / 1000:.3f}|{v['rss_bytes'] / 2**20:.1f}|"
                )
                continue
            s = v["stages"]
            q = sum(s[n] for n in v["answers"]) / 1000
            d = (s["reachable"] + s["total"] + s["initial"]) / 1000
            cost[k, mode] = s["build"] / 1000, d, q
            text.append(
                a
                + f"{s['build'] / 1000:.3f}|{d:.3f}|{q:.3f}|{v['cpu_ms'] / 1000:.3f}|{v['elapsed_ms'] / 1000:.3f}|{v['rss_bytes'] / 2**20:.1f}|"
            )
    text += [
        "",
        "## 全域性と全到達集合の順序",
        "",
        "同じ入力に対する別プロセスの測定．左右それぞれの1回目と2回目を足した値に初期確認の時間は含まない．",
        "",
        "|入力|到達集合→全域性|全域性→到達集合|",
        "|---|---:|---:|",
    ]
    for k in KEYS:
        cells = []
        for mode in MODES:
            s = rows[k + "_" + mode].get("stages", {})
            other = next(m for m in MODES if m != mode)
            cells.append(f"{s[mode] / 1000:.3f}＋{s[other] / 1000:.3f}" if s else "—")
        text.append(f"|{k}|" + "|".join(cells) + "|")
    text += [
        "",
        "## 29問のうち最大だったもの",
        "",
        "到達集合を先に計算した場合だけを示す．単独実行や別の順序で同じ式が最大になるとは限らない．",
        "",
        "|入力|式名|CPU秒|29問のうちの割合|",
        "|---|---|---:|---:|",
    ]
    for k in KEYS:
        v = rows[k + "_reachable"]
        if "answers" not in v:
            continue
        s = v["stages"]
        hot = max(v["answers"], key=s.get)
        text.append(
            f"|{k}|`{hot}`|{s[hot] / 1000:.3f}|{s[hot] / 10 / cost[k, 'reachable'][2]:.1f}%|"
        )
    return "\n".join(text) + "\n"


if __name__ == "__main__":
    import sys

    rows = load()
    text = report(rows)
    if sys.argv[1:] == ["--write"]:
        with (D / "table.md").open("x") as f:
            f.write(text)
    else:
        require((D / "table.md").read_text() == text, "table")
