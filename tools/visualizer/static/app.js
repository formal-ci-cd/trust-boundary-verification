(() => {
'use strict';
const $ = id => document.getElementById(id);
const state = {files: [], view: null, result: null, witness: 0, position: 0, file: '', job: null, generation: 0, zoom: 1, folded: new Set(), modelJob:null, traceJob:null, traceMode:null, artifactVersion:0};
const names = {transfer:'保存物の取得', untrusted_saved:'未信頼な保存', untrusted_transfer:'未信頼な保存物の取得', privileged_untrusted_download:'権限付きjobによる取得', untrusted_use:'明示的な内容利用', privileged_untrusted_use:'権限付きjobによる内容利用', possible_privileged_untrusted_use:'権限付きjobが利用し得る近似'};
const statuses = {'completed-within-finite-model':'検査完了（有限モデル内）','completed-with-unknown-coverage':'未対応あり（元workflowの結論は未決）','completed-no-modeled-shared-object':'検査完了（保存候補なし）','completed-model-simulation':'例示経路を生成しました','timeout':'時間切れ（未決）','empty-initial-domain':'初期状態がありません','empty-ctl-initial-domain':'CTLの初期経路がありません','non-total-model':'モデルに行き止まりがあります','verification-failed':'検査に失敗しました','simulation-failed':'例示経路の生成に失敗しました'};
function label(name) { return names[name.replace(/^no_/, '')] || name; }
function element(tag, text, className) { const e = document.createElement(tag); if (text !== undefined) e.textContent = text; if (className) e.className = className; return e; }
function showStatus(text, kind = '') { $('status').textContent = text; $('status').className = 'status ' + kind; }
window.addEventListener('error', e => showStatus('画面のエラー: ' + e.message, 'error'));
window.addEventListener('unhandledrejection', e => showStatus('画面のエラー: ' + (e.reason?.message || e.reason), 'error'));
async function api(path, data) {
  const response = await fetch(path, data === undefined ? {} : {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)});
  const body = await response.json(); if (!response.ok) throw new Error(body.error || response.statusText); return body;
}
async function cancel() { if (state.job) { const id = state.job; state.job = null; await api('/api/jobs/' + id + '/cancel', {}); } }
function controls() {
  const states = currentWitness()?.states || [];
  for (const id of ['first','previous','next','position']) $(id).disabled = !states.length;
  $('generate').disabled = !state.view || !!state.job;
  $('compile').disabled = !state.files.length || !!state.job;
  $('clear-files').disabled = !state.files.length;
  $('cancel').disabled = !state.job;
  $('property').disabled = !state.view || $('mode').value !== 'verify';
}
function resetPath() { state.result = null; state.traceJob=null; state.traceMode=null; state.position = 0; state.witness = 0; $('witness').replaceChildren(); $('witness').disabled = true; renderFrame();refreshArtifacts(); }
async function selectFiles(files) {
  const entry=$('entry').value, current=state.file;
  state.generation++; await cancel(); state.files = files; state.view = null; state.modelJob=null; state.folded.clear(); resetPath();
  state.file = files.some(f=>f.name===current)?current:files[0]?.name||''; renderTabs(); renderSource(); renderGraph(); controls();
  $('entry').replaceChildren(...files.map(f=>{const o=element('option',f.name);o.value=f.name;return o;}));
  $('entry').value=files.some(f=>f.name===entry)?entry:files[0]?.name||'';
  $('entry').disabled=!files.length;
  $('file-count').textContent=files.length+'ファイル';
  showStatus(files.length ? files.length+'ファイルを選択しました．さらに追加するか，モデル生成を押してください．' : 'YAMLを追加するか，例を開いてください．');
}
$('files').addEventListener('change', async event => {
  try {
    const additions=await Promise.all([...event.target.files].map(async f=>({name:f.name,text:await f.text()})));
    if(!additions.length)return;
    // 選び直すたびに前のYAMLを消さず，複数回の選択を一つの入力集合へまとめる．
    const merged=new Map(state.files.map(f=>[f.name,f]));
    for(const file of additions){
      if(merged.has(file.name)&&merged.get(file.name).text!==file.text)throw new Error('同名で内容が異なるYAMLです: '+file.name+'．選択済みの入力は保持しました．入れ替える場合はYAML選択をクリアしてください．');
      merged.set(file.name,file);
    }
    await selectFiles([...merged.values()]);
  }
  catch (e) { showStatus(e.message, 'error'); }
  finally { event.target.value=''; }
});
$('clear-files').onclick=()=>selectFiles([]);
$('sample').onclick = async () => {
  await selectFiles([
    {name:'producer.yml', text:`name: Producer\non: pull_request\npermissions:\n  contents: read\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo payload > result.txt\n      - uses: actions/upload-artifact@v4\n        with:\n          name: result\n          path: result.txt\n`},
    {name:'consumer.yml', text:`name: Consumer\non:\n  workflow_run:\n    workflows: [Producer]\n    types: [completed]\npermissions:\n  actions: read\n  contents: write\njobs:\n  consume:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/download-artifact@v4\n        with:\n          name: result\n          path: payload\n          run-id: \${{ github.event.workflow_run.id }}\n          github-token: \${{ github.token }}\n      - run: cat payload/result.txt\n`}
  ]);
  $('scenario').value = JSON.stringify({runs:[{run:'run0',event:'pull_request',fork:true},{run:'run1',workflow_present:true}], operation_outcome:true, repository_default_write:false, send_write_tokens:false},null,2);
  $('mode').value = 'verify'; controls();
};
async function execute(action, payload, done) {
  const generation = ++state.generation;
  try {
    await cancel(); const response = await api('/api/' + action, payload);
    if (generation !== state.generation) { await api('/api/jobs/' + response.id + '/cancel', {}); return; }
    state.job = response.id; controls();
    if(action==='compile')state.modelJob=response.id;else{state.traceJob=response.id;state.traceMode=payload.mode;}
    refreshArtifacts();
    while (generation === state.generation) {
      const job = await api('/api/jobs/' + response.id);
      if (generation !== state.generation) return;
      if (job.status === 'completed') { state.job = null; done(job.result); controls();refreshArtifacts(); return; }
      if (job.status === 'failed') throw new Error(job.error);
      if (job.status === 'cancelled') { state.job = null; showStatus('解析を中断しました．'); controls();refreshArtifacts(); return; }
      showStatus((action === 'compile' ? 'Rustでモデルを生成中' : 'NuSMVを実行中') + ' · ' + Math.max(0, Math.round(Date.now()/1000 - job.created)) + '秒');
      await new Promise(resolve => setTimeout(resolve, 400));
    }
  } catch (e) { if (generation === state.generation) { state.job = null; showStatus(e.message, 'error'); controls();refreshArtifacts(); } }
}
function installView(view){
  state.view = view; state.files = view.files; state.folded.clear();
  const groups = new Map(); for (const job of view.jobs) { const key = job.run + ':' + job.original_id; groups.set(key,(groups.get(key)||0)+1); }
  for (const [key,count] of groups) if(count>1) state.folded.add(key);
  $('property').replaceChildren(...Object.keys(view.manifest.properties).map(name=>{const option=element('option',label(name));option.value=name;return option;}));
  $('property').value = view.manifest.primary_property;
  $('provenance').textContent = JSON.stringify({model_sha256:view.model_sha256,compiler_sha256:view.compiler_sha256,runs:view.manifest.ir.workflows?.map(w=>({run:w.id,name:w.name,file:w.source})),cache_policy:view.manifest.cache_policy,conditions:view.conditions,coverage:view.manifest.coverage},null,2);
  const diagnostics = view.manifest.ir.diagnostics;
  $('diagnostics-title').textContent = '未対応等の診断 ' + diagnostics.length + '件';
  $('diagnostics').replaceChildren(...diagnostics.map(d=>{const e=element('div',undefined,'diagnostic');e.append(element('strong',d.code),element('div',d.message),element('small',d.source));return e;}));
  $('diagnostics-details').open = diagnostics.length>0;
}
$('compile').onclick = () => {
  try {
    const scenario = JSON.parse($('scenario').value);
    const workflow_sources = {};
    for (const line of $('references').value.split('\n').filter(s=>s.trim())) { const i = line.indexOf('='); if (i<1) throw new Error('外部参照はREF=ファイル名で指定してください'); workflow_sources[line.slice(0,i).trim()] = line.slice(i+1).trim(); }
    state.view = null;state.modelJob=null; resetPath(); renderGraph();
    // ファイル選択ダイアログの並び順に依存せず，開始済みのrun0を明示する．
    const files=[...state.files.filter(f=>f.name===$('entry').value),...state.files.filter(f=>f.name!==$('entry').value)];
    execute('compile', {files, scenario, workflow_sources, no_job_limit:$('no-limit').checked}, view => {
      installView(view);
      renderTabs();renderSource();renderGraph();renderFrame();
      showStatus('モデル生成完了 · ' + view.jobs.length + ' jobs · 保存候補 ' + view.manifest.objects.length + '件' + (diagnostics.length ? ' · 未対応診断があります．結果の適用範囲を確認してください．' : ' · 有限モデル内の確認です．'),diagnostics.length?'warning':'');
    });
  } catch(e) { showStatus(e.message,'error'); }
};
// 入れ子のCTLで確かめる分岐と，表示中の1本が実際に到達した状態を区別する．
function describeAnswer(name, row, witnesses) {
  const delivery = /^no_delivery_(object_\d+)_(saved|sent)(?:_|$)/.exec(name);
  const path = witnesses.find(w=>w.property===row.expression)?.states || [];
  const facts = [row.expression, row.value ? '禁止式は真（該当なし）' : '禁止式は偽（条件成立）'];
  if (/\b(?:EF|EX|EG|AF|AX)\b/.test(row.expression) && path.length) {
    facts.push('表示は1経路です．分岐の判定は検査式の回答を参照してください．');
  }
  if (path.length===1) facts.push('初期状態のみ（0遷移）');
  if (delivery && path.length) {
    const end = path.at(-1).values || {};
    const prefix = 'delivery_'+delivery[1]+'_';
    const types = [['gain','権限差あり'],['plain','権限差なし'],['missing','復元なし']];
    const reached = types.filter(([key])=>end[prefix+key]==='TRUE');
    if (reached.length===1) facts.push('この経路の終了時は'+reached[0][1]);
    else if(end[prefix+'end']==='FALSE') facts.push('この経路は終了前まで');
  }
  return facts.join(' · ');
}
$('generate').onclick = () => {
  if(!state.view) return;
  resetPath();
  execute('trace',{model_id:state.view.model_id,mode:$('mode').value,property:$('property').value},result=>{
    if(result.model_id!==state.view?.model_id) return;
    const completed=['completed-within-finite-model','completed-with-unknown-coverage','completed-no-modeled-shared-object'].includes(result.status);
    const verified=result.kind==='verify' && completed && result.command_exit_code===0 &&
      result.initial_states_nonempty===true && result.ctl_initial_states_nonempty===true;
    if(result.kind==='verify' && !verified) result={...result,witnesses:[]};
    state.result=result;
    $('witness').replaceChildren(...result.witnesses.map((w,i)=>{const o=element('option',(result.kind==='simulate'?'例示経路':'反例')+' '+(i+1)+' · '+w.property);o.value=i;return o;}));
    $('witness').disabled=!result.witnesses.length;
    renderFrame();
    // timeout・空の初期集合等で途中出力されたtrueを，不達の結論として表示しない．
    const properties=verified?(result.properties||[]).map(p=>describeAnswer($('property').value,p,result.witnesses)).join(' / '):'';
    const inconsistent=result.kind==='verify' && completed && !verified;
    const status=inconsistent?'検査結果と前提が整合しません（未決）':(statuses[result.status]||result.status);
    const empty=!result.witnesses.length && !properties?' · 表示できる経路はありません．':'';
    showStatus((result.kind==='simulate'?'モデルの例示':'性質の検査')+' · '+status+' · 経路 '+result.witnesses.length+'本'+(properties?' · '+properties:'')+empty,
      inconsistent || !result.status.startsWith('completed') || result.status.includes('unknown')?'warning':'');
  });
};
$('cancel').onclick=async()=>{state.generation++;await cancel();showStatus('解析を中断しました．');controls();refreshArtifacts();};
function traceSelectionChanged() {
  if (state.view) {
    state.generation++;
    cancel().catch(e=>showStatus(e.message,'error'));
    resetPath();
    showStatus('選択が変わりました．もう一度実行してください．');
  }
  controls();
}
$('mode').onchange=traceSelectionChanged;
$('property').onchange=traceSelectionChanged;
for(const id of ['scenario','references','no-limit','entry']) $(id).addEventListener('change',()=>{state.generation++;cancel();state.view=null;state.modelJob=null;resetPath();renderGraph();controls();showStatus('条件を変更しました．モデルを生成し直してください．');});
function refreshArtifacts(){
  state.artifactVersion++;
  const selected=$('artifact-file').value.split('/').at(-1),files=[];
  if(state.modelJob)files.push([state.modelJob,'model.smv','生成されたSMV'],[state.modelJob,'compile.stderr','変換時の診断']);
  if(state.traceJob){
    files.push([state.traceJob,'nusmv.log','NuSMVログ']);
    if(state.traceMode==='verify'||state.traceMode==='completion')files.push([state.traceJob,'property.smv','検査用SMV（選択した性質）']);
    files.push([state.traceJob,'solver.stderr','実行時の診断']);
  }
  $('artifact-file').replaceChildren(...files.map(([id,name,title])=>{const option=element('option',title+' · '+name);option.value=id+'/'+name;return option;}));
  const choice=files.find(([,name])=>name===selected)||files[0];
  $('artifact-file').value=choice?choice[0]+'/'+choice[1]:'';
  $('artifact-file').disabled=$('artifact-reload').disabled=!files.length;
  $('artifact-download').hidden=true;$('artifact-text').textContent='';
  $('artifact-meta').textContent=files.length?'欄を開くと本文を読み込みます．実行中のログは再読込で更新できます．':'モデル生成後に，SMVとログを確認できます．';
  if($('artifact-panel').open&&files.length)loadArtifact();
}
async function loadArtifact(){
  const file=$('artifact-file').value,version=++state.artifactVersion;if(!file)return;
  const [id,name]=file.split('/'),url='/api/jobs/'+id+'/artifacts/'+name;
  $('artifact-download').href=url+'?download=1';$('artifact-download').hidden=false;
  $('artifact-text').textContent='';$('artifact-meta').textContent='読み込み中…';
  try{
    const data=await api(url+'?part='+$('artifact-part').value);
    if(version!==state.artifactVersion)return;
    $('artifact-text').textContent=data.text||'（空のファイル）';
    $('artifact-meta').textContent=`解析ID ${id} · ${name} · ${data.size} bytes`+(data.truncated?' · '+(data.part==='tail'?'末尾':'先頭')+'256 KiBを表示しています．全文は保存できます．':' · 全文を表示しています．');
  }catch(error){if(version===state.artifactVersion){$('artifact-text').textContent='';$('artifact-meta').textContent=error.message;$('artifact-download').hidden=true;}}
}
$('artifact-panel').ontoggle=()=>{if($('artifact-panel').open)loadArtifact();};
$('artifact-file').onchange=$('artifact-part').onchange=$('artifact-reload').onclick=loadArtifact;
function currentWitness(){return state.result?.witnesses[state.witness];}
function renderTabs(){ $('tabs').replaceChildren(...state.files.map(f=>{const b=element('button',f.name,f.name===state.file?'active':'');b.onclick=()=>{state.file=f.name;renderTabs();renderSource();};return b;})); }
function renderSource(location=null,kind=''){
  if(location && state.files.some(f=>f.name===location.file)){state.file=location.file;renderTabs();}
  const f=state.files.find(f=>f.name===state.file); if(!f){$('source').replaceChildren(element('p','YAMLを追加してください．','empty'));delete $('source').dataset.file;delete $('source').dataset.text;return;}
  const previousFile=$('source').dataset.file;
  if(previousFile!==f.name || $('source').dataset.text!==f.text){
    $('source').replaceChildren(...f.text.split('\n').map((text,i)=>{const line=element('div',undefined,'line');line.dataset.line=i+1;line.append(element('span',i+1,'number'),element('span',text||' ','text'));return line;}));
    $('source').dataset.file=f.name;$('source').dataset.text=f.text;
  }
  for(const line of $('source').children){line.className='line';const n=Number(line.dataset.line);if(location&&location.file===f.name&&n>=location.start&&n<=location.end)line.classList.add('highlight',kind==='failure'?'failure':kind==='skipped'?'skipped':'acted');}
  if(location){$('source-location').textContent=location.file+' · '+location.start+'〜'+location.end+'行 · '+kind;if($('follow').checked)$('source').querySelector('.highlight')?.scrollIntoView({block:'nearest',inline:'nearest'});}
  else $('source-location').textContent='位置の指定なし．初期状態・idleでは実行したstepを強調しません．';
}
function decode(value){if(typeof value==='string'&&/^v(?:[0-9a-f]{2})+$/.test(value)){try{return new TextDecoder('utf-8',{fatal:true}).decode(Uint8Array.from(value.slice(1).match(/../g),s=>parseInt(s,16)));}catch{}}return value;}
function values(target,data,changed={}){
  $(target).replaceChildren(...Object.entries(data).map(([key,value])=>{const d=element('div',undefined,'value'+(key in changed?' changed':''));const source=state.view?.manifest.variables[key]?.source;d.append(element('span',key+(source?' · '+source:''),'key'),element('span',decode(value),value==='TRUE'?'bool-true':''));return d;}));
}
function renderFrame(){
  const witness=currentWitness(), states=witness?.states||[];
  state.position=Math.min(state.position,Math.max(0,states.length-1));
  const frame=states[state.position], event=frame?.event;
  $('position').max=Math.max(0,states.length-1);$('position').value=state.position;
  $('position-label').textContent=states.length ? state.position+' / '+(states.length-1)+' 遷移':'経路なし';
  $('event').textContent=frame?(event?.label||'初期状態 · 実行したstepはまだありません')+(frame.loop_start?' · ここからループ':''):'経路は未生成です．';
  values('changes',frame?.changes||{});
  const flags=Object.fromEntries(Object.entries(frame?.values||{}).filter(([key])=>key.startsWith('visual_write_j')||key in names));values('flags',flags,frame?.changes||{});
  const search=$('filter').value.toLowerCase();
  values('values',Object.fromEntries(Object.entries(frame?.values||{}).filter(([key])=>(key+' '+(state.view?.manifest.variables[key]?.source||'')).toLowerCase().includes(search))),frame?.changes||{});
  values('inputs',frame?.inputs||{});values('conditions',{...witness?.observed_conditions,...witness?.observed_model_assumptions});
  if($('smv-view').checked){
    const previous=states[state.position-1];
    $('node-info').textContent=frame?JSON.stringify({state:frame.label||'S'+state.position,previous_state:previous?.label||null,incoming_inputs:previous?.inputs||{},changes:frame.changes,values:frame.values},null,2):'経路を生成すると，SMVの状態値と入力を確認できます．';
  }
  if(event?.location){const job=state.view?.jobs[event.job];if(job)state.folded.delete(job.run+':'+job.original_id);renderSource(event.location,event.kind);}else renderSource();
  renderGraph();controls();
}
const NS='http://www.w3.org/2000/svg';
function svg(tag,attributes={},text){const e=document.createElementNS(NS,tag);for(const[k,v]of Object.entries(attributes))e.setAttribute(k,v);if(text!==undefined)e.textContent=text;return e;}
// from/toは実際のPC．parallelで子を特定できないときのnullを，先頭の子で補わない．
function actedNode(event){return event?.acted===undefined?event?.from:event.acted;}
function transferHistory(view,witness,position){
  const transfers=new Map(),uses=new Set(),states=witness?.states||[];
  // 現在位置までを読むため，巻戻しでも将来の復元・利用を表示しない．
  for(let i=1;i<=position&&i<states.length;i++){
    const frame=states[i],event=frame.event,previous=states[i-1];
    const acted=actedNode(event),match=acted?.match(/:s(\d+)$/);if(!match)continue;
    const job=event.job,step=Number(match[1]),operations=view.manifest.ir.jobs?.[job]?.steps[step]?.operations||[];
    const object=view.manifest.objects[Number(previous.inputs[`choice_j${job}_s${step}`])-1];
    const received=`artifact_received_j${job}_s${step}`;
    const restored=object&&previous.values[object.id]==='TRUE'&&operations.some(op=>{
      if(op.kind==='Download'&&!object.cache)return event.kind==='success'||previous.inputs[received]==='TRUE'||previous.values[received]==='TRUE';
      return op.kind==='Cache'&&object.cache&&op.restore&&!op.lookup&&event.kind==='success'&&['true','false'].includes(decode(frame.values[`cache_hit_j${job}_s${step}`]));
    });
    if(restored){
      const source=view.manifest.ir.jobs[object.job].steps[object.step].source;
      const from=object.post?view.jobs[object.job].nodes.find(n=>n.state.startsWith('post')&&n.source===source)?.id:`${object.job}:s${object.step}`;
      const key=object.id+'>'+acted;
      if(from&&!transfers.has(key))transfers.set(key,{from,to:acted,job,object,untrusted:previous.values[object.id+'_untrusted']==='TRUE',used:false});
    }
    const used=(view.manifest.use_sites||[]).some(site=>site.job===job&&site.step===step&&['file-read','value-or-control-use'].includes(site.kind)&&frame.values[site.privileged_symbol]==='TRUE');
    if(used){
      uses.add(acted);
      // 赤は復元先jobでの利用観測．複数objectのどれを使ったかまではモデルが識別しない．
      for(const transfer of transfers.values())if(transfer.job===job&&transfer.untrusted)transfer.used=true;
    }
  }
  return {transfers:[...transfers.values()],uses};
}
function renderGraph(){
  const detailed=$('smv-view').checked;
  $('graph-title').textContent=detailed?'SMV状態列':'job・stepの遷移図';
  $('control-legend').hidden=detailed;$('state-legend').hidden=!detailed;
  $('node-info-title').textContent=detailed?'選択したSMV状態・直前の入力':'選択したノード・規則';
  if(detailed){renderStateGraph();return;}
  const view=state.view;if(!view){$('graph').replaceChildren(element('div','モデル生成後に図を表示します．','empty'));return;}
  const frame=currentWitness()?.states[state.position], event=frame?.event;
  const history=transferHistory(view,currentWitness(),state.position);
  const visible=[], counts=new Map();
  for(const job of view.jobs){const key=job.run+':'+job.original_id;counts.set(key,(counts.get(key)||0)+1);if(state.folded.has(key)&&visible.some(j=>j.run+':'+j.original_id===key))continue;visible.push(job);}
  const height=Math.max(430,...visible.map(j=>95+j.nodes.length*69)),width=Math.max(400,visible.length*255+30);
  const s=svg('svg',{viewBox:`0 0 ${width} ${height}`,width:width*state.zoom,height:height*state.zoom,role:'img','aria-label':'制御位置の候補遷移規則'});
  const defs=svg('defs'),marker=svg('marker',{id:'arrow',markerWidth:8,markerHeight:8,refX:7,refY:4,orient:'auto'});marker.append(svg('path',{d:'M0 0 L8 4 L0 8 Z',fill:'#879bb7'}));defs.append(marker);s.append(defs);
  const positions=new Map();
  visible.forEach((job,column)=>{job.nodes.forEach((node,index)=>positions.set(node.id,{x:column*255+24,y:95+index*69,node,job}));});
  const used=new Set();
  for(const edge of view.edges){if(edge.self||!positions.has(edge.from)||!positions.has(edge.to))continue;const key=edge.from+'>'+edge.to;if(used.has(key))continue;used.add(key);const a=positions.get(edge.from),b=positions.get(edge.to);const active=event?.from===edge.from&&event?.to===edge.to;
    const path=svg('path',{d:a.x===b.x?`M${a.x+105} ${a.y+35} Q${a.x+225} ${(a.y+b.y)/2+20} ${b.x+105} ${b.y}`:`M${a.x+210} ${a.y+20} L${b.x} ${b.y+20}`,class:'edge'+(active?' active':''),'marker-end':'url(#arrow)'});path.append(svg('title',{},edge.guard+'\n次状態: '+edge.value));s.append(path);}
  for(const transfer of history.transfers){
    const a=positions.get(transfer.from),b=positions.get(transfer.to);if(!a||!b)continue;
    const p=svg('path',{d:`M${a.x+205} ${a.y+18} C${a.x+260} ${a.y+18} ${b.x-50} ${b.y+18} ${b.x+4} ${b.y+18}`,class:'transfer-edge'+(transfer.used?' used':''),'data-transfer':transfer.object.id+'>'+transfer.to});
    p.append(svg('title',{},'復元済み: '+transfer.object.id+' / '+transfer.object.name+(transfer.used?' · 復元先jobで権限付きの未信頼な内容利用を観測（個別objectとの因果関係は未判定）':'')));s.append(p);
  }
  visible.forEach((job,column)=>{const key=job.run+':'+job.original_id,x=column*255+24;const title=svg('text',{x,y:30,class:'job-title'},job.id.length>24?job.id.slice(0,23)+'…':job.id);title.append(svg('title',{},job.id));title.addEventListener('click',()=>{if(counts.get(key)>1){state.folded.has(key)?state.folded.delete(key):state.folded.add(key);renderGraph();}else if(job.location)renderSource(job.location,'job');});s.append(title,svg('text',{x,y:52,class:'run-title'},'run'+job.run+(counts.get(key)>1?' · '+counts.get(key)+' instances · クリックで展開/折畳み':'')));
    for(const node of job.nodes){const p=positions.get(node.id);let cls='node';if(frame?.values[`pc_j${job.index}`]===node.state)cls+=' current';if(actedNode(event)===node.id)cls+=' acted '+event.kind;if(history.uses.has(node.id))cls+=' used';const g=svg('g',{class:cls,tabindex:0,role:'button','aria-label':job.id+' '+node.label,'data-node':node.id});g.append(svg('rect',{x:p.x,y:p.y,width:210,height:35,rx:6}),svg('text',{x:p.x+10,y:p.y+22},node.label.length>25?node.label.slice(0,24)+'…':node.label),svg('title',{},node.label+'\n'+node.source));const choose=()=>{if(node.location)renderSource(node.location,'選択位置');$('node-info').textContent=JSON.stringify({job:job.id,state:node.state,location:node.location,rules:view.edges.filter(e=>e.from===node.id&&!e.self)},null,2);$('node-info').parentElement.open=true;};g.onclick=choose;g.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();choose();}};s.append(g);}
  });
  const scroll=$('graph');const left=scroll.scrollLeft,top=scroll.scrollTop;scroll.replaceChildren(s);scroll.scrollLeft=left;scroll.scrollTop=top;
  $('graph-note').textContent=view.projection+(view.unprojected_rules.length?' · 図へ未投影の規則 '+view.unprojected_rules.length+'件（原本の更新規則は保持）':'')+' · 赤は復元先jobでの内容利用を示します．複数の保存物のどれを使ったかは断定しません．';
}
function renderStateGraph(){
  const states=currentWitness()?.states||[],scroll=$('graph');
  if(!states.length){scroll.replaceChildren(element('div','経路を生成すると，NuSMVが出力した各状態を表示します．','empty'));$('graph-note').textContent='選択した一本の経路の全状態を表示します．';return;}
  const width=700,row=200,height=states.length*row+20;
  const drawing=svg('svg',{viewBox:`0 0 ${width} ${height}`,width:width*state.zoom,height:height*state.zoom,role:'img','aria-label':'NuSMVが出力した経路の全状態'});
  const defs=svg('defs'),marker=svg('marker',{id:'state-arrow',markerWidth:8,markerHeight:8,refX:7,refY:4,orient:'auto'});marker.append(svg('path',{d:'M0 0 L8 4 L0 8 Z',fill:'#879bb7'}));defs.append(marker);drawing.append(defs);
  states.forEach((frame,index)=>{
    const y=30+index*row,previous=states[index-1];
    if(previous){
      const edge=svg('path',{d:`M350 ${y-row+144} L350 ${y}`,class:'edge'+(index===state.position?' active':''),'marker-end':'url(#state-arrow)','data-smv-edge':index});
      edge.append(svg('title',{},JSON.stringify(previous.inputs,null,2)));drawing.append(edge,svg('text',{x:365,y:y-21,class:'state-input'},'入力 actor='+(previous.inputs.actor??'なし')));
    }
    const selected=index===state.position;
    const node=svg('g',{class:'smv-node'+(selected?' current':'')+(frame.values.privileged_untrusted_use==='TRUE'?' used':''),tabindex:0,role:'button','aria-label':'SMV状態 '+index+' '+(frame.label||''),'aria-pressed':String(selected),'data-smv-state':index});
    node.append(svg('rect',{x:30,y,width:640,height:144,rx:8}));
    const lines=[`S${index} · ${frame.label||'NuSMV状態'}${selected?' · 選択中':''}${frame.loop_start?' · ループ開始':''}`,
      frame.event?.label||(index===0?'初期状態':'状態遷移'),
      Object.entries(frame.values).filter(([key])=>/^pc_j\d+$/.test(key)).map(([key,value])=>key+'='+value).join(' / '),
      `${index===0?'初期値':'変更'} ${Object.keys(frame.changes).length}件 · 観測値 ${Object.keys(frame.values).length}件`];
    // 同じ制御位置やidleも，NuSMVが出した状態を省略せず別ノードとして表示する．
    for(const [key,value]of Object.entries(frame.changes).filter(([key])=>!/^pc_j\d+$/.test(key)).slice(0,2)){
      const name=key.length>43?key.slice(0,40)+'…':key;
      lines.push(name+': '+(previous?decode(previous.values[key])+' → ':'')+decode(value));
    }
    lines.forEach((line,i)=>{const text=svg('text',{x:44,y:y+22+i*20,class:i===0?'state-heading':'state-detail'},line.length>72?line.slice(0,69)+'…':line);text.append(svg('title',{},line));node.append(text);});
    const choose=()=>{state.position=index;renderFrame();};node.onclick=choose;node.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();choose();}};drawing.append(node);
  });
  const left=scroll.scrollLeft;scroll.replaceChildren(drawing);scroll.scrollLeft=left;
  scroll.scrollTop=Math.max(0,(30+state.position*row+72)*state.zoom-(scroll.clientHeight||400)/2);
  $('graph-note').textContent=`この経路の${states.length}状態・${states.length-1}遷移を全件表示しています．1遷移内の変数更新は同時です．カードを選ぶと全値と直前の入力を右欄で確認できます．`;
}
$('first').onclick=()=>{state.position=0;renderFrame();};$('previous').onclick=()=>{state.position=Math.max(0,state.position-1);renderFrame();};$('next').onclick=()=>{state.position++;renderFrame();};
$('position').oninput=()=>{state.position=Number($('position').value);renderFrame();};
$('witness').onchange=()=>{state.witness=Number($('witness').value);state.position=0;renderFrame();};$('filter').oninput=renderFrame;
$('smv-view').onchange=()=>{if($('smv-view').checked){$('all-values').open=true;$('node-info').parentElement.open=true;}else{$('node-info').textContent='ノードを選ぶと更新条件を確認できます．';}renderFrame();};
function zoom(delta){state.zoom=Math.max(.35,Math.min(2.5,state.zoom+delta));$('zoom-reset').textContent=Math.round(state.zoom*100)+'%';renderGraph();}
$('zoom-in').onclick=()=>zoom(.15);$('zoom-out').onclick=()=>zoom(-.15);$('zoom-reset').onclick=()=>{state.zoom=1;zoom(0);};
controls();

// Open the saved model and witness without compiling a different copy.
async function followExplorer(search) {
  const params = new URLSearchParams(search);
  const model = params.get('model'), trace = params.get('trace');
  if (!/^[a-f0-9]{32}$/.test(model || '')) return;
  const ticket = ++state.generation;
  const v = await api('/api/jobs/' + model);
  if (ticket !== state.generation) return;
  if (v.status !== 'completed' || v.result?.model_id !== model || v.stage !== 'compile') {
    throw Error('保存済みモデルが見つかりません．');
  }
  await selectFiles(v.result.files);
  const generation = state.generation;
  state.modelJob = model;
  installView(v.result);
  $('scenario').value = JSON.stringify(v.result.conditions, null, 2);
  const chosen = params.get('property');
  if (Object.hasOwn(v.result.manifest.properties, chosen)) $('property').value = chosen;
  $('mode').value = 'verify';
  if (/^[a-f0-9]{32}$/.test(trace || '')) {
    const t = await api('/api/jobs/' + trace);
    if (generation !== state.generation) return;
    if (t.status !== 'completed' || t.stage !== 'trace' || t.result?.model_id !== model ||
        t.result?.model_sha256 !== v.result.model_sha256) throw Error('経路とモデルが一致しません．');
    state.traceJob = trace;
    state.result = t.result;
    state.traceMode = t.result.kind;
    const kind = t.result.kind === 'completion' ? '終了例（別照会）' : '反例';
    $('witness').replaceChildren(...t.result.witnesses.map((w, i) => new Option(kind+' '+(i+1)+' · '+w.property, i)));
    $('witness').disabled = !t.result.witnesses.length;
    state.position = Math.max(0, parseInt(params.get('position'), 10) || 0);
    showStatus('Workflow Lens と同じ' + kind + 'を表示しています．');
  }
  renderTabs();
  renderFrame();
  refreshArtifacts();
}
if (window.location?.search) followExplorer(window.location.search).catch(e => showStatus(e.message, 'error'));

})();
