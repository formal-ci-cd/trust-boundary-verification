"""Offline trace comparison. The HTML contains no scripts, imported fonts or remote resources."""

import sys
from html import escape
from pathlib import Path

from replay414 import ROUTES, D, need, read, sha, verify

PIN = "22f237a45095b251f25feafe9d69cd2e09f8e9cecbda08a19b6d3f023b4095dc"
STEPS = [
    "全jobが待機",
    "publishを開始",
    "note.txtを作成",
    "reportを保存",
    "prepareを開始",
    "Checkoutの成否が確定",
    "書込み側の起動判定",
    "読取り側の起動判定",
    "reportの取得結果が確定",
]
STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f6f7f9;color:#172a40;font:16px/1.68 system-ui,sans-serif}
main{max-width:1070px;margin:auto;padding:3rem 4%}h1{font-size:clamp(24px,4vw,36px);letter-spacing:.025em;line-height:1.42;margin:12px 0}
h2{font-size:20px;margin:28px 0 12px}small{color:#45596d}header{color:#37536c;font-weight:700;letter-spacing:.07em}
.panel,details{background:white;border:1px solid #ccd4dd;border-radius:9px;margin:10px 0;overflow:auto}
svg{min-width:770px;width:100%;display:block}svg text{text-anchor:middle;font-weight:600;fill:#172a40;font-size:15px}
summary{padding:12px 18px;cursor:pointer;font-weight:600}summary span{float:right;color:#405d71;font-size:14px}
table{width:100%;border-collapse:collapse;font:13px/1.6 monospace}td,th{padding:5px 12px;text-align:left;white-space:nowrap;border-top:1px solid #edf0f2}
th{position:sticky;top:0;background:#e5edf3}tr.changed{background:#fff1cb}tr:not(.changed) td{color:#566477}
.roll{max-height:395px;overflow:auto}b{color:#8d3716}p{max-width:57em}
@media(max-width:610px){summary span{float:none;display:block;margin-left:1.4em}}
@media print{body{background:white}main{padding:0}svg{min-width:0}details{break-inside:avoid}}
"""


def chart():
    # Points are the common initial segment and the two places where inputs first differ.
    lines = [
        '<svg role="img" aria-label="保存から3種類の終了への分岐" viewBox="0 0 938 325">'
    ]

    def path(points, color):
        lines.append(
            f'<path d="{points}" stroke="{color}" stroke-width="3" fill="none"/>'
        )

    def label(x, y, w, text, bg="#e7eef4"):
        lines.append(
            f'<rect x="{x - w / 2}" y="{y - 22}" width="{w}" height="44" rx="7" fill="{bg}"/><text x="{x}" y="{y + 5}">{text}</text>'
        )

    for x, s in [
        (96, "S3　保存直後"),
        (368, "S5　送信終了"),
        (610, "S7　復元直前"),
        (828, "S8　終了"),
    ]:
        lines.append(f'<text x="{x}" y="32">{s}</text>')
    path("M152 179 H217 V88 H790", "#a3472f")
    path("M217 179 V234 H683 V192 H790", "#237367")
    path("M683 234 V279 H790", "#636e83")
    label(96, 179, 158, "同じ report")
    label(368, 88, 172, "Checkout 失敗")
    label(368, 234, 172, "Checkout 成功")
    label(610, 88, 114, "書込み側")
    label(610, 234, 114, "読取り側")
    label(815, 88, 208, "① 復元・権限差あり", "#ffe2d8")
    label(815, 192, 208, "② 復元・権限差なし", "#d6f3e7")
    label(815, 279, 208, "③ 復元失敗", "#e8e9f1")
    return "".join(lines) + "</svg>"


def page():
    raw = (D / "results.json").read_bytes()
    need(sha(raw) == PIN, "record")
    data = read(raw)
    verify(data)
    arms = [data["arms"][n] for n in ROUTES]
    body = []
    for i, caption in enumerate(STEPS):
        rows = []
        kinds = [("states", i), ("observations", i)] + (
            [("inputs", i - 1)] if i else []
        )
        count = 0
        for kind, t in kinds:
            sets = [r[kind][t] for r in arms]
            need(all(s.keys() == sets[0].keys() for s in sets), "schema")
            for key in sorted(sets[0]):
                values = [s[key] for s in sets]
                changed = len(set(values)) > 1
                if kind == "states":
                    count += int(changed)
                prefix = {
                    "inputs": "U" + str(t),
                    "states": "S" + str(t),
                    "observations": "DEFINE",
                }[kind]
                cells = "".join("<td>" + escape(v) + "</td>" for v in values)
                rows.append(
                    (
                        not changed,
                        f'<tr class="{"changed" if changed else "same"}"><td>{prefix}</td><td>{escape(key)}</td>{cells}</tr>',
                    )
                )
        if i <= 4:
            need(count == 0, "prefix")
        text = f"状態値の差　{count} / 75"
        body.append(
            f'<details><summary>S{i}　{caption}<span>{text}</span></summary><div class="roll"><table><thead><tr><th>種別</th><th>名前</th><th>①</th><th>②</th><th>③</th></tr></thead><tbody>'
            + "".join(r for _, r in sorted(rows))
            + "</tbody></table></div></details>"
        )
    return f"""<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>同じ保存直後からの3通りの終了</title><style>{STYLE}</style><main>
    <header>GitHub Actions　／　Artifactの復元　・　第414回</header>
    <h1>同じ保存直後から，どこに届くか</h1>
    <p>外部PRで保存した成果物を，送信成功時は読取り側，失敗時は書込み側が取得する．<b>①だけが権限差を伴う復元</b>になる．②と③は違反の有無が同じでも，復元できたかどうかが異なる．</p>
    <div class="panel">{chart()}</div>
    <p>保存後のS4まで3本とも全75変数が同じ．最初に変えたのはCheckoutの成否．②と③は取得直前のS7まで一致し，最後の取得の成否だけが異なる．</p>
    <h2>各状態と，そこに至る入力を確認する</h2>
    <small>各行を開くと3本の値が異なる項目を黄色で上に表示する．差の件数は状態変数だけで計算．Uは直前の入力，DEFINEは状態から求めた値．</small>
    {"".join(body)}
    <small>NuSMV 2.7.0　／　合成例 after-0-rw-variable　／　SATで補完・再実行した3経路．実際の発生頻度は示さない．</small></main></html>"""


if __name__ == "__main__":
    html = page()
    need(
        html.count("<details>") == 9
        and html.count("<tr class=") == 9 * (75 + 8) + 8 * 6,
        "rows",
    )
    if len(sys.argv) == 2:
        with Path(sys.argv[1]).open("x") as f:
            f.write(html)
