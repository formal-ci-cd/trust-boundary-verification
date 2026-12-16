"""Regenerate both stage-by-stage conversion and final model-checking tables."""

import json
from pathlib import Path


def read(path):
    return json.loads(path.read_text())


def table(v4, v5, checks):
    if v4["after"] != v5["before"] or (v4["files"], v4["distinct"]) != (
        v5["files"],
        v5["distinct"],
    ):
        raise ValueError("cohorts")
    versions = (v4["before"], v4["after"], v5["after"])
    out = [
        "# 変換と到達性の内訳",
        "",
        "[第5回の説明・評価条件](README.md)",
        "",
        "## 保存と取得で全ての展開先を表現できた箇所数",
        "",
        "直接呼び出したstepを1か所とする．同じ記述からmatrixで複数jobが作られても，その全てに候補があるときだけ数えた．合計には変換失敗を含む．",
        "式，複数行，ワイルドカード等，除外の組合せ別に集計した．取得のパス指定なしは既定の取得先を使う記述を含む．",
        "",
        "|処理|パスの書き方|対象|改善前 0e4d55b|第4回 ce855ae|第5回 e49cb0b|第5回の増減|",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    labels = {
        "literal": "単一のパス",
        "expr": "式",
        "multi": "複数行",
        "glob": "ワイルドカード等",
        "exclude": "除外",
        "empty": "パス指定なし",
    }
    for key, kind in [("save", "保存"), ("restore", "取得")]:
        buckets = [v[key]["shape"] for v in versions]
        if any(g.keys() != buckets[0].keys() for g in buckets):
            raise ValueError("shapes")
        totals = [0, 0, 0, 0]
        for name in sorted(buckets[0], key=lambda x: -sum(buckets[0][x].values())):
            label = "＋".join(labels[k] for k in name.split("-"))
            sizes = {sum(b[name].values()) for b in buckets}
            if len(sizes) != 1:
                raise ValueError("denominator")
            values = [sizes.pop()] + [b[name].get("all", 0) for b in buckets]
            totals = [a + b for a, b in zip(totals, values, strict=True)]
            out.append(
                "|"
                + kind
                + "|"
                + label
                + "|"
                + "|".join(str(n) for n in values)
                + f"|{values[3] - values[2]:+d}|"
            )
        if totals != [versions[0][key]["total"]] + [v[key]["status"]["all"] for v in versions]:
            raise ValueError("sum")
        out.append(
            "|"
            + kind
            + "|合計|"
            + "|".join(str(n) for n in totals)
            + f"|{totals[3] - totals[2]:+d}|"
        )
    out.extend(
        [
            "",
            "## モデル上での到達性",
            "",
            "順序に関する証明とは別に，少なくとも1回成立する経路があるかを確認した．行間に重複があるため合算しない．未確定を不達に含めない．",
            "",
            "|処理|時点|対象|到達|不達|未確定|",
            "|---|---|---:|---:|---:|---:|",
        ]
    )
    for key, kind in [
        ("save", "保存"),
        ("object", "保存物の受信"),
        ("member", "個別ファイルの受信"),
    ]:
        for source, label in [
            ("previous", "第4回（再試行込み）"),
            ("initial", "第5回初回"),
            ("combined", "第5回追加検査後"),
        ]:
            status = checks[key][source]
            values = [status.get(k, 0) for k in ("present", "absent", "unknown")]
            n = sum(values)
            counts = v4 if source == "previous" else v5
            if n != counts["solver"][key] or sum(status.values()) != n + status.get("new", 0):
                raise ValueError("missing answers")
            out.append(f"|{kind}|{label}|{n}|" + "|".join(str(v) for v in values) + "|")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    d = Path(__file__).resolve().parent
    print(
        table(
            read(d.parent / "v4/structure.json"),
            read(d / "structure.json"),
            read(d / "verification.json"),
        ),
        end="",
    )
