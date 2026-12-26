"""Build a standalone explanation of the five SAT-checked paths. Use only fixed synthetic records."""

import gzip
import sys
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory

from branches466 import NAMES, D, encode, normalize, read, require, sha
from replay427 import xml


def evidence():
    sample = read((D / "pilot.json").read_bytes())["rows"]
    files = read(gzip.decompress((D / "examples.json.gz").read_bytes()))
    arms = []
    for k, (pin, size, cut, root, history, probe, h0, h1, paths) in sorted(
        sample.items()
    ):
        full, extra, m = (
            files[k + "/" + n].encode()
            for n in ("full.json", "probe.json", "full.smv.map.json")
        )
        require(sha(full) == h0 and sha(extra) == h1, "source hashes")
        model = read(m)
        [w] = read(full)["witnesses"]
        x, u, _ = normalize(w["states"], model)
        require(
            len(x[cut]) == size
            and sha(encode(x[cut])) == root
            and sha(encode([x[: cut + 1], u[:cut]])) == history,
            "entry",
        )
        require(
            x[cut]["object_0"] == "TRUE" and x[cut - 1]["object_0"] == "FALSE", "save"
        )
        tests = read(extra)
        answer = {v["expression"]: not v["value"] for v in tests["properties"]}
        require(len(answer) == 4 and answer["AG !tbv_entry"], "domain")
        starts = x[cut].get("artifact_pending_j1_s1", "FALSE") == "TRUE"
        require(starts == (set(paths) == {"G"}), "pending")
        matched = {}
        for code, name in NAMES.items():
            expr = f"AG !(tbv_entry & EF delivery_object_0_{name})"
            require(answer[expr] == (code in paths), expr)
            if not answer[expr]:
                continue
            [end] = [a for a in tests["witnesses"] if a["property"] == expr]
            states, actions, _ = normalize(end["states"], model)
            pos = states.index(x[cut])
            xs = x[:cut] + states[pos:]
            us = u[:cut] + actions[pos:]
            count, digest, _ = paths[code]
            with TemporaryDirectory() as folder:
                tmp = Path(folder) / "path.xml"
                xml(tmp, xs, us)
                require(
                    len(us) == count and sha(tmp.read_bytes()) == digest, "SAT input"
                )
            require(
                xs[-1]["pc_j3" if code == "G" else "pc_j2"] == "done"
                and xs[-1]["object_0" if code == "G" else "object_1"] == "TRUE",
                "result",
            )
            matched[code] = xs
        arms.append((size, cut, len(u), matched))
    require(len(arms) == 3 and sum(len(a[-1]) for a in arms) == 5, "scope")
    return arms


STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f4f5f1;color:#142f39;font:16px/1.6 system-ui,sans-serif}main{max-width:1050px;padding:32px 32px 60px;margin:auto}
h1,h2,p{margin:0 0 12px}h1{font-size:clamp(25px,3.2vw,36px);letter-spacing:.012em}h2{font-size:19px}header,small{color:#45606a;font-size:14px}header{font-weight:650;margin-bottom:8px}
.tabs{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin:22px 0 14px}
label{cursor:pointer;border-radius:8px;background:#fff;padding:14px;border:1px solid #c3d0ce;font-weight:650;display:block}
label:has(input:checked){background:#18494a;color:#fff;border-color:#18494a}
label small{display:block;margin-left:22px;color:inherit;font-weight:400}input{margin:0 8px 0 0;accent-color:#84e2cd}
section{display:none;background:#fff;border:1px solid #c3d0ce;border-radius:12px;padding:20px 24px;margin-bottom:18px}
main:has(#s0:checked) .case0,main:has(#s1:checked) .case1,main:has(#s2:checked) .case2{display:block}
.flow{display:grid;grid-template-columns:1fr 26px 1.25fr 26px 1.25fr;align-items:center;text-align:center;margin:10px 0 18px}
.flow div{background:#eaf0f1;border-radius:8px;padding:13px 6px}.flow div.check{background:#ffedbe}
.flow b,.flow small{display:block}span.arrow{font-size:22px}table{border-collapse:collapse;text-align:left;width:100%;font-size:15px;margin:8px 0}
th,td{padding:8px 12px;border-top:1px solid #dae1de}th{font-size:13px;color:#42595c}
strong{color:#903b1a}em{font-style:normal;font-weight:bold;color:#156453}
summary{cursor:pointer;color:#204e64;padding:9px 0;font-weight:600}details{overflow:auto}code{font-size:14px}aside{background:#e6eeea;border-radius:9px;padding:14px 19px}
@media(max-width:750px){main{padding:18px 12px}.tabs{grid-template-columns:1fr}section{padding:12px}.flow{grid-template-columns:1fr}.arrow{transform:rotate(90deg)}th,td{padding:6px 3px}table{font-size:13px}}
@media print{section{display:block;break-inside:avoid}.tabs{display:none}}
"""


def build():
    body = (
        """<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>保存した瞬間の選択肢</title><style>"""
        + STYLE
        + """</style><main>
<header>CI/CDパイプラインにおける信頼境界違反の形式的検証　／　合成例</header>
<h1>保存した時点で，復元先は決まっていたか</h1>
<p>外部PRで a と b が同じ名前の成果物 <code>report</code> を保存する．a は通常保存，b は上書き．<br>送信成功時は読取り側，送信失敗時は書込み側が復元する．ここでは <b>a.txt を含む世代0</b> を追う．</p>
<div class="tabs" role="group" aria-label="上書きと保存の順序">"""
    )
    titles = [
        ("一括で上書き", "a が先に保存"),
        ("分離して上書き", "b が先に削除を試行"),
        ("分離して上書き", "a が先に保存"),
    ]
    for j, (title, sub) in enumerate(titles):
        body += (
            f'<label><input type="radio" name="case" id="s{j}"'
            + (" checked" if j == 1 else "")
            + f">{title}<small>{sub}</small></label>"
        )
    body += "</div>"
    for j, (size, cut, depth, branches) in enumerate(evidence()):
        lone = j == 1
        reason = (
            "b は削除段階を終えているため，次にできるのは作成だけ．保存名が衝突し，送信は失敗する．"
            if lone
            else "b の上書きはこれから．削除の成否によって，残る世代も送信結果も異なる．"
        )
        body += f'<section class="case{j}"><h2>{titles[j][0]}　／　{titles[j][1]}</h2>'
        left = "空きに対して削除を試行" if lone else "b はまだ開始前"
        right = "b の作成のみ" if lone else "b の削除と作成"
        body += f'<div class="flow"><div><small>保存より前</small><b>{left}</b></div><span class="arrow">→</span><div class="check"><small>状態 {cut}　ここを固定</small><b>a が世代0を保存</b></div><span class="arrow">→</span><div><small>残る保存操作</small><b>{right}</b></div></div>'
        body += f"<p>{reason}</p><table><tr><th>終了時の復元</th><th>この状態から</th><th>確認した経路</th></tr>"
        for key, label, desc in [
            ("G", "世代0を強い権限で復元", "送信失敗 → 書込み側が a.txt を取得"),
            ("P", "世代0を権限差なしで復元", ""),
            ("M", "世代0を復元しない", "送信成功 → 読取り側が b.txt を取得"),
        ]:
            verdict = "<em>可能</em>" if key in branches else "不可能"
            detail = desc if key in branches else "該当経路なし"
            body += f"<tr><td>{label}</td><td>{verdict}</td><td>{detail}</td></tr>"
        takeaway = (
            "終了するなら，権限差を伴う復元しか残らない．"
            if lone
            else "権限差を伴う復元と，別の世代を取得する終了を選べる．"
        )
        body += f"</table><p><strong>{takeaway}</strong></p><small>初期状態を0とする．初期定数を含む{size}変数を固定し，終了ごとにCTLで再検査した．</small>"
        for code, states in branches.items():
            label = "書込み側が世代0を取得" if code == "G" else "読取り側が世代1を取得"
            body += f"<details><summary>再生した経路　{label}（{len(states) - 1}遷移）</summary><table><tr><th>状態</th><th>a</th><th>b</th><th>保存中の版</th><th>読取り側</th><th>書込み側</th></tr>"
            for t, s in enumerate(states):
                live = (
                    "世代0"
                    if s["object_0"] == "TRUE"
                    else "世代1"
                    if s["object_1"] == "TRUE"
                    else "なし"
                )
                cells = [str(t), s["pc_j0"], s["pc_j1"], live, s["pc_j2"], s["pc_j3"]]
                body += (
                    ('<tr style="background:#ffedbe">' if t == cut else "<tr>")
                    + "".join(f"<td>{escape(v)}</td>" for v in cells)
                    + "</tr>"
                )
            body += "</table></details>"
        body += "</section>"
    return (
        body
        + """<aside><b>従来の43問は，一括と分離で全て一致した．</b> 両方で権限差を伴う復元が可能でも，分離した場合に限り，他の終わり方が残っていない保存直後の状態がある．</aside><p><small>通常操作の成功を仮定し，上書き時の削除結果には両方を許す．無限に待機する実行を除いた終了時の分類で，必ず終了することや実サービスでの発生を示さない．</small></p></main></html>"""
    )


if __name__ == "__main__":
    html = build()
    require(html.count("<table>") == html.count("</table>") == 8, "tables")
    if len(sys.argv) == 2:
        with Path(sys.argv[1]).open("x", encoding="utf-8") as f:
            f.write(html)
    print("3 checkpoints; 5 replay inputs reconstructed")
