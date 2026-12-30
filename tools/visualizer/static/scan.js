'use strict';
const $=id=>document.getElementById(id);
function node(tag,text,cls){
  const n=document.createElement(tag);
  if(text!=null)n.textContent=text;
  if(cls)n.className=cls;
  return n;
}
function button(label,click,cls='text'){
  const b=node('button',label,cls);b.type='button';b.onclick=click;return b;
}
const icons={
  help:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 4 3c-1 .4-1 1-1 2m0 3h.01',
  branch:'M8 5a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0M5.5 8v5q0 5 5 5H16M8 5h8m5 0a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0m0 13a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0',
  upload:'M12 16V3m-5 5 5-5 5 5M4 14v4q0 3 3 3h10q3 0 3-3v-4',
  layers:'M2 7l10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5',
  paste:'M8 4H6q-2 0-2 2v14q0 2 2 2h12q2 0 2-2V6q0-2-2-2h-2M8 2h8v5H8zM8 12h8m-8 5h5',
  file:'M5 2h9l5 5v15H5zM14 2v6h5m-10 5h6m-6 4h4',
  folder:'M2 6q0-2 2-2h5l3 3h8q2 0 2 2v9q0 2-2 2H4q-2 0-2-2zM2 10h20',
  sliders:'M3 6h4m4 0h10M3 18h10m4 0h4M11 6a2 2 0 1 1-4 0 2 2 0 1 1 4 0m6 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
  chevron:'M9 6l6 6-6 6',play:'M6 3l14 9-14 9z',
  lock:'M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3m-4 5v2',
  save:'M12 3v12M7 10l5 5 5-5M4 16v5h16v-5'
};
for(const i of document.querySelectorAll('[data-i]')){
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
  const path=document.createElementNS(svg.namespaceURI,'path');
  for(const [k,v] of Object.entries({viewBox:'0 0 24 24',class:'icon',stroke:'currentColor',
    fill:'none','stroke-linecap':'round','stroke-linejoin':'round','aria-hidden':'true'}))svg.setAttribute(k,v);
  path.setAttribute('d',icons[i.dataset.i]);svg.append(path);i.append(svg);
}
let files=[], plan={pairs:[],rows:[]}, results=[], historyMap=new Map(), editing=-1;
let loading=false, running=false, stopped=false, current='', filter='all', elapsed=0;
const defaults={branch:'main',seconds:60,write:false,tokens:false,private:false,delete:true};
let options={...defaults};
const roles={source:'送信',reader:'受信',both:'送受信',support:'参照',other:'対象外',unknown:'要確認'};
const states={all:'すべて',violation:'違反あり',clear:'モデル内で違反なし',unknown:'判定不能',pending:'未検査'};
const warn=text=>{$('notice').textContent=text;$('notice').hidden=!text};
const api=async(path,data,zip=false)=>{
  const res=await fetch('/api/'+path,data===undefined?{}:{method:'POST',headers:{'Content-Type':zip?'application/zip':'application/json'},body:zip?data:JSON.stringify(data)});
  const v=await res.json();if(!res.ok)throw Error(v.error||res.statusText);return v;
};
function refresh(){
  for(const b of document.querySelectorAll('main button:not(#cancel)'))b.disabled=running||loading;
  $('start').hidden=running;$('cancel').hidden=!running;
  $('start').disabled=running||loading||!plan.pairs.length;
  $('cancel').disabled=stopped;
  $('hint').textContent=loading?'入力を確認中…':running?(stopped?'中断しています…':(results.length+1)+' / '+plan.pairs.length+' 組を検査中…'):
    plan.pairs.length?'送受信 '+plan.pairs.length+' 組を順番に検査します':'送信側と受信側の YAML を読み込んでください';
  $('branchName').textContent=options.branch;
  $('defaultRight').textContent=options.write?'書込み可':'読取り';
  $('timeLimit').textContent=options.seconds+' 秒 / 組';
}
function invalidate(){
  results=[];$('results').hidden=true;$('entries').replaceChildren();filter='all';
}
function showFiles(){
  $('empty').hidden=!!files.length;$('loaded').hidden=!files.length;
  $('list').replaceChildren();
  $('summary').textContent=files.length+' ファイル　/　'+plan.pairs.length+' 組';
  plan.rows.forEach((r,i)=>{
    const row=node('div',null,'file'),copy=node('div');
    copy.append(node('strong',r.path),node('small',r.reason));
    const remove=button('✕',()=>load(async()=>files.filter((_,j)=>j!==i)),'plain');
    remove.setAttribute('aria-label',r.path+' を外す');
    row.append(node('span',roles[r.role],'tag '+r.role),copy,button('編集',()=>openEditor(i)),remove);
    $('list').append(row);
  });
  const errors=plan.rows.filter(r=>r.role==='unknown').length;
  warn(errors?errors+' ファイルに確認が必要です．未解決の入力は検査済みの組に含めません．':
    files.length&&!plan.pairs.length?'送受信の組が見つかりません．送信側の name と受信側の on.workflow_run.workflows を確認してください．':'');
  refresh();
}
async function load(make,dialog=false){
  if(running||loading)return;
  loading=true;refresh();
  try{
    const draft=await make();
    const next=draft.length?await api('plan',{files:draft}):{rows:[],pairs:[]};
    files=draft;plan=next;invalidate();showFiles();
    if(dialog)$('editor').close();
  }catch(e){
    if(dialog)$('editForm').querySelector('.error').textContent=e.message;
    else warn(e.message);
  }finally{loading=false;refresh()}
}
async function importFiles(items){
  const draft=files.slice();
  let total=0;
  for(const [file,name] of items){
    if(/\.zip$/i.test(name)&&!name.includes('/')){
      if(file.size>16*1024*1024)throw Error('ZIP は16 MiBまでです');
      draft.push(...(await api('zip',file,true)).files);
    }else if(/\.ya?ml$/i.test(name)&&!name.split('/').some(x=>['.git','node_modules','__MACOSX'].includes(x))){
      total+=file.size;
      if(total>4194304)throw Error('YAML は合計4 MiBまでです');
      draft.push({name,text:new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer())});
    }
    if(draft.length>256)throw Error('YAML は256ファイルまでです');
  }
  if(draft.length===files.length)throw Error('YAML または ZIP を選択してください');
  return draft;
}
for(const id of ['upload','folder']){
  $(id).onchange=()=>{
    const selection=Array.from($(id).files,f=>[f,f.webkitRelativePath||f.name]);
    $(id).value='';
    if(selection.length)load(()=>importFiles(selection));
  };
}
$('choose').onclick=$('add').onclick=()=>$('upload').click();
$('chooseDir').onclick=$('addDir').onclick=()=>$('folder').click();
async function traverse(entry,items,depth=0){
  if(depth>32||items.length>12000)throw Error('フォルダが大きすぎます．workflows フォルダを選択してください');
  if(entry.isFile){
    if(!/\.(ya?ml|zip)$/i.test(entry.name))return;
    const file=await new Promise((resolve,reject)=>entry.file(resolve,reject));
    items.push([file,entry.fullPath.slice(1)]);return;
  }
  if(!entry.isDirectory||['.git','node_modules','__MACOSX'].includes(entry.name))return;
  const reader=entry.createReader();
  for(;;){
    const entries=await new Promise((resolve,reject)=>reader.readEntries(resolve,reject));
    if(!entries.length)return;
    for(const child of entries)await traverse(child,items,depth+1);
  }
}
document.ondragover=e=>{e.preventDefault();if(!running&&!loading)$('drop').classList.add('over')};
document.ondragleave=e=>{if(!e.relatedTarget)$('drop').classList.remove('over')};
document.ondrop=e=>{
  e.preventDefault();$('drop').classList.remove('over');
  if(document.querySelector('dialog[open]'))return;
  const entries=Array.from(e.dataTransfer.items,x=>x.webkitGetAsEntry?.()).filter(Boolean);
  const items=Array.from(e.dataTransfer.files,f=>[f,f.name]);
  load(async()=>{
    if(!entries.length)return importFiles(items);
    const paths=[];for(const entry of entries)await traverse(entry,paths);
    return importFiles(paths);
  });
};
$('reset').onclick=()=>{historyMap.clear();load(async()=>[])};
for(const b of document.querySelectorAll('[data-example]'))b.onclick=()=>{
  if(files.length&&!confirm('入力をサンプルに置き換えますか？'))return;
  load(async()=>{const all=await api('examples');return all.find(e=>e.id===b.dataset.example).files});
};
function openEditor(index){
  editing=index;
  $('filename').value=files[index]?.name||'';
  $('code').value=files[index]?.text||'';
  $('editTitle').textContent=index<0?'YAML を貼り付け':'YAML を編集';
  $('save').textContent=index<0?'追加する':'変更を反映';
  $('editForm').querySelector('.error').textContent='';
  $('editor').showModal();
}
$('paste').onclick=()=>openEditor(-1);
$('editForm').onsubmit=e=>{
  e.preventDefault();
  load(async()=>{
    const draft=files.slice(),name=$('filename').value.trim();
    if(!/\.ya?ml$/i.test(name))throw Error('拡張子に .yml または .yaml を指定してください');
    draft[editing<0?draft.length:editing]={name,text:$('code').value};return draft;
  },true);
};
document.querySelectorAll('[data-close]').forEach(b=>b.onclick=()=>b.closest('dialog').close());
$('help').onclick=()=>$('guide').showModal();
function fillSettings(o){
  for(const k of ['private','write','tokens','delete'])$(k).checked=o[k];
  $('timeout').value=o.seconds;$('branch').value=o.branch;
  $('settingForm').querySelector('.error').textContent='';
}
$('defaults').onclick=()=>fillSettings(defaults);
$('options').onclick=()=>{fillSettings(options);$('settings').showModal()};
$('settingForm').onsubmit=e=>{
  e.preventDefault();
  const branch=$('branch').value.trim();
  if(!/^[\p{L}\p{N}_./-]{1,128}$/u.test(branch)){
    $('settingForm').querySelector('.error').textContent='ブランチ名を確認してください';return;
  }
  options={seconds:Number($('timeout').value),branch};
  for(const k of ['private','write','tokens','delete'])options[k]=$(k).checked;
  $('settings').close();invalidate();refresh();
};
const pairKey=pair=>JSON.stringify(pair);
function details(label,child){
  const d=node('details');d.append(node('summary',label),child);return d;
}
function describe(site){
  return site.job+(site.file?' · '+site.file+':'+site.line:'');
}
function card(r){
  const article=node('article'),title=node('div',null,'rowTitle');
  title.append(node('span',states[r.verdict],'tag '+r.verdict),node('strong',r.pair.join(' → ')));
  if(r.seconds!=null)title.append(node('small',r.seconds.toFixed(2)+' 秒','subtle'));
  article.append(title,node('p',r.reason));
  if(r.limited)article.append(node('p','未対応の処理や追加の仮定を含むモデルでの結果です．「仮定と未対応箇所」を確認してください．','warning'));
  const label=x=>states[x.verdict]+(x.restored==null?'':x.restored?'（復元あり）':'（復元なし）');
  if(r.previous)article.append(node('p','前回　'+label(r.previous)+' → 今回　'+label(r)));
  for(const route of r.receipts||[]){
    const box=node('div',null,'route');
    box.append(node('span',describe(route.source)),node('b','→  '+route.name+'  →'),node('span',describe(route.reader)));
    article.append(box);
  }
  if(r.receipts?.length>1)article.append(node('p','反例中の復元を全て表示しています．個々の復元が違反とは限りません．'));
  if(r.verdict==='violation')article.append(node('p','対策案　復元が不要なら取得ステップを外し，必要なら書込み権限が不要なジョブで取得してください．変更後に再検査できます．'));
  if(r.steps?.length){
    const ol=node('ol');
    for(const s of r.steps)ol.append(node('li',s.label+(s.file?'　'+s.file+':'+s.line:'')));
    article.append(details((r.verdict==='violation'?'違反':'復元')+'に至る経路（'+r.steps.length+' 状態）',ol));
  }
  if(r.diagnostics?.length){
    const ul=node('ul');
    for(const d of r.diagnostics)ul.append(node('li',d.code+'　'+d.message));
    article.append(details('仮定と未対応箇所（'+r.diagnostics.length+' 件）',ul));
  }
  if(r.conditions)article.append(details('検査式と実行条件',node('pre',JSON.stringify({answers:r.answers,status:r.status,conditions:r.conditions,model_sha256:r.sha},null,2))));
  const actions=node('div',null,'buttons end');
  for(const [i,label] of ['送信側','受信側'].entries()){
    actions.append(button(label+'を編集',()=>openEditor(files.findIndex(f=>f.name===r.pair[i]))));
  }
  if(r.conditions)actions.append(button('解析ビューで再検査 ↗',()=>{
    try{
      sessionStorage.setItem('lens-pair',JSON.stringify({files,conditions:r.conditions,seconds:options.seconds,pair:r.pair}));
      const link=document.createElement('a');link.href='/explorer#pair';link.rel='opener';link.target='_blank';link.click();
      sessionStorage.removeItem('lens-pair');
    }catch{warn('ブラウザでデータを渡せません．解析ビューから直接開いてください')}
  },'secondary'));
  article.append(actions);return article;
}
function renderResults(){
  const count=results.length,total=plan.pairs.length;
  $('results').hidden=false;
  $('status').textContent=running?'検査中　'+count+' / '+total: (stopped?'中断':'検査結果')+'　'+count+' / '+total+' 組 · '+elapsed.toFixed(2)+' 秒';
  if(filter==='pending'&&count===total)filter='all';
  $('progress').max=total;$('progress').value=count;$('progress').hidden=!running;
  $('filters').replaceChildren();$('entries').replaceChildren();
  const all=results.concat(plan.pairs.slice(count).map(pair=>({pair,verdict:'pending',reason:stopped?'検査を中断しました':'検査待ち'})));
  for(const [key,title] of Object.entries(states)){
    const n=key==='all'?total:all.filter(r=>r.verdict===key).length;
    if(!n&&key==='pending')continue;
    const b=button(title+'　'+n,()=>{filter=key;renderResults()},'');
    b.setAttribute('aria-pressed',filter===key);$('filters').append(b);
  }
  for(const r of all)if(filter==='all'||r.verdict===filter)$('entries').append(card(r));
  if(!$('entries').childElementCount)$('entries').append(node('p','該当する組はありません'));
  refresh();
}
async function runPair(pair){
  const {id}=await api('scan',{files,pair,options,seconds:options.seconds});
  current=id;
  if(stopped){await api('jobs/'+id+'/cancel',{});return}
  while(!stopped){
    const job=await api('jobs/'+id);
    if(job.status==='completed')return job.result;
    if(job.status==='failed')return {verdict:'unknown',reason:job.error||'解析に失敗しました'};
    if(job.status==='cancelled')return;
    await new Promise(r=>setTimeout(r,240));
  }
}
$('start').onclick=async()=>{
  if(running||loading||!plan.pairs.length)return;
  stopped=false;running=true;invalidate();renderResults();
  $('status').focus({preventScroll:true});$('results').scrollIntoView({block:'nearest'});
  const begin=performance.now();
  for(const pair of plan.pairs){
    if(stopped)break;
    try{
      const r=await runPair(pair);
      if(!r||stopped)break;
      const previous=historyMap.get(pairKey(pair));
      results.push({...r,pair,previous});
      historyMap.set(pairKey(pair),{verdict:r.verdict,restored:r.restored});
    }catch(e){if(!stopped)results.push({pair,verdict:'unknown',reason:e.message})}
    finally{current=''}
    renderResults();
  }
  elapsed=(performance.now()-begin)/1000;running=false;renderResults();
  $('results').scrollIntoView({block:'nearest'});
};
$('cancel').onclick=async()=>{
  stopped=true;refresh();
  if(current)try{await api('jobs/'+current+'/cancel',{})}catch(e){warn(e.message)}
};
$('export').onclick=()=>{
  const data={time:new Date().toISOString(),options,inputs:plan.rows,pairs:plan.pairs,results,
    pending:plan.pairs.slice(results.length),stopped,elapsed};
  const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
  const a=document.createElement('a');a.download='workflow-lens.json';a.href=url;a.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
};
refresh();
