"""Render the three recorded paths from archived states; the browser performs no simulation."""

import sys
from pathlib import Path

from paths501 import LABELS, D, check, encode, load, require


def explain(tag, t, row):
    x = row["states"][t]
    active = lambda key: x[key] == "TRUE"
    files = [s for i, s in enumerate("abc") if active("object_" + str(i))]
    require(len(files) <= 1, "inventory")
    last = None if not t else int(row["inputs"][t - 1]["actor"]) - 1
    action = "全ジョブが開始待ち"
    if last is not None:
        p = x[f"pc_j{last}"]
        if last < 4:
            j = "abcd"[last]
            if p == "s0":
                action = f"{j} が起動"
            elif p == "s1":
                action = (
                    f"{j} が旧版を削除"
                    if tag != "atomic" and j == "b" and active("artifact_pending_j1_s1")
                    else f"{j} が {j}.txt を準備"
                )
            elif active(f"object_{last}"):
                action = f"{j} が " + (
                    "report を保存"
                    if j == "d"
                    else "side を上書き"
                    if j == "b" and tag == "atomic"
                    else "side を保存"
                )
            else:
                action = f"{j} の保存失敗を許容" if p == "done" else f"{j} が保存に失敗"
        else:
            j = "読取り側" if last == 4 else "書込み側"
            action = (
                j
                + {"skipped": "をスキップ", "s0": "が起動", "done": "が report を復元"}[
                    p
                ]
            )
    states = [x[f"pc_j{i}"] for i in range(4)]
    status = (
        "進行中"
        if not set(states) <= {"failed", "done"}
        else "失敗"
        if "failed" in states
        else "成功"
    )
    target = "未復元"
    if t >= row["route"][-1]:
        target = "書込み側" if row["target"] == "TRUE" else "読取り側"
    return [
        action,
        "d.txt" if active("object_3") else "なし",
        files[0] + ".txt" if files else "なし",
        status,
        target,
        *[x[f"pc_j{i}"] for i in range(6)],
    ]


def make():
    src = load(D / "paths.json.gz")
    check(src)
    panel = [
        [explain(tag, t, src[tag]) for t in range(len(src[tag]["states"]))]
        for tag in LABELS
    ]
    require(
        panel[1][:10] == panel[2][:10]
        and panel[1][10] != panel[2][10]
        and panel[1][-1][4] != panel[2][-1][4],
        "comparison",
    )
    data = encode(panel).decode().replace("<", r"\u003c")
    return PAGE.replace("RECORDS", data)


PAGE = """<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>取得しないメモが報告書の復元先を変える</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f5f6f3;color:#1b3137;font:16px/1.68 -apple-system,"Hiragino Sans",sans-serif}
main{width:min(1100px,96vw);padding:30px 18px;margin:auto}header{color:#345863;font-weight:650;font-size:14px;letter-spacing:.12em}
h1{font-size:clamp(25px,3.1vw,36px);margin:8px 0 6px;line-height:1.4}p{margin:4px 0 13px}
code,.mono,td{font-family:ui-monospace,monospace;font-variant-numeric:tabular-nums}
code{background:#e6ecec;padding:1px 5px;border-radius:4px}
.path{padding:13px 18px;background:#132f3a;color:white;border-radius:8px;display:flex;align-items:center;justify-content:space-between;gap:15px;flex-wrap:wrap}
.path b{font-size:18px;color:#aee7d6}.path small{font-size:14px;color:#c2d6db}
nav,.timeline,.controls{display:flex;align-items:center;flex-wrap:wrap;gap:7px}
nav{margin:16px 0 12px}button{font:inherit;border:1px solid #b8c8ca;background:#fff;color:#183949;padding:6px 14px;border-radius:6px;cursor:pointer;font-weight:600;font-size:14px}
button:hover{border-color:#135e62}button[aria-pressed=true]{background:#03675e;color:white;border-color:#03675e}
button:disabled{opacity:.45;cursor:default}input{flex:1;accent-color:#00655c;min-width:96px}output{font-variant-numeric:tabular-nums;font-weight:650;min-width:8em}
.cards{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin:10px 0 16px}
article{background:white;padding:14px 18px;border:1px solid #d4ddda;border-top:4px solid #b06231;border-radius:9px}article+article{border-top-color:#116d6c}
article h2{font-size:18px;margin:0 0 8px}
.event{display:flex;align-items:center;background:#f4f6f6;padding:9px;font-size:17px;font-weight:650}
.event span{font-size:14px;margin-right:12px;color:#516c76}
dl{display:grid;grid-template-columns:minmax(88px,1fr) minmax(70px,1fr) minmax(88px,1fr) minmax(70px,1fr);font-size:15px;align-items:center;margin:9px 0 2px;row-gap:5px}
dt{color:#49646f;font-size:14px}dd{margin:0;font-weight:650}dd.alert{color:#974422}dd.ok{color:#065e57}
footer,summary,small{font-size:14px;color:#455d64}footer{border-top:1px solid #ccd5d6;padding:12px 0}summary{cursor:pointer}
.controls{margin:9px 0 10px}#note{padding:9px 12px;background:#fff5df;border-left:4px solid #b06231;font-weight:550}
details{margin:16px 0;overflow:auto}table{border-collapse:collapse;background:white;width:100%;font-size:13px}th,td{text-align:left;border:1px solid #dce4e3;padding:4px 9px}
tr.here{background:#daeae9}td:nth-child(2){font-family:inherit;white-space:nowrap}
@media(max-width:850px){.cards{grid-template-columns:1fr}main{padding:20px 8px}article{padding:10px}dl{grid-template-columns:1fr 1fr}#note{font-size:14px}.path{gap:4px}.timeline button{padding:5px 9px}output{min-width:6em}}
@media print{button,input{display:none}main{width:100%}}
</style>
<main><header>CI/CD パイプラインにおける信頼境界違反の形式的検証</header>
<h1>取得しないメモが，報告書の復元先を変える</h1>
<p>外部PRで d が報告書 <code>report</code> を保存する．その後，a，b，c が同名のメモ <code>side</code> を保存する．<br>
b だけが上書きでき，保存に失敗してもジョブは成功扱いになる．受信側が取得するのは報告書だけである．</p>
<div class="path"><div>送信が成功　→　<b>読取り側が復元</b></div><div>送信が失敗　→　<b>書込み側が復元</b></div><small>d は書込み権限なし</small></div>
<nav aria-label="比較対象"><button id="split">削除後の順序を比較</button><button id="atomic">一括の上書きと比較</button></nav>
<div class="cards" id="cards" aria-live="polite"></div>
<div class="timeline"><button id="prev" aria-label="前の遷移">←</button><input id="time" type="range" min="0" max="16" value="16" aria-label="遷移番号"><button id="next" aria-label="次の遷移">→</button><output id="count"></output></div>
<div class="controls"><button data-step="3">報告書の保存</button><button data-step="9">9　上書き</button><button data-step="10">10　次のジョブ</button><button data-step="13">13　送信結果</button><button data-step="16">復元先を確認</button></div>
<div id="note"></div>
<details><summary>状態列を照合する（各ジョブの進行位置）</summary><div id="data"></div></details>
<footer>合成YAMLで得た3経路・47遷移をNuSMVのSATで再生した．同じモデル内での分岐と，上書きの仮定を変えた比較を区別する．実サービスでの割込みや侵害の成立は確認していない．</footer>
</main>
<script>
const rows=RECORDS, titles=['一括　b が上書きしてから c','分離　b が先に作成','分離　c が先に作成'];
const by=id=>document.getElementById(id); let left=1;
function show(v){
 let t=Math.min(16,Math.max(0,Number(v)));by('time').value=t;by('count').textContent='遷移 '+t+' / 16';
 by('prev').disabled=t===0;by('next').disabled=t===16;
 by('split').setAttribute('aria-pressed',left===1);by('atomic').setAttribute('aria-pressed',left===0);
 document.querySelectorAll('[data-step]').forEach(b=>b.setAttribute('aria-pressed',+b.dataset.step===t));
 by('cards').innerHTML=[left,2].map(i=>{
 const p=Math.min(rows[i].length-1,t),r=rows[i][p];
 return '<article><h2>'+titles[i]+'</h2><div class="event"><span>'+p+(t===p?'':' 終了')+'</span>'+r[0]+'</div><dl><dt>報告書</dt><dd>'+r[1]+'</dd><dt>メモ</dt><dd>'+r[2]+'</dd><dt>送信結果</dt><dd>'+r[3]+'</dd><dt>復元先</dt><dd class="'+(r[4]==='書込み側'?'alert':'ok')+'">'+r[4]+'</dd></dl></article>';
 }).join('');
 by('note').textContent=t<=8?'この時点では，メモの保存順による違いはまだ現れていない．':t===9?(left?'ここまでは全ての状態と入力が一致する．b は a のメモを削除し，次の作成を待っている．':'一括では b のメモが作成済み．分離ではメモが一時的に存在しない．'):t<13?'報告書はどちらも同じ d.txt．次に side の名前を使えるジョブが変わる．':'左では c が失敗する．右では b が失敗するが，その失敗は許容される．この差で報告書の復元先が変わる．';
 by('data').innerHTML=[left,2].map(i=>'<h3>'+titles[i]+'</h3><table><tr><th>遷移</th><th>操作</th><th>a</th><th>b</th><th>c</th><th>d</th><th>読取り</th><th>書込み</th></tr>'+rows[i].map((r,j)=>'<tr class="'+(j===Math.min(t,rows[i].length-1)?'here':'')+'"><td>'+j+'</td><td>'+r[0]+'</td>'+r.slice(5).map(x=>'<td>'+x+'</td>').join('')+'</tr>').join('')+'</table>').join('');
}
by('split').onclick=()=>{left=1;show(by('time').value)};by('atomic').onclick=()=>{left=0;show(by('time').value)};
by('prev').onclick=()=>show(+by('time').value-1);by('next').onclick=()=>show(+by('time').value+1);by('time').oninput=e=>show(e.target.value);
document.querySelectorAll('[data-step]').forEach(b=>b.onclick=()=>show(b.dataset.step));show(16);
</script></html>"""

if __name__ == "__main__":
    page = make()
    if len(sys.argv) > 1:
        with Path(sys.argv[1]).open("x") as f:
            f.write(page)
