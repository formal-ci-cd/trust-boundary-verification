"""Independent solving mode for all state predicates, using exactly the BDD input."""
from pathlib import Path
import json
import sys
import shutil
import subprocess
from crosscheck import parse
from levels import sha,save

def run(source,out):
    solver=Path(shutil.which('NuSMV'))
    if sha(solver)!=json.loads((source/'versions.json').read_text())['solver']:
        raise ValueError('different solver')
    out.mkdir()
    rows={}
    for row in map(json.loads,(source/'runs.jsonl').read_text().splitlines()):
        name=row['name']
        if name in rows:
            raise ValueError('duplicate input')
        d=source/name
        keys=list(row.get('answers',{}))
        if not keys:
            rows[name]=dict(unknown='no BDD result')
            continue
        cmd=['read_model -i probes.smv','go_bmc','check_invar_bmc_inc -a zigzag -k 1 -p "FALSE"']
        cmd.extend(f'check_invar_bmc_inc -a zigzag -k 32 -p "!probe_{k}"' for k in keys)
        req='\n'.join([*cmd,'quit',''])
        (out/(name+'.request')).write_text(req)
        log=out/(name+'.log')
        try:
            p=subprocess.run([solver,'-int'],input=req.encode(),stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT,timeout=90,cwd=d)
            log.write_bytes(p.stdout)
            if p.returncode:
                raise ValueError('solver exit')
            a=parse(log.read_text(),keys)
            rows[name]=dict(log=sha(log),sat=a,model=sha(d/'probes.smv'),
                            diff=[k for k in keys if a[k]!=row['answers'][k]])
        except (subprocess.TimeoutExpired,ValueError) as exc:
            rows[name]=dict(unknown=str(exc))
        with (out/'progress.jsonl').open('a') as f:
            print(json.dumps(dict(name=name,**rows[name])),file=f)
    summary=dict(inputs=len(rows),answers=sum(len(x.get('sat',{})) for x in rows.values()),
                 differences=sum(len(x.get('diff',[])) for x in rows.values()),
                 unknown_runs=sum('unknown' in x for x in rows.values()))
    print(summary)
    save(out/'sat.json',dict(summary=summary,results=rows))

if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
