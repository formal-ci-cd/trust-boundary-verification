"""Static offline viewer. Every transition comes from a checked trace; no workflow simulation."""

import json
import sys
from pathlib import Path

from matched525 import MODES, D, V, check, expand, group, load, require, schedule


def display(tag, record, edges, fixed, observed, possible):
    send, owner, rev = schedule(edges, fixed)
    xs = expand(record["states"])
    events = []
    for state, act in zip(xs[1:], send, strict=True):
        i = int(act["actor"]) - 1
        live = [j for j in range(9) if state["object_" + str(j)] == "TRUE"]
        require(len(live) <= 1, tag)
        p = state["pc_j" + str(i)]
        if state.get(f"artifact_pending_j{i}_s1") == "TRUE":
            p = "pending"
        events.append([i, p, live[0] if live else -1])
    endings = []
    for mode in MODES:
        row = record["branches"][mode]
        end = expand(row["tail"])[-1]
        receipts = [
            i for i in range(9) if end[f"object_receipt_{9 + i}_pr_restored"] == "TRUE"
        ]
        require(receipts == ([owner] if mode != "skip" else []), tag)
        answers = observed[tag + "-" + mode]["positive"]
        require(
            answers["no_failure_receipt"] == bool(receipts)
            and answers["no_pr_artifact_boundary"] == (mode == "base"),
            tag,
        )
        endings.append(
            [receipts[0] if receipts else -1, answers["no_pr_artifact_boundary"]]
        )
    [mask] = [m for s, p, m in possible[tag] if s == 0 and p == 4]
    require(mask in (1, 4, 5) and (owner == 0) == bool(mask & 1) and len(rev) == 3, tag)
    return [edges, events, endings, mask]


def build():
    rows = {}
    possible = load(V / "v523/rows.json.gz")
    for g in ("pilot", "rest"):
        doc = load(D / (g + ".json.gz"))
        check(g, doc)
        obs = load(V / f"v524/{g}.json.gz")["rows"]
        for n, (e, f) in group(g).items():
            require(n not in rows, n)
            rows[n] = display(n, doc["rows"][n], e, f, obs, possible)
    keys = sorted({key.split("-")[0] for key in rows})
    require(
        len(keys) == 317
        and len(rows) == 634
        and "0124" in keys
        and all(k + "-" + f in rows for k in keys for f in ("free", "always")),
        "cohort",
    )
    return PAGE.replace("__DATA__", json.dumps([keys, rows], separators=(",", ":")))


PAGE = """<!doctype html>
<html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>同じ報告書を誰が復元したか</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f4f5f2;color:#192e39;font-family:-apple-system,BlinkMacSystemFont,'Hiragino Sans',sans-serif;font-size:15px;line-height:1.6}
main{max-width:1140px;margin:auto;padding:26px 34px 46px}.sub{font-size:13px;font-weight:650;color:#4b6571;letter-spacing:.06em}
h1,h2,p{margin:0}h1{font-size:clamp(22px,3.2vw,34px);letter-spacing:.01em;margin:4px 0}h2{font-size:18px}.small,footer{font-size:13px;color:#526571}header{margin-bottom:18px}
section{border:1px solid #d6deda;border-radius:13px;background:white;margin-top:14px;padding:18px 22px}
button,select{font:inherit;color:inherit;background:white;border:1px solid #c5d0cf;border-radius:7px;padding:6px 12px;cursor:pointer}button:hover,select:hover{background:#eff5f5}button[aria-pressed=true]{background:#173448;color:white;border-color:#173448}
button:disabled{color:#99a4ac;cursor:default}button:focus-visible,select:focus-visible,input:focus-visible{outline:3px solid #d58e2d;outline-offset:2px}
.flex{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.split{display:flex;justify-content:space-between;gap:14px;flex-wrap:wrap;align-items:center}
label{font-weight:600}.rules{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin:13px 0}
.rule{background:#f0f3f6;border-radius:6px;padding:7px 12px;font-size:14px}.rule b{color:#286377}.rule.live{background:#e5f3ec}
#scope{font-size:15px;border-left:4px solid #206c67;padding-left:12px}#scope b{color:#135d5b}
#action{font-weight:650}#owner{color:#145e58;font-weight:700}#counter{font-variant-numeric:tabular-nums;font-weight:700}
.jobs{display:grid;grid-template-columns:repeat(9,1fr);gap:6px;margin:15px 0 11px}.job{border:1px solid #d7e1dd;padding:6px 3px;text-align:center;border-radius:7px;background:#f7f9fa}
.job strong{display:block;font-size:17px}.job span{font-size:13px}.job.pending{background:#fdf2ce}.job.done{background:#dff1eb}.job.failed{background:#fbece7}.job.skipped{color:#596673}.job.current{outline:2px solid #214955;outline-offset:1px}
input[type=range]{flex:1;accent-color:#185e61;min-width:80px;margin:0 10px}.line{margin:10px 0}.cards{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin:12px 0 10px}
article{border-radius:9px;padding:12px 16px;background:#f2f6f7;border-top:4px solid #668496}.danger{background:#fff1e9;border-color:#ce5c24}.good{background:#ecf6ef;border-color:#39755b}article h3{font-size:15px;margin:0}article strong{font-size:20px;display:block;line-height:1.45;margin:5px 0}article .small{font-family:ui-monospace,monospace;font-size:13px}.danger strong{color:#913d15}.good strong{color:#185645}
footer{margin-top:16px}#result{font-weight:600}details{margin-top:14px}summary{cursor:pointer;font-weight:600}
@media(max-width:760px){main{padding:14px}section{padding:14px}.rules{grid-template-columns:repeat(2,1fr)}.jobs{grid-template-columns:repeat(3,1fr)}.cards{grid-template-columns:1fr}article strong{font-size:18px}button,select{font-size:14px;padding:6px 9px}}
</style>
<main>
<header><div class="sub">GitHub Actions　／　Artifact の受渡し　・　第524〜525回</div>
<h1>書込み権限を外すと，報告書は届かなくなるか</h1>
<p>同じ送信経路を固定し，失敗時の受信ジョブだけを変えた3本の実行を比べます．</p></header>
<section>
<div class="split"><div class="flex"><label for="shape">後続が待つ相手</label><select id="shape"></select></div>
<div class="flex" role="group" aria-label="削除条件"><button id="free">削除の成否は自由</button><button id="always">削除を実行</button></div></div>
<div class="rules" id="rules"></div>
<p id="scope"></p>
</section>
<section>
<div class="split"><h2>1　同名の report を保存する</h2><div class="flex"><button id="start">開始</button><button id="anchor">a の保存直後</button><button id="last">送信終了</button></div></div>
<div class="jobs" id="jobs"></div>
<div class="split" aria-live="polite"><span id="action"></span><span id="owner"></span></div>
<div class="flex line"><button id="prev" aria-label="1遷移前">←</button><input type="range" min="0" id="t" aria-label="送信側の遷移"><button id="next" aria-label="1遷移後">→</button><span id="counter"></span></div>
<p class="small">a は通常保存，b と c は上書きです．「作成待ち」は削除を試し終えて，作成にはまだ進んでいない状態です．</p>
</section>
<section>
<h2>2　この経路を最後まで進めると，どの版が届くか</h2>
<p class="small">上の時点にかかわらず，以下には終端での結果を表示します．全 b が衝突し，送信が失敗した経路です．</p>
<div class="cards" id="cards"></div>
<p id="result"></p>
</section>
<footer>有限モデルでの受渡しを検査しています．復元した内容の実行や侵害の成立は示していません．
<details><summary>この比較の読み方</summary>
<p>送信側は全て読取り権限です．外部PRに由来する同一世代を，保存元にはない contents 書込み権限で別の実行が復元すると，ここでのポリシーに違反します．成功側の受信者は全条件で同じです．</p>
<p>317構造×削除2条件を収録しました．上段は a 保存時点で4件の b が作成待ちのときの終了集合です．中段と下段には，SATで再生した経路を表示します．削除の成否が自由な場合は，この経路では削除しない選択を固定しています．選択肢の英数字はデータを照合するための構造番号です．</p>
</details></footer>
</main>
<script>
const [keys,rows]=__DATA__, el=id=>document.getElementById(id);
const ids=['a','b1','b2','b3','b4','c1','c2','c3','c4'];
const label={waiting:'待機',s0:'起動',s1:'準備済み',pending:'作成待ち',done:'保存成功',failed:'保存失敗',skipped:'スキップ'};
let mode='free',at=15;
for(const k of keys){const o=new Option(k,k);el('shape').add(o)}
el('shape').value='0124';
function render(t){
 const [edges,events,ends,mask]=rows[el('shape').value+'-'+mode];at=Math.min(Math.max(0,+t),events.length);
 for(const m of ['free','always'])el(m).setAttribute('aria-pressed',m===mode);
 el('rules').innerHTML=edges.map((e,i)=>'<div class="rule '+(e?'':'live')+'"><b>c'+(i+1)+'</b> は '+['a',...ids.slice(1,5).filter((b,j)=>e&(1<<j))].join('，')+' を待つ</div>').join('');
 el('scope').innerHTML='<b>元の受信条件で a を保存した時点</b>　'+({1:'終了するなら，a の版は必ず書込み側に届きます．',4:'a の版は届きません．後続が別の版に置き換えます．',5:'a の版が書込み側に届く経路と，届かない経路の両方があります．'})[mask];
 const states=ids.map(_=>'waiting');for(const [j,s] of events.slice(0,at))states[j]=s;
 const [job,state,live]=at?events[at-1]:[-1,'waiting',-1];
 el('jobs').innerHTML=ids.map((v,i)=>'<div class="job '+states[i]+(job===i?' current':'')+'"><strong>'+v+'</strong><span>'+label[states[i]]+'</span></div>').join('');
 el('action').textContent=at?ids[job]+'　'+({s0:'ジョブを開始',s1:'送信するファイルを準備',pending:'削除の段階を終え，作成を待つ',done:'report を保存',failed:'同じ名前が残っているため保存に失敗',skipped:'先行ジョブの失敗によりスキップ'})[state]:'全ジョブが待機中';
 el('owner').textContent='現在の在庫　'+(live<0?'なし':ids[live]+' の版');
 el('counter').textContent=at+' / '+events.length+' 遷移';el('t').max=events.length;el('t').value=at;
 el('prev').disabled=!at;el('next').disabled=at===events.length;
 el('cards').innerHTML=ends.map(([owner,gain],i)=>'<article class="'+(gain?'danger':owner<0?'':'good')+'"><h3>'+['元のまま','書込み権限を外す','失敗時に受け取らない'][i]+'</h3><div class="small">'+['contents: write','contents: read','if: false'][i]+'</div><strong>'+(owner<0?'復元なし':ids[owner]+' の版を復元')+'</strong>'+(gain?'権限差あり':owner<0?'受信をスキップ':'権限差なし')+'</article>').join('');
 el('result').textContent='権限を外しても，'+ids[ends[0][0]]+' の版は届きます．'+(ends[0][0]?'同じ名前でも，a が保存した版とは異なります．':'この経路では a の版が残ります．');
}
el('t').oninput=e=>render(e.target.value);el('prev').onclick=()=>render(at-1);el('next').onclick=()=>render(at+1);
el('shape').onchange=()=>render(15);el('start').onclick=()=>render(0);el('anchor').onclick=()=>render(15);el('last').onclick=()=>render(100);
for(const m of ['free','always'])el(m).onclick=()=>{mode=m;render(at)};render(15);
</script></html>"""

if __name__ == "__main__":
    html = build()
    if len(sys.argv) > 1:
        with Path(sys.argv[1]).open("x") as f:
            f.write(html)
