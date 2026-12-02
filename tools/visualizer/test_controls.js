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
Object.assign(elements.scenario,{value:'{}'}); elements.steps.value='40'; elements.seconds.value='30'; elements.speed.value='700'; elements.mode.value='simulate'; elements.follow.checked=true;
let interval, pending, sequence=0, submitted;
const files=[{name:'producer.yml',text:'one\ntwo\nthree'},{name:'consumer.yml',text:'a\nb\nc'}];
const location=(file,start)=>({file,start,end:start});
const view={model_id:'model',model_sha256:'hash',files,jobs:[0,1].map(i=>({index:i,id:'job'+i,run:i,original_id:'job'+i,nodes:[{id:i+':s0',state:'s0',label:'step',source:'source',location:location(files[i].name,2)}]})),edges:[],unprojected_rules:[],projection:'projection',manifest:{properties:{no_privileged_untrusted_use:'expr'},primary_property:'no_privileged_untrusted_use',variables:{},objects:[],ir:{diagnostics:[]}}};
const frame=(event,changes={})=>({values:{pc_j0:'s0',pc_j1:'s0',privileged_untrusted_use:'FALSE'},inputs:{actor:'1'},changes,event});
const result={model_id:'model',kind:'verify',status:'completed-within-finite-model',initial_states_nonempty:true,command_exit_code:0,properties:[{expression:'expr',value:false}],witnesses:[{property:'expr',states:[frame(null),frame({job:0,from:'0:s0',to:'0:s0',kind:'success',label:'producer',location:location('producer.yml',2)},{file:'TRUE'}),frame({job:1,from:'1:s0',to:'1:s0',kind:'skipped',label:'consumer',location:location('consumer.yml',3)})]}]};
const jobs=new Map();
const context={document:{getElementById:id=>elements[id],createElement:()=>new Element(),createElementNS:()=>new Element()},window:{addEventListener(){}},TextDecoder,Uint8Array,Date,console,setTimeout,clearInterval:()=>{interval=null;},setInterval:fn=>{interval=fn;return 1;},fetch:async (url,options)=>{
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
  elements.generate.click(); await drain(); assert.equal(elements.position.max,2); assert.deepEqual(highlight(),[]);
  elements.next.click(); assert.deepEqual(highlight(),[2]); assert.equal(elements.source.dataset.file,'producer.yml');
  const source=elements['source-location'].textContent;
  elements.next.click(); assert.equal(elements.source.dataset.file,'consumer.yml'); assert.deepEqual(highlight(),[3]); assert.match(elements.source.querySelector('.highlight').className,/skipped/);
  elements.previous.click(); assert.equal(elements['source-location'].textContent,source);
  elements.position.value='2'; elements.position.oninput(); assert.deepEqual(highlight(),[3]);
  elements.first.click(); elements.play.click(); interval(); assert.deepEqual(highlight(),[2]); elements.play.click(); assert.equal(interval,null);
  result.status='timeout'; result.properties=[{expression:'expr',value:true}]; result.witnesses=[];
  elements.generate.click(); await drain(); assert.match(elements.status.textContent,/時間切れ/); assert.doesNotMatch(elements.status.textContent,/モデル内不達/);
  let release; pending=new Promise(resolve=>{release=resolve;});
  elements.generate.click(); await drain(); await add('extra.yml','new input'); release(); await drain(); pending=null;
  assert.equal(elements.generate.disabled,true); assert.equal(elements.play.disabled,true); assert.equal(elements['position-label'].textContent,'経路なし');
  assert.equal(elements['file-count'].textContent,'3ファイル');
  console.log('PASS: additive file selection, duplicates, clear, source sync, back/seek, playback/pause, timeout stays unknown, stale result invalidation, entry order');
})().catch(error=>{console.error(error);process.exitCode=1;});
