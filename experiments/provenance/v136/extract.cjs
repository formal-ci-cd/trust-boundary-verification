// Strictly local, two fixed toy archives. No Action entrypoint or network calls.
const fs=require('node:fs');
const path=require('node:path');
const crypto=require('node:crypto');
const assert=require('node:assert/strict');
const {once}=require('node:events');
const {Readable}=require('node:stream');

function verified(source, hash) {
  const bytes=fs.readFileSync(source);
  assert.equal(crypto.createHash('sha256').update(bytes).digest('hex'), hash);
  return bytes;
}
const js=verified('/reference/download-artifact.js','02c2cf24c5b60ae4b3f8d71d3cc85e2e6433dbdf106a38fee7ec3f1c96e2d18e').toString();
const marker='// Load entry module and return exports';
const pos=js.indexOf(marker);
assert.ok(pos>0 && pos===js.lastIndexOf(marker));
assert.ok(js.includes('const unzip_stream_1 = __importDefault(__nccwpck_require__(69340))'));
assert.ok(js.includes('unzip_stream_1.default.Extract({ path: directory })'));
const base=fs.mkdtempSync('/tmp/fixture-');
const mod=path.join(base,'test.cjs');
fs.writeFileSync(mod,js.slice(0,pos)+'\nmodule.exports=__nccwpck_require__(69340);\n})();\n',{flag:'wx'});
const unzip=require(mod);
async function main() {
  const results=[];
  const hashes=['66e1715d9dc7cabb68565c1b1f355915ee2ef23cf5b040cf9ae4af71729f7644','86e70eac3ab3ff290fbac6f0ea81ea0b802b1c9d0b43f6d50285ba77bc55f5f2'];
  for(const [i,name] of ['sample.txt','nested/sample.txt'].entries()) {
    const zip=verified('/data/sample'+i+'.zip',hashes[i]);
    for(const previous of [null,'blue\n','amber\n']) {
      for(const extract of [false,true]) {
        const folder=fs.mkdtempSync(path.join(base,'reader-'));
        const file=path.join(folder,name);
        const when=946684800;
        if(previous!==null) {
          fs.mkdirSync(path.dirname(file),{recursive:true});
          fs.writeFileSync(file,previous,{flag:'wx'});
          fs.utimesSync(file,when,when);
          assert.equal(fs.statSync(file).mtimeMs,when*1000);
        }
        if(extract) {
          const stream=unzip.Extract({path:folder});
          const complete=once(stream,'close');
          Readable.from([zip]).pipe(stream);
          await complete;
        }
        const after=fs.existsSync(file)?fs.readFileSync(file,'utf8'):null;
        const written=after!==null && fs.statSync(file).mtimeMs!==when*1000;
        assert.equal(after,extract?'amber\n':previous);
        assert.equal(written,extract);
        results.push({name,previous,extract,after,written});
      }
    }
  }
  assert.equal(results.length,12);
  console.log(JSON.stringify(results,null,2));
}
main().catch(e=>{console.error(e);process.exitCode=1;});
