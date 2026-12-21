// Offline unit test for two pinned file selectors. Neither entry action is started.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const cp = require('node:child_process');
const sha = blob => crypto.createHash('sha256').update(blob).digest('hex');
const source = fs.readFileSync('/data/plan.json');
assert.ok([
  '648f7fe7d6b70cb237cf73d06a901983e12cd0663ac44fbfc7c33d6f2e6623c4',
  'b440f7def81e84b197f2d668e6526eead06821220f1c3bf34335baa8d3bc38dc',
].includes(sha(source)));
const plan=JSON.parse(source);
const home=fs.mkdtempSync('/tmp/selection-');
function component(name, hash, split, id) {
  const blob=fs.readFileSync('/official/'+name+'.js');
  assert.equal(sha(blob),hash);
  const original=blob.toString();
  const offset=original.indexOf(split);
  assert.ok(offset>0 && offset===original.lastIndexOf(split));
  const file=path.join(home,name+'.cjs');
  fs.writeFileSync(file,original.slice(0,offset)+'\nmodule.exports = __nccwpck_require__(' + id + ');\n})();\n',{flag:'wx'});
  return require(file);
}
const {findFilesToUpload}=component('upload-artifact',
  '0165b8a75330f3228f2c7a234b4ff8a107b9139c2b519147f4c8e9fe99b262d8',
  '// Load entry module and return exports',8725);
const {resolvePaths,getCacheVersion}=component('cache',
  '5274b49a495e746792cb5f50a6068f780eb5080b8510a9dbbd905e350d8d8f07',
  '// This entry need to be wrapped in an IIFE because it need to be in strict mode.',8299);
function archive(entries) {
  if(!entries.length)return [];
  assert.ok(entries.every(x=>/^(out|other)(\/[a-z.]+)*$/.test(x)));
  const tar=cp.execFileSync('/usr/bin/tar',['-cf','-','--',...entries]);
  const members=cp.execFileSync('/usr/bin/tar',['-tf','-'],{input:tar,encoding:'utf8'});
  return [...new Set(members.trim().split('\n').filter(p=>!p.endsWith('/')))].sort();
}
async function main(){
  const results={};
  for(const [key,x] of Object.entries(plan)){
    const wd=path.join(home,key);
    fs.mkdirSync(wd);
    process.chdir(wd);
    process.env.GITHUB_WORKSPACE=wd;
    for(const f of x.paths){
      if(f.endsWith('/'))fs.mkdirSync(f,{recursive:true});
      else{
        fs.mkdirSync(path.dirname(f),{recursive:true});
        fs.writeFileSync(f,'sample\n',{flag:'wx'});
      }
    }
    const record={};
    for(const hidden of [false,true]){
      const label=hidden?'include':'default';
      try {
        const a=await findFilesToUpload(x.globs.join('\n'),hidden);
        record[label]={
          root:path.relative(wd,a.rootDirectory),
          files:a.filesToUpload.map(f=>path.relative(wd,f)).sort(),
          members:a.filesToUpload.map(f=>path.relative(a.rootDirectory,f)).sort(),
        };
      } catch (e) {
        if(e.code!=='ENOTDIR')throw e;
        record[label]={error:e.code};
      }
    }
    let matches;
    try {matches=await resolvePaths(x.globs);}
    catch(e) {
      if(e.code!=='ENOTDIR')throw e;
      record.cache={error:e.code};
    }
    if(matches)record.cache={entries:matches.sort(),files:archive(matches),version:getCacheVersion(x.globs,'zstd')};
    results[key]=record;
  }
  process.stdout.write('RESULT '+JSON.stringify(results)+'\n');
}
main().catch(e=>{console.error(e);process.exitCode=1;});
