"""Resource sensitivity, separate from the original, unchanged 500-row denominator."""
import json
from pathlib import Path
import resource
import shutil
import subprocess
import sys
import tempfile
from sample import digest
from structure import rejection
from structure_v2 import plans, REQUEST, witness

def bound_file():
    size=512*1024*1024
    resource.setrlimit(resource.RLIMIT_FSIZE,(size,size))

def retry(binary,root,selected,extend,compact,share_save):
    with tempfile.TemporaryDirectory() as td:
        wd=Path(td)
        for name,key in selected['files'].items():
            source=root/'files'/(key+'.yml')
            if digest(source)!=key:
                raise ValueError('file drift')
            with (wd/Path(name).name).open('xb') as f:
                f.write(source.read_bytes())
        args=[binary,'compile','./'+Path(selected['primary']).name,'--compact-cache-priority' if compact else '--share-cache-guards','--output','model.smv']
        if share_save:
            args.append('--share-cache-save-guards')
        if extend:
            args.append('--no-job-limit')
        p=subprocess.run(args,cwd=wd,capture_output=True,preexec_fn=bound_file)
        if p.returncode:
            return dict(status='unconfirmed',code=p.returncode,reason=rejection(p.stderr.decode(errors='replace')))
        model=wd/'model.smv'
        m=json.loads((wd/'model.smv.map.json').read_text())
        row=dict(status='converted',sha=digest(model),size=model.stat().st_size,
                 jobs=len(m['ir']['jobs']),objects=bool(m['objects']),coverage=m['verdict'])
        if row['size']>128*1024*1024:
            row.update(witness='deferred-size')
            return row
        try:
            p=subprocess.run(['NuSMV','-int'],cwd=wd,input=REQUEST,stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT,timeout=90)
            row['exit_code']=p.returncode
            row['witness']=witness(p.stdout.decode(errors='replace')) if not p.returncode else 'process-error'
        except subprocess.TimeoutExpired:
            row['witness']='timeout'
        return row

if __name__=='__main__':
    binary,root,dest=map(Path,sys.argv[1:4])
    compact='--compact' in sys.argv[4:]
    share_save='--share-save' in sys.argv[4:]
    binary=binary.resolve()
    cohort=plans(root)
    obs=list(map(json.loads,(root/'normal/rows.jsonl').read_text().splitlines()))
    if len(obs)!=500 or [x['id'] for x in obs]!=list(range(500)):
        raise ValueError('baseline changed')
    with dest.open('x') as f:
        for x in sorted(obs,key=lambda r:r['id']==238):
            i=x['id']
            b=x['multi']
            extend=b.get('reason')=='resource-bound'
            if '--largest' in sys.argv[4:] and i!=238:
                continue
            if extend or b.get('witness')=='timeout':
                row=dict(id=i,extended=extend,compact=compact,share_save=share_save,compiler=digest(binary),**retry(binary,root,cohort[i],extend,compact,share_save))
                print(json.dumps(row),file=f,flush=True)
                print(i,row['status'],row.get('size'),row.get('witness'),flush=True)
