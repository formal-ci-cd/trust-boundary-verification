"""Build the six-case report from an audited example folder. No network or JS."""

from pathlib import Path
from html import escape
import json, sys, os

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v98"))
from inspect98 import window, examine, require

base = Path(sys.argv[1]).resolve()
os.chdir(base)
read = lambda p: json.loads(Path(p).read_text())
labels = [
    "同一リポジトリ内のPR",
    "保存stepを無効化",
    "PRのCacheをmainから取得",
    "取得stepを無効化",
    "受信側は読取りのみ",
    "受信側に書込み権限あり",
]
notes = [
    "同じリポジトリのPRでも，通常の受渡しは可能．この表は外部forkからのPRだけを対象にした．",
    "生成は実行できるが，保存stepの条件を満たさない．",
    "PR側で保存できても，この設定ではmainから同じ保存物を復元できない．",
    "保存済みでも，受信側で取得stepが実行されない．",
    "対象は復元される．受信先にcontentsの書込み権限はない．",
    "対象は復元される．受信先にcontentsの書込み権限がある．実際に書込みをしたかは問わない．",
]
keys = [
    "pr_placement_context",
    "pr_member_available",
    "pr_placement",
    "pr_placement_contents_write",
]
rows = []
items = []
for i, label in enumerate(labels):
    d = Path("examples") / str(i)
    named = read(d / "staged/answer.json")
    require(
        named["status"] == "completed-safety-only"
        and named["initial_states_nonempty"] is True,
        "BDD",
    )
    answers = [named["pr_stages"][k] for k in keys]
    ctl = read(d / "ctl/answer.json")
    require(
        ctl["initial_states_nonempty"] is True
        and ctl["ctl_initial_states_nonempty"] is True
        and ctl["exit_code"] == 0,
        "CTL",
    )
    require("mkdir -p container" in (d / "source.yml").read_text(), "prepared")
    for k, v in zip(keys, answers):
        [bit] = [z["value"] for z in ctl["properties"] if z["expression"] == "AG !" + k]
        require(
            v in ("reachable", "unreachable")
            and type(bit) is bool
            and (v == "reachable") == (not bit),
            "CTL vs safety-only",
        )
    cells = "".join(
        '<td class="yes">到達</td>' if a == "reachable" else '<td class="no">不達</td>'
        for a in answers
    )
    rows.append(f'<tr><th><a href="#case{i}">{i + 1}　{label}</a></th>{cells}</tr>')
    trace = ""
    if i >= 4:
        goal = keys[3] if i == 5 else keys[2]
        seq = examine(
            read(d / "pair.smv.map.json"),
            window((d / "ctl/verify.log").read_text(), goal),
            goal,
        )
        q = seq["timeline"]
        timeline = "".join(
            f"<tr><td>{n}</td><td>{r['source']}</td><td>{r['receiver']}</td><td>{r['member']}</td><td>{r['external']}</td><td>{r['write']}</td></tr>"
            for n, r in enumerate(q)
        )
        trace = f"<h3>通常CTLで得た反例の状態列</h3><p>状態{seq['saved']}で保存し，状態{seq['placed']}で受信先に配置した．</p><div><table><thead><tr><th>状態</th><th>生成側PC</th><th>受信側PC</th><th>保存済み</th><th>復元済み</th><th>権限付き復元</th></tr></thead><tbody>{timeline}</tbody></table></div>"
    print(i, answers)
    links = "　".join(
        f'<a href="examples/{i}/{name}">{text}</a>'
        for name, text in [
            ("staged/answer.json", "判定JSON"),
            ("pair.smv", "SMV"),
            ("pair.smv.map.json", "対応表"),
            ("staged/check.log", "後向きBDDログ"),
            ("ctl/verify.log", "通常CTLログ"),
        ]
    )
    code = "".join(
        f"<details><summary>{title}</summary><pre>{escape((d / name).read_text())}</pre></details>"
        for name, title in [
            ("source.yml", "生成側のYAML"),
            ("reader.yml", "受信側のYAML"),
            ("settings.json", "シナリオ"),
        ]
    )
    items.append(
        f'<section id="case{i}"><h2>{i + 1}　{label}</h2><p>{notes[i]}</p>{trace}{code}<p>{links}</p><a href="#start">↑ 比較表に戻る</a></section>'
    )
style = """*{box-sizing:border-box}body{font:16px/1.75 system-ui,sans-serif;margin:auto;padding:4vw 5vw;max-width:1160px;background:#f9fafb;color:#132a3f}h1{font-size:clamp(25px,3vw,36px);line-height:1.4}h2{font-size:22px}h3{font-size:17px;color:#155c68}a{color:#075e76;text-underline-offset:.2em}div,pre{overflow:auto}small{letter-spacing:.07em;color:#146275;font-weight:bold}table{width:100%;white-space:nowrap;background:white;border-collapse:collapse}td,th{border-bottom:1px solid #ccd9de;padding:.65em .75em;text-align:center;font-variant-numeric:tabular-nums}thead{color:white;background:#1d445a}th:first-child{text-align:left}td.yes{font-weight:bold;color:#036951;background:#e1f5eb}td.no{color:#5b6672}section{margin-top:40px;border-top:3px solid #157080;padding-top:10px}summary{font-weight:600;cursor:pointer}details{border-bottom:1px solid #dbe3ea;padding:.55em .1em}pre{background:#142e42;color:#ecf8fe;padding:20px;font-size:14px}aside{margin:18px 0;color:#3d5468;font-size:14px}p{max-width:52em}@media print{section{break-inside:avoid}body{padding:0;font-size:12px}}"""
html = (
    '<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>外部PRからの復元を6例で比較する</title><style>'
    + style
    + '</style><body id="start"><small>CI/CDパイプラインにおける信頼境界違反の形式的検証　｜　合成例6件　｜　親ディレクトリの作成を明示</small><h1>外部PRで保存したファイルは，どこまで届くか</h1><p>例5と例6は，復元先の書込み権限だけが異なる．どちらもファイルは届く．「復元した」「権限がある」「実際に利用した」を区別する．</p><div><table><thead><tr><th>合成入力</th><th>外部PR</th><th>その由来の保存</th><th>復元</th><th>権限付き復元</th></tr></thead><tbody>'
    + "".join(rows)
    + "</tbody></table></div><aside>行名を選ぶと，YAMLと検査結果を確認できる．不達は与えたモデル内の判断．権限は受信jobのcontents書込みを指す．実際の操作・被害は検査していない．</aside><p>後向きBDDでは対象をsample.txtに固定し，Artifactはアップロード入力の存在を仮定した．各例で通常CTLの結果とも照合した．この6例では4段階の回答は一致した．生成側では親ディレクトリを作成してから書き込む．</p>"
    + "".join(items)
    + "<aside>検査環境　NuSMV 2.7.0　｜　合成入力　｜　保存・受信と実効権限を検査</aside></body></html>"
)
with Path("index.html").open("x") as page:
    page.write(html)
