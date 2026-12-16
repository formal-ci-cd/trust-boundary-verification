"""Publish only aggregate structure. The source-line dashboard stays local."""

import json
import sys
from collections import Counter
from html import escape
from pathlib import Path

from cohort import RESTORE, SAVE, digest, lines, require


def group(data, col, field):
    return {
        key: Counter(x.get(field, "rejected") for x in data if x[col] == key)
        for key in sorted({x[col] for x in data})
    }


def score(rows, side):
    sites = [x for a in rows for x in a[side]["sites"]]
    report = {
        "inputs": Counter(a[side]["status"] for a in rows),
        "coverage": Counter(a[side]["coverage"] for a in rows if a[side]["status"] == "converted"),
        "rejected": Counter(a[side]["reason"] for a in rows if a[side]["status"] == "rejected"),
        "with_object": sum(bool(a[side].get("objects")) for a in rows),
        "objects": sum(a[side].get("objects", 0) for a in rows),
    }
    for key, pool, field in [("save", SAVE, "status"), ("restore", RESTORE, "lookup")]:
        data = [x for x in sites if x["action"] in pool]
        by_yaml = [
            [x.get(field, "rejected") for x in a[side]["sites"] if x["action"] in pool]
            for a in rows
        ]
        mixed = [x for x in by_yaml if ("all" in x or "partial" in x) and "none" in x]
        report[key] = {
            "total": len(data),
            "files": sum(bool(x) for x in by_yaml),
            "status": Counter(x.get(field, "rejected") for x in data),
            "shape": group(data, "shape", field),
            "action": group(data, "action", field),
            "missing": Counter(",".join(x["diag"]) for x in data if x.get(field) == "none"),
            "mixed": len(mixed),
            "missing_in_mixed": sum(x.count("none") for x in mixed),
            "flags": Counter(z for x in data for z in x["flags"]),
        }
    return report


def main(root, out, view):
    rows = lines(root / "rows.jsonl")
    notes = lines(root / "measured.jsonl")
    require(len(notes) == len(rows) == 500, "sample")
    sites = [x for row in notes for x in row["sites"]]
    setup = [x for x in sites if x["action"].startswith("setup-")]
    runs = [x for row in notes for x in row["runs"].values()]
    paired = []
    for i, (r, n) in enumerate(zip(rows, notes, strict=True)):
        require(r["id"] == n["id"] == i, "order")
        require(len(n["runs"]) == r["counts"].get("run", 0), "run count")
        for old, new, current in zip(
            r["before"]["sites"], r["after"]["sites"], n["sites"], strict=True
        ):
            require(
                old["src"] == new["src"] and all(current[k] == v for k, v in new.items()), "site"
            )
            paired.append((i, old, current))
    totals = {
        "files": len(rows),
        "distinct": len({x["sha"] for x in rows}),
        "sites": len(sites),
        "references": len({x["ref"] for x in sites}),
        "with_sites": sum(bool(x["sites"]) for x in notes),
        "changed_smv": sum(a["before"].get("sha") != a["after"].get("sha") for a in rows),
        "before": score(rows, "before"),
        "after": score(rows, "after"),
    }
    for key, pool, field in [("save", SAVE, "status"), ("restore", RESTORE, "lookup")]:
        totals[key + "_changes"] = Counter(
            x.get(field, "rejected") + " to " + y.get(field, "rejected")
            for i, x, y in paired
            if x["action"] in pool
        )
    totals.update(
        setup_switch=group(setup, "action", "surface"),
        setup_contract=group(setup, "action", "status"),
        unresolved_paths=Counter(
            ",".join(x["tags"])
            for x in sites
            if x["action"] in SAVE and "workspace-path" in x["diag"] and x["status"] == "none"
        ),
        runs={
            "status": Counter(x["status"] for x in runs),
            "any": Counter(t for x in runs for t in x["any"]),
            "all": Counter(t for x in runs for t in x["all"]),
            "surface": {
                t: Counter(
                    "abstract" if "opaque" in x["any"] else x["status"]
                    for x in runs
                    if t in x["labels"]
                )
                for t in sorted({t for x in runs for t in x["labels"]})
            },
        },
        solver={
            k: sum(k + "_sha" in a.get("solver", {}) for a in rows)
            for k in ["save", "object", "member"]
        },
        projection={
            k: Counter(a["solver"][k + "_projection"] for a in rows if "solver" in a)
            for k in ("object", "member")
        },
        manifests={k: digest(root / k / "SHA256SUMS") for k in ["save", "object", "member"]},
    )
    out.write_text(json.dumps(totals, sort_keys=True, indent=2) + "\n")

    def row(*cols):
        return "<tr>" + "".join("<td>" + escape(str(x)) + "</td>" for x in cols) + "</tr>"

    html = [
        """<!DOCTYPE html><html lang="ja"><meta charset="utf-8"><title>YAML と変換結果の対応</title>
<style>body{font:15px system-ui;margin:30px;background:#f7f8f9;color:#132638}table{border-collapse:collapse;background:white;width:100%}td,th{text-align:left;border-bottom:1px solid #dde3eb;padding:7px;overflow-wrap:anywhere;max-width:300px}thead{position:sticky;top:0;background:#194565;color:white}input,select{font:inherit;padding:6px;margin:5px}tr:hover{background:#e9f8ff}h1{font-size:24px}small{color:#485e6f}</style>
<h1>YAML の記述と変換結果</h1>
<p>標本番号は0始まり，行番号は1始まり．保存は変数，取得はIRの操作，setupは契約の扱いを表示．実行の成立や危険性を示す表ではない．</p>
<p>all は展開先すべて，partial は一部，none は候補なし，rejected は変換失敗．run の opaque は未知操作を含む．</p>
<label>対象<select id="group"><option>保存</option><option>取得</option><option>setup</option><option>run</option></select></label>
<label>絞り込み<input id="filter" placeholder="例　workspace-path"></label><strong id="count"></strong>
<table><thead><tr><th>標本</th><th>行</th><th>区分</th><th>呼出し</th><th>構造</th><th>修正前</th><th>修正後</th><th>診断・命令</th></tr></thead><tbody>"""
    ]
    for i, x, y in paired:
        for label, group_, col in [
            ("保存", SAVE, "status"),
            ("取得", RESTORE, "lookup"),
            ("setup", {t["action"] for t in setup}, "status"),
        ]:
            if y["action"] in group_:
                html.append(
                    row(
                        i,
                        y["line"],
                        label,
                        y["ref"],
                        y.get("surface", y["shape"]),
                        x.get(col, "rejected"),
                        y.get(col, "rejected"),
                        ", ".join(y["diag"]),
                    )
                )
    for a in notes:
        for x in a["runs"].values():
            html.append(
                row(
                    a["id"],
                    x["line"],
                    "run",
                    "run",
                    ", ".join(x["labels"]),
                    "—",
                    x["status"],
                    ", ".join(x["any"]),
                )
            )
    html.append("""</tbody></table><script>
const g=document.getElementById("group"),q=document.getElementById("filter"),all=[...document.querySelectorAll("tbody tr")];
function redraw(){let n=0;for(const r of all){r.hidden=r.cells[2].textContent!==g.value||!r.textContent.toLowerCase().includes(q.value.toLowerCase());if(!r.hidden)n++}document.getElementById("count").textContent=n+" 箇所"}
g.onchange=redraw;q.oninput=redraw;redraw();</script></html>""")
    view.write_text("\n".join(html))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
