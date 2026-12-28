'use strict';
(() => {
const $=id=>document.getElementById(id);
const el=(tag,text,cls)=>{
  const item=document.createElement(tag);
  if(text!==undefined)item.textContent=text;
  if(cls)item.className=cls;
  return item;
};
const btn=(title,fn,cls)=>{const b=el('button',title,cls);b.onclick=fn;return b};
const option=(name,val)=>new Option(name,val);
const pressed=(b,on)=>b.setAttribute('aria-pressed',String(on));
const paths={
 upload:'M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5',
 settings:'M3 7h5m4 0h9M8 4h4v6H8zM3 17h10m4 0h4m-8-3h4v6h-4z',
 play:'M6 4v16l13-8z',edit:'M4 20l1-5L16 4l4 4-11 11zM14 6l4 4',
 download:'M12 3v13m-5-5 5 5 5-5M4 17v3h16v-3',copy:'M8 8h12v13H8zM4 16V3h11',
 left:'m15 5-7 7 7 7',right:'m9 5 7 7-7 7',
 bad:'M12 3 2 21h20zM12 10v4m0 3v.2',ok:'M4 12l5 5L20 6'
};
function icon(name){
 const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg'),p=document.createElementNS(ns,'path');
 for(const [k,v] of Object.entries({width:16,height:16,viewBox:'0 0 24 24',fill:'none',stroke:'currentColor','stroke-width':1.8,'stroke-linecap':'round','stroke-linejoin':'round','aria-hidden':'true'}))svg.setAttribute(k,v);
 p.setAttribute('d',paths[name]);svg.append(p);return svg;
}
document.querySelectorAll('[data-icon]').forEach(i=>i.append(icon(i.dataset.icon)));
let presets=[], files=[], scenario={}, currentFile=0, view=null, verdict=null, trace=null;
let model=Rules.index(''), current=0, codeKey='', detailed=false, diffMode='changed', activeNode=null;
let running='', generation=0, processing=false, checkId='', pathId='', property='', seconds=30, selected='';
let failedId='', failedStage='', currentSearch=-1;
const states=()=>trace?.witnesses?.[0]?.states||[];
const frame=()=>states()[current];
const jobUrl=id=>'/api/jobs/'+id;
const fileUrl=(id,n)=>jobUrl(id)+'/artifacts/'+n+'?download=1';
const sleep=ms=>new Promise(done=>setTimeout(done,ms));
async function api(path,data){
 const res=await fetch(path,data===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
 const j=await res.json();
 if(!res.ok)throw Error(j.error||res.statusText);
 return j;
}
function report(message,kind=''){
 const b=$('verdict');b.dataset.result=kind;b.textContent=message;
 if(kind==='ok'||kind==='bad')b.prepend(icon(kind));
}
function note(msg=''){$('notice').textContent=msg;$('notice').hidden=!msg}
function busy(on){
 processing=on;
 for(const id of ['preset','run','import','edit','settings'])$(id).disabled=on;
 $('stop').hidden=!on;$('run').hidden=on;
}
async function execute(kind,data,g){
 const {id}=await api('/api/'+kind,data);
 if(g!==generation){await api(jobUrl(id)+'/cancel',{});throw Error('中断')}
 running=id;
 for(;;){
  const job=await api(jobUrl(id));
  if(g!==generation)throw Error('中断');
  if(job.status==='completed'){running='';return [id,job.result]}
  if(['failed','cancelled'].includes(job.status)){failedId=id;failedStage=kind;running='';throw Error(job.error||'解析を中断しました')}
  await sleep(220);
 }
}
function clear(){
 view=trace=verdict=null;codeKey=property=pathId=checkId=failedId='';model=Rules.index('');current=0;
 currentFile=0;activeNode=null;detailed=false;diffMode='changed';$('filter').value='';$('search').value='';
 $('scope').hidden=true;$('formula').textContent='';$('pathkind').textContent='';$('stats').textContent='';
 $('download').hidden=true;$('diagram').href='/classic';note();render();
}
function finishStatus(){
 if(!Rules.verified(verdict)){
  report(verdict?.status==='completed-no-modeled-shared-object'?'保存候補なし・未判定':'未判定','wait');
  note('NuSMV の検査が確定していません．状態：'+verdict?.status+'．診断・ログを確認してください．');
  return;
 }
 const ok=verdict.properties[0].value, isB=property==='no_pr_artifact_boundary';
 report(isB?(ok?'モデル内で違反に不達':'モデル内で違反に到達'):(ok?'検査式が成立':'検査式に反例あり'),ok?'ok':'bad');
 $('formula').textContent=verdict.properties[0].expression+' = '+String(ok).toUpperCase();
}
async function run(){
 if(processing||!files.length)return;
 const g=++generation;busy(true);clear();report('Rust で SMV に変換中','busy');
 try {
  const [id,v]=await execute('compile',{files,scenario},g);
  if(g!==generation)return;
  view=v;const url=fileUrl(id,'model.smv');
  $('download').href=url;$('download').hidden=false;
  const res=await fetch(url);
  if(!res.ok)throw Error('SMV を取得できません');
  if(+res.headers.get('Content-Length')>32*1024*1024){
    await res.body?.cancel();note('32 MiBを超えるモデルはダウンロードで確認できます．');
  }else{
    const text=await res.text();
    if(g!==generation)return;
    model=Rules.index(text);
  }
  const m=v.manifest, d=m.ir.diagnostics;
  $('stats').textContent=v.jobs.length+' jobs　/　'+m.objects.length+' 保存候補　/　'+model.lines.length.toLocaleString()+' 行の SMV';
  $('scope').hidden=!d.length;$('scope').textContent='条件・診断 '+d.length+' 件';
  property=selected||m.primary_property;
  codeKey=model.blocks.has(property)?property:(model.blocks.keys().next().value||'');
  if(!Object.hasOwn(m.properties,property)){
    report('モデル生成済み・検査式なし','wait');note('実行条件から検査式を選択してください．');render();return;
  }
  render();report('NuSMV で検査中','busy');
  const [tid,r]=await execute('trace',{model_id:id,mode:'verify',property,seconds},g);
  if(g!==generation)return;
  checkId=tid;verdict=r;finishStatus();
  if(Rules.verified(r) && r.properties[0].value===false && r.witnesses?.length){
    pathId=tid;trace=r;$('pathkind').textContent='反例経路';
  }else if(Rules.verified(r) && r.properties[0].value===true){
    $('pathkind').textContent='終了経路を探索中';
    const [cid,c]=await execute('trace',{model_id:id,mode:'completion',seconds},g);
    if(g!==generation)return;
    pathId=cid;
    if(Rules.verified(c)&&c.properties[0].value===false&&c.witnesses?.length){
      trace=c;$('pathkind').textContent='終了例（別照会）';
    }else{
      $('pathkind').textContent='経路なし';
      note('反例はありません．別の照会でも終了例を取得できませんでした．');
    }
  }else if(Rules.verified(r))note('反例の状態列は取得できませんでした．');
  // Open on the first save, where the two panes illustrate one concrete update.
  const first=states().findIndex((s,i)=>i>0&&m.objects.some(o=>s.changes[o.id]==='TRUE'));
  move(first<0?states().length-1:first);
 }catch(e){
   if(g!==generation)return;
   if(!verdict)report('解析できませんでした','wait');
   $('pathkind').textContent='';note(e.message);render();
 }finally{if(g===generation)busy(false)}
}
$('stop').onclick=async()=>{
 generation++;const id=running;running='';busy(false);report('中断しました','wait');
 $('pathkind').textContent='';if(id)await api(jobUrl(id)+'/cancel',{});
};
function loadExample(){
 const e=presets.find(p=>p.id===$('preset').value);
 if(!e)return;
 if($('preset').querySelector('[value="custom"]') && !confirm('編集中の入力を例題に置き換えますか？')){
   $('preset').value='custom';return;
 }
 files=structuredClone(e.files);scenario=structuredClone(e.scenario);selected='';
 $('preset').querySelector('[value="custom"]')?.remove();run();
}
function markEdited(){
 if(!$('preset').querySelector('[value="custom"]'))$('preset').add(option('カスタム入力','custom'));
 $('preset').value='custom';
}
$('preset').onchange=loadExample;$('run').onclick=run;
function highlight(row,text,smv){
 const pattern=smv?/\b(?:MODULE|FROZENVAR|IVAR|DEFINE|INIT|VAR|ASSIGN|TRANS|CTLSPEC|NAME|case|esac|next|init|in|AG|EX|EF|TRUE|FALSE|\d+|s\d+|done|waiting|failed|skipped|v[\da-f]+|[a-zA-Z_]\w*)\b/g:/([\w-]+)(?=: )|([\w-]+)(?=:$)|\b(?:true|false|read|write|none)\b|[\w-]+\/[\w-]+@\S+|\$\{\{[^}]+\}\}|#[^\n]*/g;
 let last=0;
 if(text.length<9000)for(const m of text.matchAll(pattern)){
   row.append(text.slice(last,m.index));
   const term=m[0];
   const kind=/^(TRUE|FALSE|true|false|s\d+|done|waiting|read|none|write|failed|skipped|\d+)$/.test(term)?'n':
     smv&&model.blocks.has(term)?'sym':/^(v[0-9a-f]+$|\$|#)|@/.test(term)?'v':'k';
   const token=el('span',term,kind);
   if(smv && model.blocks.has(term) && term!==codeKey){
     token.classList.add('jump');
     token.title='定義に移動　'+term;
     token.onclick=()=>{codeKey=term;renderSMV();renderDiff()};
   }else if(smv && term.startsWith('v') && Rules.decode(term)!==term)token.title=Rules.decode(term);
   row.append(token);last=m.index+term.length;
 }
 row.append(text.slice(last)||(!text?' ':''));
}
function codeLine(i,raw,smv,active){
 const r=el('div',undefined,'row'+(active?' hit':''));r.dataset.line=i+1;
 const label=el('span',i+1,'ln');label.setAttribute('aria-hidden','true');
 const body=el('span'); highlight(body,raw,smv);r.append(label,body);return r;
}
function scrollIn(box,child,center=false){
 if(!child)return;
 const {top,height}=child.getBoundingClientRect(), rect=box.getBoundingClientRect();
 box.scrollTop+=top-rect.top-(center?Math.max(4,(box.clientHeight-height)/2):10);
}
function renderSource(){
 const f=files[currentFile];const box=$('yaml');box.replaceChildren();
 if(!f)return;
 $('files').replaceChildren(...files.map((file,i)=>{
   const b=btn(file.name,()=>{currentFile=i;renderSource()});pressed(b,i===currentFile);return b;
 }));
 const nodes=view?.jobs.flatMap(j=>j.nodes.filter(n=>n.location?.file===f.name&&/^(waiting|s\d+)$/.test(n.state)))||[];
 const loc=activeNode?.location;
 const lines=f.text.split('\n'); if(lines.at(-1)==='')lines.pop();
 const map=new Map();
 for(const n of nodes)for(let l=n.location.start;l<=n.location.end;l++)map.set(l,n);
 const fragment=document.createDocumentFragment();
 lines.forEach((text,i)=>{
    const n=map.get(i+1);
    const hit=loc?.file===f.name && i+1>=loc.start && i+1<=loc.end;
    const r=codeLine(i,text,false,hit);
    if(n){
      r.dataset.key=n.id;r.title=n.label+' の更新式を表示';
      r.onclick=()=>pickSource(n);
    }
    fragment.append(r);
 });
 box.append(fragment);
 const first=box.querySelector('.hit');
 if(first){
   const last=box.querySelector('[data-line="'+loc.end+'"]');
   const height=last.getBoundingClientRect().bottom-first.getBoundingClientRect().top;
   box.scrollTop+=first.getBoundingClientRect().top-box.getBoundingClientRect().top-Math.max(6,(box.clientHeight-height)/2);
 }else box.scrollTop=0;
 const tab=$('files').children[currentFile];
 if(tab)$('files').scrollLeft+=tab.getBoundingClientRect().left-$('files').getBoundingClientRect().left-10;
 $('origin').textContent=first?'L'+loc.start+'–'+loc.end+'　'+activeNode.label:lines.length+' 行　·　ジョブやステップを選択';
}
function pickSource(n){
 const hits=states().map((s,i)=>[s.event?.acted??s.event?.from,i]).filter(([id])=>id===n.id);
 if(hits.length){move(hits.at(-1)[1]);return}
 activeNode=n;const keys=Rules.sites(view,n);
 codeKey=keys.find(k=>model.blocks.has(k))||'';
 renderSource();renderSMV();renderDiff();
 $('origin').textContent='経路外の候補式　·　'+n.label;
}
function related(){
 const keys=[codeKey,...Rules.keys(view,frame(),current===0),...Rules.sites(view,activeNode),
    property,'pr_artifact_boundary',...model.blocks.keys()];
 return [...new Set(keys.filter(k=>model.blocks.has(k)))];
}
function selectedBlocks(){
 const out=[...(model.blocks.get(codeKey)||[])];
 if(view?.manifest.properties[property]==='AG !'+codeKey)out.push(...model.blocks.get(property)||[]);
 return out;
}
// next(x) reads the preceding state and its outgoing inputs. DEFINE reads the current state.
function operands(block){
 const prior=block.kind==='next', state=states()[current-Number(prior)];
 if(!state||!['next','DEFINE'].includes(block.kind))return null;
 const raw=model.lines.slice(block.start,block.end+1).join(' ');
 const names=new Set(raw.match(/\b[A-Za-z_]\w*\b/g));
 const wrap=el('div',undefined,'operands');
 for(const name of names){
   if(name===codeKey||!model.blocks.has(name))continue;
   const val=state.values[name]??(prior?state.inputs[name]:undefined);
   if(val===undefined)continue;
   const short=name.replace(/^file_j(\d+)_(v[0-9a-f]+)(.*)$/,(_,j,v,rest)=>'j'+j+' '+Rules.decode(v)+rest);
   const b=btn(short+' = '+Rules.decode(val),()=>{codeKey=name;renderSMV();renderDiff()});
   b.title=name;wrap.append(b);
 }
 if(!wrap.children.length)return null;
 wrap.prepend(el('div',prior?'更新前の参照値　S'+(current-1)+' → S'+current:'式の参照値　S'+current));
 return wrap;
}
function renderSMV(){
 const box=$('smv'), blocks=selectedBlocks();
 box.replaceChildren();$('symbol').replaceChildren(...related().map(k=>option(k,k)));
 $('symbol').value=codeKey;$('symbol').disabled=!model.lines.length;
 $('searchbar').hidden=!detailed;
 pressed($('linked'),!detailed); pressed($('full'),detailed);
 $('copy').disabled=!model.lines.length;$('ir').disabled=!view;
 if(!model.lines.length){box.append(el('div',view?'全文保存からモデルを確認してください．':'モデルの生成後に表示します．','empty'));$('range').textContent='';return}
 const focus=blocks.find(x=>x.kind==='next'||x.kind==='DEFINE')||blocks.at(-1);
 const hot=i=>focus&&i>=focus.start&&i<=focus.end;
 const frag=document.createDocumentFragment();
 const line=i=>frag.append(codeLine(i,model.lines[i],true,hot(i)));
 if(detailed){
    model.lines.forEach((_,i)=>line(i));
 }else{
   for(const block of blocks){
     frag.append(el('div',block.kind+'　·　L'+(block.start+1)+(block.end>block.start?'–'+(block.end+1):''),'chunk'));
     for(let i=block.start;i<=block.end;i++)line(i);
   }
   const refs=focus&&operands(focus);
   if(refs)frag.append(refs);
   if(!blocks.length)frag.append(el('div','選択した変数の定義はありません．','empty'));
 }
 box.append(frag);
 box.scrollTop=0;
 if(detailed)scrollIn(box,box.querySelector('.hit'));
 $('range').textContent=detailed?'model.smv　全 '+model.lines.length+' 行':'model.smv　·　原文の抜粋';
 currentSearch=-1;$('found').textContent='';
}
$('symbol').onchange=()=>{codeKey=$('symbol').value;renderSMV();renderDiff()};
$('full').onclick=()=>{detailed=true;renderSMV()};
$('linked').onclick=()=>{detailed=false;renderSMV()};
$('copy').onclick=async()=>{
 const blocks=selectedBlocks();
 const text=detailed?model.lines.join('\n'):blocks.flatMap(b=>model.lines.slice(b.start,b.end+1)).join('\n');
 try{await navigator.clipboard.writeText(text);note('表示中の SMV をコピーしました．')}
 catch{note('コピーできませんでした．全文保存をご利用ください．')}
};
function find(){
 const q=$('search').value.trim().toLowerCase(), box=$('smv');
 box.querySelector('.match')?.classList.remove('match');
 if(!q){$('found').textContent='';return}
 const hits=model.lines.flatMap((v,i)=>v.toLowerCase().includes(q)?[i]:[]);
 if(!hits.length){$('found').textContent='0 件';return}
 currentSearch=(currentSearch+1)%hits.length;
 const r=box.querySelector('[data-line="'+(hits[currentSearch]+1)+'"]');r.classList.add('match');scrollIn(box,r,true);
 $('found').textContent=(currentSearch+1)+' / '+hits.length;
}
$('find').onclick=find;
$('search').oninput=()=>{currentSearch=-1;find()};
$('search').onkeydown=e=>{if(e.key==='Enter')find()};
const meanings={
 pr_artifact_boundary:'外部 PR 由来・権限差のある復元',
 pr_placement_context:'外部 fork からの PR',
 pr_object_restored:'外部 PR 由来の復元履歴',
 pr_object_restored_contents_write:'書込み権限のある復元先',
 pr_object_available:'取得候補となる未信頼の保存物',
 actor:'次に動かすジョブ（0 は待機）'
};
function explain(k){
 if(meanings[k])return meanings[k];
 const key=k.match(/^object_(\d+)$/);
 if(key){const obj=view.manifest.objects.find(o=>o.id===k);if(obj)return (obj.cache?'Cache':'Artifact')+'　'+obj.name}
 if(/^pc_j/.test(k))return '実行位置　'+(view.jobs[+k.slice(4)]?.id||'');
 if(/^file_j/.test(k))return Rules.decode(k.split('_')[2]);
 if(/^object_receipt_/.test(k))return k.endsWith('_pr_restored')?'外部 PR の受領履歴':'受領記録';
 return '';
}
function renderDiff(){
 const s=frame(), before=states()[current-1], box=$('diff');
 const input=diffMode==='inputs';
 const data=input?before?.inputs:diffMode==='all'?s?.values:s?.changes;
 for(const id of ['changed','all','inputs'])pressed($(id),diffMode===id);
 $('filter').hidden=diffMode==='changed';
 const q=$('filter').hidden?'':$('filter').value.trim().toLowerCase();
 const keys=diffMode==='changed'?Rules.keys(view,s,current===0):Object.keys(data||{});
 const nodes=[];
 for(const key of keys){
   if(!data||!(key in data))continue;
   const hint=explain(key);
   if(q&&!(key+' '+hint).toLowerCase().includes(q))continue;
   const b=btn('',()=>{codeKey=key;renderSMV();renderDiff()},'variable');
   b.disabled=!model.blocks.has(key);pressed(b,key===codeKey);
   b.append(el('b',key));if(hint)b.append(el('small',hint));
   const v=el('div',undefined,'val');
   if(!input&&before&&Object.hasOwn(s.changes,key)){
     v.append(el('span',Rules.decode(before.values[key]),'old'),el('i','→'));
   }
   const value=el('span',Rules.decode(data[key]),'new');value.title=data[key];v.append(value);
   b.append(v);nodes.push(b);
 }
 box.replaceChildren(...(nodes.length?nodes:[el('p',!s?'経路がありません．':input&&!before?'初期状態に直前の入力はありません．':'該当する変数なし','empty')]));
 $('detail').textContent=input?'直前の状態からこの状態への入力':'変数を選ぶと対応する式を表示します';
}
function eventInfo(){
 const s=frame(), box=$('event'), ev=s?.event;
 const [name,note]=Rules.describe(view,s);
 $('sid').textContent=s?'S'+current:'—';
 box.replaceChildren(el('h3',name));
 if(ev?.job!=null){
   const job=view.jobs[ev.job];
   const inp=states()[current-1].inputs;
   const change=job.id+'　'+ev.from.split(':')[1]+' → '+ev.to.split(':')[1];
   const summary=note===ev.label?'actor = '+(inp.actor??'—')+'　·　'+(ev.kind==='control'?'ジョブの開始条件を判定':ev.kind):note;
   box.append(el('p',summary),el('code',change));
 }else box.append(el('p',note||'モデルを生成し，経路を検査します．'));
 $('changed').textContent=current===0?'初期値':'差分 ('+Object.keys(s?.changes||{}).length+')';
}
function move(i){
 current=Math.max(0,Math.min(i,states().length-1));
 activeNode=Rules.node(view,frame()?.event);
 if(activeNode?.location)currentFile=Math.max(0,files.findIndex(f=>f.name===activeNode.location.file));
 const choices=Rules.keys(view,frame(),current===0);
 codeKey=[...choices,property,...model.blocks.keys()].find(k=>model.blocks.has(k))||'';
 render();$('diff').scrollTop=0;
}
function centerRoute(){
 const route=$('route'),focus=route.children[current];
 if(focus)route.scrollLeft+=focus.getBoundingClientRect().left-route.getBoundingClientRect().left-(route.clientWidth-focus.offsetWidth)/2;
}
window.addEventListener('resize',centerRoute);
function render(){
 const route=$('route'),all=states();
 route.replaceChildren();
 all.forEach((s,i)=>{
   const b=btn('',()=>move(i),'stop'),[title]=Rules.describe(view,s);
   if(s.changes.pr_artifact_boundary==='TRUE')b.classList.add('end');
   b.setAttribute('aria-current',String(i===current));
   const body=el('div'),j=view.jobs[s.event?.job];
   body.append(el('strong',title),el('small',j?.id|| (i?'idle':'init')));
   b.append(el('b','S'+i),body);route.append(b);
 });
 centerRoute();
 $('prev').disabled=current<=0;$('next').disabled=current>=all.length-1;
 $('count').textContent=all.length?(current+1)+' / '+all.length:'—';
 $('diagram').href=view?'/classic?'+new URLSearchParams({model:view.model_id,trace:pathId,position:current,property}):'/classic';
 renderSource();renderSMV();eventInfo();renderDiff();
}
$('prev').onclick=()=>move(current-1);$('next').onclick=()=>move(current+1);
window.addEventListener('keydown',e=>{
 if($('modal').open||e.altKey||e.ctrlKey||e.metaKey||/INPUT|SELECT|TEXTAREA/.test(e.target.tagName)||!states().length)return;
 if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();move(current+(e.key==='ArrowLeft'?-1:1))}
});
for(const id of ['changed','all','inputs'])$(id).onclick=()=>{diffMode=id;$('filter').value='';renderDiff()};
$('filter').oninput=renderDiff;

const modal=$('modal'),body=$('body'),actions=$('actions');
function open(title){
 body.replaceChildren();actions.replaceChildren();$('dialog-title').textContent=title;
 modal.showModal();body.scrollTop=0;
}
$('close').onclick=()=>modal.close();
function field(title,tag,value=''){
 const wrap=el('label',title),control=el(tag);control.value=value;control.spellcheck=false;wrap.append(control);body.append(wrap);return control;
}
function save(fn,label='適用して検査'){
 const error=el('p','','error');body.append(error);
 const b=btn(label,async()=>{
   try{b.disabled=true;await fn()}
   catch(err){error.textContent=err.message;body.scrollTop=body.scrollHeight}
   finally{b.disabled=false}
 },'primary');actions.append(b);
}
function editor(fresh){
 open(fresh?'YAML を開く':'YAML を編集');
 const draft=fresh?[]:structuredClone(files);
 let index=fresh?-1:currentFile;
 const picker=field('ローカルファイルを選択（複数可）','input');
 picker.type='file';picker.multiple=true;picker.accept='.yml,.yaml';
 const tabs=el('div',undefined,'filelist');body.append(tabs);
 const name=field('ファイル名','input'),text=field('YAML 本文','textarea');
 const editBar=el('div',undefined,'filelist');
 body.append(editBar,el('p','先頭のファイルを run0 として扱います．YAML 内のコマンドや Action は実行しません．'));
 function sync(){if(index>=0)draft[index]={name:name.value.trim(),text:text.value}}
 function choose(i){
   index=i;name.value=draft[i]?.name||'';text.value=draft[i]?.text||'';
   tabs.replaceChildren(...draft.map((f,j)=>{
     const b=btn((j===0?'① ':'')+f.name,()=>{sync();choose(j)},i===j?'primary':'');return b;
   }));
   editBar.replaceChildren(btn('＋ 追加',()=>{sync();draft.push({name:'workflow'+(draft.length+1)+'.yml',text:''});choose(draft.length-1)}),
    btn('先頭にする',()=>{sync();draft.unshift(...draft.splice(index,1));choose(0)}),
    btn('一覧から外す',()=>{if(draft.length>1){draft.splice(index,1);choose(0)}}));
   editBar.lastChild.disabled=draft.length<=1;
 }
 picker.onchange=async()=>{
    try{
      const list=Array.from(picker.files);if(!list.length)return;
      if(list.reduce((s,f)=>s+f.size,0)>6*1024*1024)throw Error('合計 6 MiB 以内を選択してください');
      const items=await Promise.all(list.map(async f=>({name:f.name,text:await f.text()})));
      sync();if(draft.length===1&&!draft[0].text.trim())draft.length=0;
      const start=draft.length;draft.push(...items);choose(start);picker.value='';
    }catch(e){body.append(el('p',e.message,'error'))}
 };
 if(!draft.length)draft.push({name:'source.yml',text:''});choose(Math.max(0,index));
 const keep=field('解析条件','select');
 keep.add(option('未指定（シナリオをクリア）','empty'));
 keep.add(option('外部 PR → workflow_run（例題の2実行条件）','pair'));
 keep.add(option('現在のシナリオを引き継ぐ','same'));
 keep.value=fresh?'empty':'same';
 save(()=>{
   sync();const set=new Set(draft.map(f=>f.name));
   if(set.size!==draft.length||draft.some(f=>!f.text.trim()||!f.name.match(/\.ya?ml$/i)))throw Error('ファイル名は重複しない .yml / .yaml とし，各本文を入力してください．');
   files=draft;selected='';if(keep.value==='empty')scenario={};if(keep.value==='pair')scenario=structuredClone(presets[0].scenario);markEdited();modal.close();run();
 });
}
$('edit').onclick=()=>editor(false);$('import').onclick=()=>editor(true);
$('settings').onclick=()=>{
 open('実行条件と検査式');
 const prop=field('検査する性質','select');prop.add(option('生成モデルの主式を使う',''));
 for(const [k,expr] of Object.entries(view?.manifest.properties||{}))prop.add(option(expr,k));
 prop.value=selected;
 const timeout=field('NuSMV 上限秒数（1〜3600）','input',seconds);timeout.type='number';
 const config=field('シナリオ JSON','textarea',JSON.stringify(scenario,null,2));
 body.append(el('p','外部 fork かどうかは runs[0].fork で指定します．シナリオを変えると生成可能な性質も変わります．未指定の条件は候補として残る場合があります．'));
 save(()=>{
   const next=JSON.parse(config.value);
   if(!next||typeof next!=='object'||Array.isArray(next))throw Error('JSON オブジェクトで指定してください');
   if(!Number.isInteger(+timeout.value)||+timeout.value<1||+timeout.value>3600)throw Error('制限時間を確認してください');
   if(JSON.stringify(next)!==JSON.stringify(scenario))markEdited();
   scenario=next;selected=prop.value;seconds=+timeout.value;modal.close();run();
 });
};
function dump(title,data){
 body.append(el('h3',title),el('pre',typeof data==='string'?data:JSON.stringify(data,null,2)));
}
$('ir').onclick=()=>{
 if(!view)return;
 open('中間表現 IR');
 const st=Rules.step(view,activeNode);
 if(st)dump('選択中のステップ',st);
 dump('保存候補と復元位置',{objects:view.manifest.objects,receipts:view.manifest.object_receipts});
 const more=el('details');more.append(el('summary','IR 全体'),el('pre',JSON.stringify(view.manifest.ir,null,2)));body.append(more);
};
$('scope').onclick=$('info').onclick=()=>{
 open('診断・ログ');
 if(view){
  body.append(el('p','ここでの判定は与えた条件の有限モデルに限ります．実機の動作や侵害の有無は確定しません．'));
  dump('モデル',{compiler_sha256:view.compiler_sha256,model_sha256:view.model_sha256,coverage:view.manifest.coverage});
  dump('検査',{property,status:verdict?.status,answer:verdict?.properties,nonempty:verdict?.initial_states_nonempty,ctl_nonempty:verdict?.ctl_initial_states_nonempty,trace:trace?.kind});
  for(const d of view.manifest.ir.diagnostics)dump(d.code,d.message);
  dump('実行条件',scenario);
 }
 const links=el('div',undefined,'filelist');
 for(const [id,n,label] of [[view?.model_id,'model.smv','生成 SMV'],[checkId,'property.smv','検査式付き SMV'],[checkId,'nusmv.log','検査ログ'],[pathId!==checkId&&pathId,'nusmv.log','終了例ログ'],[failedId,failedStage==='compile'?'compile.stderr':'solver.stderr','エラー出力']]){
   if(!id)continue;
   const a=el('a',label+' ↓');a.download='';a.href=fileUrl(id,n);links.append(a);
 }
 body.prepend(links);
 if(!view&&!failedId)body.append(el('p','まだ解析結果はありません．'));
};
$('help').onclick=()=>{
 open('1つの経路を読む');
 for(const [k,text] of [
 ['1　経路上の状態を選択','S0 は初期状態です．← → キーまたは各状態を選び，保存と復元を順番に追えます．PC は各ジョブが次に実行する位置です．'],
 ['2　YAML と SMV を照合','左は選択した状態に到達する直前の処理です．右の変数を選ぶと，中央にその宣言・初期値・更新式を表示します．行番号は生成ファイルと同じです．'],
 ['3　検査式を読む','基本例の AG !pr_artifact_boundary は，外部 PR の成果物が，送信元にない contents 書込み権限を持つジョブに復元されないことを要求します．FALSE は反例ありです．'],
 ['4　例題を切り替える','書込み権限を外した例と取得権限を外した例を比べてください．終了例は別の照会で取得した一経路です．検査式を証明する反例ではありません．'],
 ['5　自分の入力を使う','複数 YAML を選択，または本文を貼り付け，必要に応じて実行条件を指定します．入力とログはこのローカルサーバーの作業ディレクトリに保存されます．']]){
   body.append(el('h3',k),el('p',text));
 }
};
async function start(){
 presets=await api('/api/examples');
 for(const e of presets)$('preset').add(option(e.title,e.id));
 loadExample();
}
start().catch(e=>{report('初期化に失敗','wait');note(e.message)});
})();
