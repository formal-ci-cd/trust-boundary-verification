// ブラウザー操作の代替ではなく，実app.jsのイベント処理を最小DOMで検査する．
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

class Element {
  constructor() { this.children=[]; this.dataset={}; this.value=''; this.className=''; this.textContent=''; this.scrollLeft=0; this.scrollTop=0; this.parentElement={}; }
  append(...items) { for (const item of items) { item.parentElement=this; this.children.push(item); } }
  replaceChildren(...items) { this.children=[]; this.append(...items); }
  addEventListener(name, fn) { this['on'+name]=fn; }
  setAttribute(key,value) { this[key]=value; }
  get classList() { return {add:(...names)=>{this.className+=' '+names.join(' ');}}; }
  querySelector(selector) { return this.children.find(c=>c.className.split(' ').includes(selector.slice(1))); }
  scrollIntoView() {}
  click() { return this.onclick?.(); }
}
const elements = Object.fromEntries([...fs.readFileSync(path.join(__dirname,'static/index.html'),'utf8').matchAll(/id="([^"]+)"/g)].map(m=>[m[1],new Element()]));
Object.assign(elements.scenario,{value:'{}'}); elements.mode.value='simulate'; elements.follow.checked=true;
assert.equal(elements.steps,undefined); assert.equal(elements.seconds,undefined);
assert.equal(elements.play,undefined);assert.equal(elements.speed,undefined);
let pending, sequence=0, submitted, artifactPending, artifactError=false;
const artifactRequests=[];
const files=[{name:'producer.yml',text:'one\ntwo\nthree'},{name:'consumer.yml',text:'a\nb\nc'}];
const location=(file,start)=>({file,start,end:start});
const view={model_id:'model',model_sha256:'hash',files,jobs:[0,1].map(i=>({index:i,id:'job'+i,run:i,original_id:'job'+i,nodes:[{id:i+':s0',state:'s0',label:'step',source:'source',location:location(files[i].name,2)}]})),edges:[],unprojected_rules:[],projection:'projection',manifest:{properties:{no_privileged_untrusted_use:'expr'},primary_property:'no_privileged_untrusted_use',variables:{},objects:[],ir:{diagnostics:[]}}};
const frame=(event,changes={})=>({values:{pc_j0:'s0',pc_j1:'s0',privileged_untrusted_use:'FALSE'},inputs:{actor:'1'},changes,event});
const result={model_id:'model',kind:'verify',status:'completed-within-finite-model',initial_states_nonempty:true,ctl_initial_states_nonempty:true,command_exit_code:0,properties:[{expression:'expr',value:false}],witnesses:[{property:'expr',states:[frame(null),frame({job:0,from:'0:s0',to:'0:s0',kind:'success',label:'producer',location:location('producer.yml',2)},{file:'TRUE'}),frame({job:1,from:'1:s0',to:'1:s0',kind:'skipped',label:'consumer',location:location('consumer.yml',3)})]}]};
const jobs=new Map();
const context={document:{getElementById:id=>elements[id],createElement:()=>new Element(),createElementNS:()=>new Element()},window:{addEventListener(){}},TextDecoder,Uint8Array,Date,console,setTimeout,fetch:async (url,options)=>{
  if(url.includes('/artifacts/')){
    artifactRequests.push(url);if(artifactPending)await artifactPending;
    if(artifactError)return {ok:false,json:async()=>({error:'ファイルはまだ生成されていません'})};
    const name=url.split('/').at(-1).split('?')[0],text=name==='model.smv'?'MODULE main\n-- <script>text only</script>':'NuSMV test log';
    return {ok:true,json:async()=>({name,text,size:text.length,truncated:false,part:'head'})};
  }
  if(url.endsWith('/cancel')) return {ok:true,json:async()=>({})};
  if(options?.method==='POST') {submitted=JSON.parse(options.body);const id='job'+(++sequence);jobs.set(id,url.endsWith('compile')?view:result);return {ok:true,json:async()=>({id})};}
  if(pending) await pending;
  return {ok:true,json:async()=>({status:'completed',result:jobs.get(url.split('/').at(-1))})};
}};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'static/app.js'),'utf8'),context);
const drain=()=>new Promise(resolve=>setImmediate(resolve));
const highlight=()=>elements.source.children.filter(e=>e.className.includes('highlight')).map(e=>Number(e.dataset.line));
const add=async(name,text)=>{
  const input={files:[{name,text:async()=>text}],value:'selected'};
  await elements.files.onchange({target:input});
  assert.equal(input.value,'');
};
(async()=>{
  await add('a.yml','first'); await add('b.yml','second');
  assert.equal(elements['file-count'].textContent,'2ファイル'); assert.equal(elements.entry.value,'a.yml');
  await add('a.yml','first'); assert.equal(elements['file-count'].textContent,'2ファイル');
  await add('a.yml','different'); assert.match(elements.status.textContent,/同名で内容が異なる/);
  elements.compile.click(); await drain(); assert.deepEqual(submitted.files,[{name:'a.yml',text:'first'},{name:'b.yml',text:'second'}]);
  await elements['clear-files'].click(); assert.equal(elements['file-count'].textContent,'0ファイル'); assert.equal(elements.compile.disabled,true); assert.equal(elements.generate.disabled,true);
  await add('a.yml','first'); assert.equal(elements.source.children[0].children[1].textContent,'first');
  await elements['clear-files'].click();
  await elements.sample.click(); assert.equal(elements.compile.disabled,false);
  elements.entry.value='consumer.yml'; elements.compile.click(); await drain(); assert.equal(elements.generate.disabled,false); assert.equal(submitted.files[0].name,'consumer.yml');
  assert.equal(artifactRequests.length,0); // 折り畳んでいる間はファイル本文を取得しない．
  elements['artifact-panel'].open=true;elements['artifact-panel'].ontoggle();await drain();
  assert.match(elements['artifact-text'].textContent,/MODULE main/);assert.match(elements['artifact-text'].textContent,/<script>text only<\/script>/);
  assert.match(elements['artifact-download'].href,/model\.smv\?download=1$/);
  elements.generate.click(); await drain(); assert.equal(elements.position.max,2); assert.deepEqual(highlight(),[]);
  assert.equal('steps' in submitted,false); assert.equal('seconds' in submitted,false);
  elements['artifact-file'].value=elements['artifact-file'].children.find(e=>e.value.endsWith('/nusmv.log')).value;
  await elements['artifact-file'].onchange();assert.equal(elements['artifact-text'].textContent,'NuSMV test log');
  assert.match(elements['artifact-download'].href,/nusmv\.log\?download=1$/);
  artifactError=true;await elements['artifact-reload'].click();assert.match(elements['artifact-meta'].textContent,/まだ生成されていません/);assert.equal(elements['artifact-download'].hidden,true);artifactError=false;
  elements.next.click(); assert.deepEqual(highlight(),[2]); assert.equal(elements.source.dataset.file,'producer.yml');
  const source=elements['source-location'].textContent;
  elements.next.click(); assert.equal(elements.source.dataset.file,'consumer.yml'); assert.deepEqual(highlight(),[3]); assert.match(elements.source.querySelector('.highlight').className,/skipped/);
  elements.previous.click(); assert.equal(elements['source-location'].textContent,source);
  elements.position.value='2'; elements.position.oninput(); assert.deepEqual(highlight(),[3]);
  elements.first.click();elements.next.click();assert.deepEqual(highlight(),[2]);
  const calls=sequence;detailed(true);
  assert.equal(smvStates().length,3);assert.equal(smvStates()[1]['aria-pressed'],'true');
  assert.equal(elements['graph-title'].textContent,'SMV状態列');assert.equal(elements['all-values'].open,true);
  assert.equal(elements['control-legend'].hidden,true);assert.equal(elements['state-legend'].hidden,false);
  smvStates()[2].click();assert.deepEqual(highlight(),[3]);
  const selected=JSON.parse(elements['node-info'].textContent);assert.equal(selected.incoming_inputs.actor,'1');
  assert.equal(selected.values.pc_j1,'s0');assert.equal(elements['position-label'].textContent,'2 / 2 遷移');
  smvStates()[0].onkeydown({key:'Enter',preventDefault(){}});assert.deepEqual(highlight(),[]);smvStates()[2].click();
  detailed(false);assert.equal(sequence,calls);assert.deepEqual(highlight(),[3]);
  assert.equal(elements['graph-title'].textContent,'job・stepの遷移図');
  const paths=result.witnesses;
  result.ctl_initial_states_nonempty=false;
  elements.generate.click(); await drain();
  assert.doesNotMatch(elements.status.textContent,/expr/);
  assert.equal(elements.witness.children.length,0);
  result.ctl_initial_states_nonempty=true;
  elements.generate.click(); await drain();
  assert.equal(elements.witness.children.length,1);
  elements.property.onchange();
  assert.equal(elements.witness.children.length,0);
  assert.doesNotMatch(elements.status.textContent,/expr/);
  let releaseTrace;
  pending=new Promise(resolve=>{releaseTrace=resolve;});
  elements.generate.click(); await drain();
  elements.mode.onchange(); releaseTrace(); await drain(); pending=null;
  assert.equal(elements.witness.children.length,0);
  assert.doesNotMatch(elements.status.textContent,/expr/);
  assert.equal(result.witnesses,paths);
  const old=elements.property.value, expr='AG !(x & EF y)';
  const key='no_delivery_object_0_sent_entry_three';
  elements.property.value=key;
  result.properties=[{expression:expr,value:false}];
  const terminal=frame(null);
  terminal.values.delivery_object_0_missing='TRUE';
  result.witnesses=[{property:expr,states:[frame(null),terminal]}];
  elements.generate.click();await drain();
  assert.match(elements.status.textContent,/表示は1経路/);
  assert.match(elements.status.textContent,/この経路の終了時は復元なし/);
  result.witnesses=[{property:expr,states:[frame(null)]}];
  elements.generate.click();await drain();
  assert.match(elements.status.textContent,/初期状態のみ（0遷移）/);
  elements.property.value=old;
  elements.property.onchange();
  result.status='timeout'; result.properties=[{expression:'expr',value:true}]; result.witnesses=[];
  elements.generate.click(); await drain(); assert.match(elements.status.textContent,/時間切れ/); assert.doesNotMatch(elements.status.textContent,/モデル内不達/);
  let releaseArtifact;artifactPending=new Promise(resolve=>{releaseArtifact=resolve;});
  const oldArtifact=elements['artifact-reload'].click();
  let release; pending=new Promise(resolve=>{release=resolve;});
  elements.generate.click(); await drain(); await add('extra.yml','new input'); release(); await drain(); pending=null;
  releaseArtifact();await oldArtifact;artifactPending=null;
  assert.equal(elements['artifact-text'].textContent,'');assert.equal(elements['artifact-file'].disabled,true);assert.equal(elements['artifact-download'].hidden,true);
  elements['artifact-panel'].open=false;
  assert.equal(elements.generate.disabled,true); assert.equal(elements.next.disabled,true); assert.equal(elements['position-label'].textContent,'経路なし');
  detailed(true);assert.equal(elements['position-label'].textContent,'経路なし');assert.match(elements.graph.children[0].textContent,/経路を生成/);detailed(false);
  assert.equal(elements['file-count'].textContent,'3ファイル');
  await testParallelChild();
  await testTransferGraph();
  if(process.env.VIZ_RESULTS)await testSavedTrace(process.env.VIZ_RESULTS);
  console.log('PASS: lower artifact viewer, lazy read, log selection, download link, missing/stale files; manual SMV view and existing controls');
})().catch(error=>{console.error(error);process.exitCode=1;});

const transferPaths=()=>elements.graph.children[0].children.filter(e=>e.class?.split(' ').includes('transfer-edge'));
const smvStates=()=>elements.graph.children[0].children.filter(e=>e['data-smv-state']!==undefined);
const detailed=checked=>{elements['smv-view'].checked=checked;elements['smv-view'].onchange();};
const seek=position=>{elements.position.value=String(position);elements.position.oninput();};
async function loadGraph(model,witness){
  Object.assign(view,model);Object.assign(result,{model_id:model.model_id,status:'completed-within-finite-model',witnesses:[witness]});
  elements.compile.click();await drain();elements.generate.click();await drain();
}
async function testParallelChild(){
  const nodes=['s0','s1'].map((state,i)=>({id:'0:'+state,state,label:state,source:'producer',location:location('producer.yml',i+1)}));
  const model={...view,jobs:[{...view.jobs[0],nodes}]};
  const held={job:0,from:'0:s0',to:'0:s0'};
  const trace={states:[frame(null),frame({...held,acted:'0:s1',kind:'failure',label:'parallel[1]',location:nodes[1].location}),
    frame({...held,acted:null,kind:'unresolved',label:'未確定',location:null})]};
  await loadGraph(model,trace);
  const node=id=>elements.graph.children[0].children.find(e=>e['data-node']===id);
  seek(1);assert.deepEqual(highlight(),[2]);assert.match(node('0:s0').class,/current/);
  assert.doesNotMatch(node('0:s0').class,/acted/);assert.match(node('0:s1').class,/acted failure/);
  detailed(true);assert.deepEqual(highlight(),[2]);detailed(false);
  seek(2);assert.deepEqual(highlight(),[]);assert.doesNotMatch(node('0:s0').class,/acted/);
}
async function testTransferGraph(){
  const source='producer:save',sourceNode={id:'0:s0',state:'s0',label:'save',source};
  const receiver=['s0','s1','s2','done'].map(state=>({id:'1:'+state,state,label:state,source:'consumer:'+state}));
  const model={...view,jobs:[{index:0,id:'save',run:0,original_id:'save',nodes:[sourceNode]},{index:1,id:'use',run:1,original_id:'use',nodes:receiver}],manifest:{...view.manifest,objects:[{id:'object_0',job:0,step:0,name:'payload',cache:false}],ir:{diagnostics:[],jobs:[{steps:[{source,operations:[]}]},{steps:[{operations:[{kind:'Download'}]},{operations:[]},{operations:[]}]}]},use_sites:[{job:1,step:1,kind:'integrity-check',privileged_symbol:'checked'},{job:1,step:2,kind:'file-read',privileged_symbol:'used'}]}};
  const event=(step,kind='success')=>({job:1,from:'1:s'+step,to:step===2?'1:done':'1:s'+(step+1),kind,label:kind});
  const state=(event,extra={},inputs={})=>({event,values:{object_0:'TRUE',object_0_untrusted:'TRUE',used:'FALSE',...extra},inputs,changes:{}});
  const witness={property:'expr',states:[state(null,{}, {choice_j1_s0:'1'}),state(event(0)),state(event(1),{checked:'TRUE'}),state(event(2),{used:'TRUE'}),{...state({kind:'idle'}, {used:'TRUE'}),loop_start:true}]};
  await loadGraph(model,witness);
  assert.equal(transferPaths().length,0);
  seek(1);assert.equal(transferPaths().length,1);assert.equal(transferPaths()[0].class,'transfer-edge');
  seek(2);assert.equal(transferPaths()[0].class,'transfer-edge'); // 完全性チェックは赤にしない．
  seek(3);assert.equal(transferPaths()[0].class,'transfer-edge used');
  assert.match(elements.graph.children[0].children.find(e=>e['data-node']==='1:s2').class,/used/);
  seek(4);assert.equal(transferPaths()[0].class,'transfer-edge used');
  detailed(true);assert.equal(smvStates().length,5);smvStates()[4].click();assert.equal(smvStates()[4]['aria-pressed'],'true');assert.match(smvStates()[4].children[1].textContent,/ループ開始/);detailed(false);
  seek(2);assert.equal(transferPaths()[0].class,'transfer-edge');seek(0);assert.equal(transferPaths().length,0);
  witness.states[1].event.kind='skipped';await loadGraph(model,witness);seek(4);assert.equal(transferPaths().length,0);
  witness.states[1].event.kind='failure';witness.states[0].inputs.artifact_received_j1_s0='TRUE';
  await loadGraph(model,witness);seek(1);assert.equal(transferPaths().length,1); // digest失敗でも展開済みなら残る．
  delete witness.states[0].inputs.artifact_received_j1_s0;
  const operation=model.manifest.ir.jobs[1].steps[0].operations[0];Object.assign(operation,{kind:'Cache',restore:true,lookup:true});
  model.manifest.objects[0].cache=true;witness.states[1].event.kind='success';witness.states[1].values.cache_hit_j1_s0='v66616c7365';
  await loadGraph(model,witness);seek(1);assert.equal(transferPaths().length,0); // lookup-onlyは復元ではない．
  operation.lookup=false;model.manifest.objects[0].post=true;model.jobs[0].nodes.push({...sourceNode,id:'0:post0',state:'post0'});
  await loadGraph(model,witness);seek(1);assert.equal(transferPaths().length,1); // prefix hitも復元であり，post位置から結ぶ．
  witness.states[1].values.cache_hit_j1_s0='v';await loadGraph(model,witness);seek(4);assert.equal(transferPaths().length,0);
  witness.states[1].values.cache_hit_j1_s0='v74727565';model.manifest.use_sites[1].kind='opaque-may-read';
  await loadGraph(model,witness);seek(4);assert.equal(transferPaths()[0].class,'transfer-edge');
  model.manifest.use_sites[1].kind='file-read';model.manifest.use_sites[1].job=0;
  await loadGraph(model,witness);seek(4);assert.equal(transferPaths()[0].class,'transfer-edge'); // 別jobの利用では赤くしない．
}
async function testSavedTrace(directory){
  const entries=fs.readdirSync(directory).map(name=>path.join(directory,name));
  const saved=entries.filter(p=>fs.existsSync(path.join(p,'result.json'))).map(p=>JSON.parse(fs.readFileSync(path.join(p,'result.json'),'utf8'))).find(r=>r.kind==='verify'&&r.witnesses?.length);
  assert.ok(saved,'実NuSMV反例が必要');
  const model=JSON.parse(fs.readFileSync(path.join(directory,saved.model_id,'view.json'),'utf8'));
  const witness=saved.witnesses[0];await loadGraph(model,witness);
  const download=witness.states.findIndex(s=>s.event?.from==='1:s0');
  const used=witness.states.findIndex(s=>s.event?.from==='1:s1');assert.ok(download>0&&used>download);
  seek(download);assert.equal(transferPaths()[0].class,'transfer-edge');
  seek(used);assert.equal(transferPaths()[0].class,'transfer-edge used');
  seek(download);assert.equal(transferPaths()[0].class,'transfer-edge');
  const requests=sequence;detailed(true);assert.equal(smvStates().length,witness.states.length);
  const edges=elements.graph.children[0].children.filter(e=>e['data-smv-edge']!==undefined);assert.equal(edges.length,witness.states.length-1);
  smvStates()[used].click();assert.match(smvStates()[used].class,/used/);
  const selected=JSON.parse(elements['node-info'].textContent);
  assert.equal(selected.state,witness.states[used].label);assert.equal(selected.incoming_inputs.actor,witness.states[used-1].inputs.actor);
  assert.equal(selected.values.privileged_untrusted_use,'TRUE');assert.equal(elements.source.dataset.file,'consumer.yml');assert.deepEqual(highlight(),[19]);
  detailed(false);assert.equal(transferPaths()[0].class,'transfer-edge used');assert.equal(sequence,requests);
  console.log('PASS: actual NuSMV trace colors, every SMV state/edge, raw values, incoming inputs, YAML line 19, mode switch without rerunning');
}
