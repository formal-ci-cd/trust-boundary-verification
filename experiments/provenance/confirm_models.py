"""Verify the release still emits each model and the exact probes used to interpret it."""
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from levels import sha,save
from relay import inputs,compile_pair,queries

def expand(text):
    entries=re.findall(r'^  (cache_save_guard_\d+) := (.+);$',text,re.M)
    expr=dict(entries)
    if len(expr)!=len(entries):
        raise ValueError('duplicate definition')
    bare=re.sub(r'^  cache_save_guard_\d+ := .+;\n','',text,flags=re.M)
    bare=bare.replace('\nDEFINE\nASSIGN\n','\nASSIGN\n')
    return re.sub(r'\bcache_save_guard_\d+\b',lambda m:expr[m[0]],bare),len(expr)

def run(root,release,baseline,dest):
    checked=0
    saves=0
    for name,row in inputs(root/'relay').items():
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            original=root/'r1'/name
            for file in row['inputs']:
                shutil.copyfile(root/'relay/cases'/name/file,d/file)
            m=compile_pair(d,release,baseline)
            save(d/'queries.json',queries(m))
            for f in ['model.smv','old.smv','model.smv.map.json','queries.json']:
                if sha(d/f)!=sha(original/f):
                    raise ValueError('model changed '+name+' '+f)
            src=m['lineage']['source']
            subprocess.run([release,'compile',*sorted(p.name for p in d.glob('*.yml')),
                            '--scenario','scenario.json','--trace-write-scope','contents',
                            '--trace-member-receipts','--trace-uses','--trace-lineage',src,
                            '--share-cache-save-guards','--output','saved.smv'],
                            cwd=d,capture_output=True,check=True)
            expanded,count=expand((d/'saved.smv').read_text())
            if expanded!=(d/'model.smv').read_text():
                raise ValueError('save substitution changed '+name)
            checked+=1
            saves+=int(count>0)
    print(checked,saves)
    save(dest,dict(rebuilt=checked,with_save_guards=saves,compiler=sha(release),reference=sha(baseline)))

if __name__=='__main__':
    run(*(Path(p).resolve() for p in sys.argv[1:]))
