"""Replay the pinned cohort with a one-step existence witness, no security queries."""
from collections import Counter
from pathlib import Path
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from sample import digest, extract_by_hash
from structure import rejection, VERDICTS

PLAN = '76f8f3b47f0c9a2ab1b71840b80d533c26770563d402be75c2e32fa050beeb8d'
REQUEST = b'read_model -i model.smv\ngo_bmc\ncheck_ltlspec_bmc_onepb -p "FALSE" -k 1 -l X\nquit\n'

def witness(text):
    if re.search(r'error|\bundefined\b|aborting|not well typed|cannot assign',text,re.I):
        return 'diagnostic'
    if (re.findall(r'-- specification\s+FALSE\s+is (\w+)',text) == ['false']
            and re.findall(r'-> State: (\d+\.\d+) <-',text) == ['1.1','1.2']):
        return 'one-step'
    return 'unconfirmed'

def item(binary, solver, files, row, siblings, retry=False):
    primary = row['primary']
    if row['ambiguous'] or primary not in row['files']:
        return dict(status='ambiguous')
    with tempfile.TemporaryDirectory() as td:
        wd = Path(td)
        for name,key in row['files'].items():
            if name != primary and not siblings:
                continue
            target = wd/Path(name).name
            if target.exists():
                return dict(status='filesystem-collision')
            source = files/(key+'.yml')
            if not source.is_file() or digest(source) != key:
                raise ValueError('missing or changed file')
            target.write_bytes(source.read_bytes())
        cmd = [binary, 'compile', './'+Path(primary).name, '--output','model.smv']
        if retry:
            cmd.append('--no-job-limit')
        proc = subprocess.run(cmd, cwd=wd, capture_output=True)
        if proc.returncode:
            return dict(status='reject' if proc.returncode==1 else 'process-error',
                        reason=rejection(proc.stderr.decode(errors='replace')))
        info = json.loads((wd/'model.smv.map.json').read_text())
        if info['verdict'] not in VERDICTS:
            raise ValueError('bad manifest')
        result = dict(status='converted', sha=digest(wd/'model.smv'), jobs=len(info['ir']['jobs']),
                      coverage=info['verdict'], objects=bool(info['objects']))
        start = time.monotonic()
        try:
            run = subprocess.run([solver,'-int'],input=REQUEST,cwd=wd,timeout=90,
                                 stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
            result['witness'] = 'process-error' if run.returncode else witness(run.stdout.decode(errors='replace'))
            result['log_sha'] = hashlib.sha256(run.stdout).hexdigest()
        except subprocess.TimeoutExpired:
            result['witness'] = 'timeout'
        result['seconds'] = round(time.monotonic()-start,4)
        return result

def summary(rows):
    if len(rows)!=500 or [r['id'] for r in rows]!=list(range(500)):
        raise ValueError('incomplete')
    result = dict(n=len(rows), multiple=sum(r['siblings']>0 for r in rows),
                  ambiguous=sum(bool(r['ambiguous']) for r in rows))
    for col in ['single','multi','extended']:
        runs = [r[col] for r in rows]
        result[col] = dict(status=dict(Counter(x['status'] for x in runs)),
            reasons=dict(Counter(x['reason'] for x in runs if 'reason' in x)),
            witness=dict(Counter(x['witness'] for x in runs if 'witness' in x)),
            coverage=dict(Counter(x['coverage'] for x in runs if 'coverage' in x)),
            objects=sum(x.get('objects',False) for x in runs))
    for a,b in [('single','multi'),('multi','extended')]:
        result[a+'_'+b] = dict(Counter(r[a]['status']+'->'+r[b]['status'] for r in rows))
        result[a+'_'+b+'_changed'] = sum(r[a]['sha']!=r[b]['sha'] for r in rows if 'sha' in r[a] and 'sha' in r[b])
    return result

def run(binary, base, out, extend=False):
    solver = shutil.which('NuSMV')
    out.mkdir()
    with (out/'rows.jsonl').open('x') as stream:
        for i,row in enumerate(plans(base)):
            a=item(binary,solver,base/'files',row,False)
            n=len(row['files'])-1
            b=item(binary,solver,base/'files',row,True) if n else a
            c=b
            if extend and b.get('reason')=='resource-bound':
                # This attempt previously exceeded 20 GiB during serialization.
                # Run the bounded, factored follow-up separately in retry_v2.py.
                c=(dict(status='deferred-size') if i==238
                   else item(binary,solver,base/'files',row,True,True))
            print(json.dumps(dict(id=i,siblings=n,ambiguous=row['ambiguous'],single=a,multi=b,extended=c)),file=stream,flush=True)
            if i%50==49:
                print(i+1,flush=True)
    report=summary(list(map(json.loads,(out/'rows.jsonl').read_text().splitlines())))
    report.update(compiler=digest(binary),solver=digest(Path(solver)),plan=PLAN,extended_retry=extend)
    (out/'summary.json').write_text(json.dumps(report,indent=2)+'\n')
    print(report)

def plans(base):
    f=base/'neighbors.json'
    if digest(f)!=PLAN:
        raise ValueError('different neighbors')
    return json.loads(f.read_text())

if __name__=='__main__':
    if sys.argv[1]=='extract':
        root=Path(sys.argv[2])
        extract_by_hash(Path(sys.argv[3]), {v for row in plans(root) for v in row['files'].values()},root/'files')
    else:
        run(Path(sys.argv[1]).resolve(),Path(sys.argv[2]),Path(sys.argv[3]),sys.argv[4:]==['--extend'])
