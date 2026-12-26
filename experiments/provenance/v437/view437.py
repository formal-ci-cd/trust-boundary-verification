"""Display a pinned SAT trace quartet. No workflow, JavaScript, or solver required."""

import gzip
import sys
from html import escape
from pathlib import Path

from branches437 import BRANCHES, D, frames, read, read_panel, require, sha, targets
from design431 import inputs

KEY = "NN-010-AF-wr-0"
LABEL = {"gain": "権限差あり", "plain": "権限差なし", "missing": "復元なし"}


def load():
    doc = read(gzip.decompress((D / "traces.json.gz").read_bytes()))
    reg = read(gzip.decompress((D / "rest.json.gz").read_bytes()))[KEY + "-0"]
    panel, observed = read_panel()
    config = inputs("NN", "0", "1", "0", "AF", "wr", "0")
    require({n: sha(x) for n, x in config.items()} == panel[KEY][0], "yaml")
    meta = doc["pair.smv.map.json"].encode()
    require(sha(meta) == observed[KEY]["map"], "map")
    m = read(meta)
    r, w, h = targets(m, 0)
    require((r, w) == (2, 1), "roles")
    paths = {}
    for code in BRANCHES:
        raw = doc[code + "-full.xml"].encode()
        first, cut, bits, kind, fingerprint, _ = reg[code]
        require(
            first == cut == 8 and bits == code and sha(raw) == fingerprint, "reference"
        )
        x, u = frames(raw, m, True)
        require(
            len(x) == 13 and len(u) == 12 and len(x[0]) == 84 and len(u[0]) == 7,
            "state size",
        )
        require(
            all(
                s["send_write_tokens"] == "FALSE"
                and s["object_1"] == "FALSE"
                and s["object_0"] == ("TRUE" if i >= 7 else "FALSE")
                for i, s in enumerate(x)
            ),
            "inventory",
        )
        require(
            [s["pc_j0"] for s in x]
            == ["waiting"] * 5 + ["s0", "s1", "s2"] + ["failed"] * 5,
            "sender",
        )
        require(
            all(
                s[h[j]] == ("TRUE" if bit == "1" and i >= 11 + pos else "FALSE")
                for pos, (j, bit) in enumerate(zip((r, w), code, strict=True))
                for i, s in enumerate(x)
            ),
            "receipts",
        )
        require(
            kind
            == ("gain" if code[1] == "1" else "plain" if code[0] == "1" else "missing"),
            "end",
        )
        if paths:
            a, b, _ = paths["11"]
            require(x[:11] == a[:11] and u[:10] == b[:10], "prefix")
            require(
                all(
                    u[10 + i]
                    == dict(
                        b[10 + i], operation_success="TRUE" if v == "1" else "FALSE"
                    )
                    for i, v in enumerate(code)
                ),
                "only outcomes",
            )
        paths[code] = (x, u, kind)
    require(
        paths["11"][0][:12] == paths["10"][0][:12]
        and paths["01"][0][:12] == paths["00"][0][:12],
        "second decision",
    )
    return config, paths


STYLE = """
*{box-sizing:border-box}body{background:#f5f5ef;color:#172e36;margin:0;font:16px/1.6 system-ui,sans-serif}main{max-width:1050px;padding:36px 28px;margin:auto}
header{color:#426a68;font-size:14px;font-weight:700;letter-spacing:.06em}h1{font-size:clamp(24px,3.25vw,34px);margin:8px 0}
p{margin:8px 0 16px}section,details{border:1px solid #c7d5d4;border-radius:10px;background:white;margin:12px 0}
section{padding:20px}ol{margin:0;padding:0;display:grid;grid-template-columns:repeat(3,1fr);gap:30px;list-style:none}
li{background:#eaf2f2;padding:12px 16px;position:relative;border-radius:7px}li:not(:last-child):after{content:'→';position:absolute;right:-24px;top:30%;font-size:20px}
b,small{display:block}small,summary{color:#355767}h2{font-size:19px;margin:16px 0 8px}input{accent-color:#21635d;margin:4px 6px}
label{display:inline-block;cursor:pointer;padding:6px 10px 6px 4px;border-radius:4px}label:has(:checked){background:#dcebe8}fieldset{border:0;margin:0;padding:0}fieldset+fieldset{margin-top:4px}
fieldset span{display:inline-block;font-weight:650;width:124px}table{width:100%;border-collapse:collapse;text-align:left;margin-top:14px;font-variant-numeric:tabular-nums}
td,th{padding:7px 12px;border-top:1px solid #d5e0dd}th{font-size:14px;color:#405961}tr td:first-child:before{content:'　'}
section:has(#r1:checked):has(#w1:checked) .c11,section:has(#r1:checked):has(#w0:checked) .c10,section:has(#r0:checked):has(#w1:checked) .c01,section:has(#r0:checked):has(#w0:checked) .c00{background:#ffe9bd;color:#623a05;font-weight:700}
tr td:first-child:before{display:inline-block;width:20px}tr:has(td){transition:background .18s}tr b{display:inline}
summary{padding:12px 18px;cursor:pointer;font-weight:600}details{overflow:auto}pre{padding:0 18px;font:13px/1.65 monospace}
@media(max-width:740px){main{padding:20px 10px}ol{grid-template-columns:1fr;gap:12px}li:not(:last-child):after{display:none}section{padding:12px}th,td{padding:5px}table{font-size:13px}fieldset span{width:100px}}
"""


def html():
    cfg, paths = load()
    body = (
        """<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>送信が失敗しても，成果物は残るか</title><style>"""
        + STYLE
        + """</style><main>
<header>GitHub Actions　／　合成例 NN-010-AF-wr-0　／　保存世代 0</header>
<h1>送信に失敗した後，誰が成果物を復元できるか</h1>
<p>外部PRの送信側には書込み権限がない．受信側の2ジョブが動き出すまで，4経路の履歴は同じ．</p>
<section><ol>
<li><small>状態 7　初回の保存</small><b>report を保存</b>中身は item0.txt</li>
<li><small>状態 8　送信終了</small><b>同名の2回目は失敗</b>最初の世代が残る</li>
<li><small>状態 10　取得直前</small><b>受信側は両方とも起動</b>失敗時の読取り側と常時の書込み側</li></ol>
<h2>取得の成否だけを切り替える</h2>"""
    )
    for key, name in [("r", "読取り側"), ("w", "書込み側")]:
        body += f'<fieldset aria-label="{name}の取得"><span>{name}の取得</span>'
        for bit, label in [("1", "成功"), ("0", "失敗")]:
            checked = " checked" if bit == "1" else ""
            body += f'<label><input type="radio" id="{key}{bit}" name="{key}"{checked}>{label}</label>'
        body += "</fieldset>"
    body += "<table><thead><tr><th>読取り側</th><th>書込み側</th><th>復元したジョブ</th><th>終了時の分類</th></tr></thead><tbody>"
    for code, (x, u, kind) in paths.items():
        roles = [
            s
            for bit, s in zip(code, ("読取り側", "書込み側"), strict=True)
            if bit == "1"
        ]
        body += (
            f'<tr class="c{code}">'
            + "".join("<td>" + ("成功" if b == "1" else "失敗") + "</td>" for b in code)
            + f"<td>{'・'.join(roles) or 'なし'}</td><td>{LABEL[kind]}</td></tr>"
        )
    body += """</tbody></table></section><p>読取り側が成功しても，書込み側が復元すれば「権限差あり」になる．実際に書き込んだか，内容を実行したかは問わない．各行はモデル上でSATで再生した経路で，発生確率は示していない．</p>"""
    for n, blob in cfg.items():
        body += f"<details><summary>{n}</summary><pre>{escape(blob.decode())}</pre></details>"
    for code, (x, u, kind) in paths.items():
        body += f"<details><summary>経路 {code}　{LABEL[kind]}　／　状態番号は0始まり，入力は次への遷移</summary><table><tr><th>状態</th><th>送信</th><th>読取り</th><th>書込み</th><th>世代0</th><th>次の操作主体</th></tr>"
        for i, s in enumerate(x):
            actor = (
                {"0": "待機", "1": "送信", "2": "書込み", "3": "読取り"}[u[i]["actor"]]
                if i < len(u)
                else "終了"
            )
            body += (
                f"<tr><td>{i}</td>"
                + "".join(
                    f"<td>{escape(s[k])}</td>"
                    for k in ("pc_j0", "pc_j2", "pc_j1", "object_0")
                )
                + f"<td>{actor}</td></tr>"
            )
        body += "</table></details>"
    return body + "</main></html>"


if __name__ == "__main__":
    page = html()
    if len(sys.argv) > 1:
        with Path(sys.argv[1]).open("x", encoding="utf-8") as out:
            out.write(page)
    print(KEY, "4 traces checked")
