"""Join fixed receiver pairs without attaching residence or speed claims across different probe sets."""

import sys
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v408"))
from primary408 import check as prior_check
from trace416 import LEVELS, D, check, frozen, read, require


def report():
    rows = {}
    for g in LEVELS:
        doc = read((D / (g + ".json")).read_bytes())
        base = read((D.parent / "v408" / (g + ".json")).read_bytes())
        check(doc, g)
        prior_check(base, g)
        for key, r in doc["rows"].items():
            prev = base["rows"][key]
            require(
                key not in rows and all(r[n] == prev[n] for n in ("model", "map")),
                "sources",
            )
            if "answers" in r:
                require(r["order"] == prev["order"], "variable ordering")
                for tag in ("ag", "ordinary"):
                    if "answers" in prev[tag]:
                        require(
                            frozen(r["answers"]) == frozen(prev[tag]["answers"]),
                            "agreement",
                        )
            rows[key] = r
    data = [
        "# 第416回　2問を反例付きで検査した費用",
        "",
        "送信job数に加えて受信1job．変換はミリ秒，検査は秒．経路はそれぞれの反例の状態数であり，全到達状態数ではない．送信側の保存stepは0始まり．",
        "",
        "|設定|変換 ms|検査 秒|復元の経路長（状態数）|権限差の経路長（状態数）|復元を確認した保存step（復元／権限差）|",
        "|---|---:|---:|---:|---:|---|",
    ]
    completed = []
    witnesses = []
    for k, r in sorted(rows.items()):
        values = [k, f"{r['build_ms']:.1f}"]
        if "answers" not in r:
            values += [r["unknown"], "—", "—", "—"]
        else:
            completed.append(r["elapsed_ms"] / 1000)
            first = r["paths"]["no_pr_object_restored"]
            second = r["paths"].get("no_pr_artifact_boundary")
            witnesses.extend(r["paths"].values())
            values += [
                f"{r['elapsed_ms'] / 1000:,.3f}",
                str(first[0]),
                str(second[0]) if second else "—",
                str(first[3]) + " ／ " + (str(second[3]) if second else "—"),
            ]
        data.append("|" + "|".join(values) + "|")
    data += [
        "",
        f"検査完了 {len(completed)}/{len(rows)}．照合した反例 {len(witnesses)}本．全設定の変換時間の中央値 {median(v['build_ms'] for v in rows.values()):.1f} ms．完了した検査の中央値 {median(completed):.3f} 秒．",
    ]
    return "\n".join(data) + "\n"


if __name__ == "__main__":
    txt = report()
    if "--write" in sys.argv:
        with (D / "table.md").open("x") as f:
            f.write(txt)
    require(txt == (D / "table.md").read_text(), "roundtrip")
    print(txt.splitlines()[-1])
