"""Additional consistency obligations over every reachable state of the synthetic models."""
from pathlib import Path
from collections import Counter
import json
import shutil
import subprocess
import sys
from levels import sha,save
from crosscheck import parse

def obligation(m):
    tags=m['lineage']
    terms=[f'({tag} & !{member})' for member,tag in tags['snapshots'].items()]
    for channel,tag in tags['states'].items():
        if channel.startswith('file_'):
            exists=channel.removesuffix('_shared')
            terms.append(f'({tag} & !({channel} & {exists}))')
    for site in m['use_sites']:
        if site['kind']=='file-read':
            read=tags['reads'][site['symbol']]
            terms.append(f"({read} & !{site['content_flag']})")
    if not tags['reads'] or not tags['snapshots'] or not tags['states']:
        raise ValueError('no observation')
    return ' | '.join(terms)

def run(src,out):
    out.mkdir()
    solver=shutil.which('NuSMV')
    rows={}
    for log in (src/'runs.jsonl').read_text().splitlines():
        r=json.loads(log)
        name=r['name']
        d=src/name
        if name in rows or sha(d/'model.smv')!=r['smv']:
            raise ValueError('input drift')
        m=json.loads((d/'model.smv.map.json').read_text())
        prop=obligation(m)
        target=out/(name+'.smv')
        target.write_text((d/'model.smv').read_text()+'\nDEFINE\n  probe_inconsistent := '+prop+';\n')
        request=f'''read_model -i {target.name}
go_bmc
check_invar_bmc_inc -a zigzag -k 1 -p "FALSE"
check_invar_bmc_inc -a zigzag -k 32 -p "!probe_inconsistent"
quit
'''
        row=dict(sha=sha(target))
        try:
            rc=subprocess.run([solver,'-int'],cwd=out,input=request.encode(),stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT,timeout=90)
            path=target.with_suffix('.log')
            path.write_bytes(rc.stdout)
            if rc.returncode:
                raise ValueError('process error')
            bad=parse(path.read_text(),['inconsistent'])['inconsistent']
            row.update(status='counterexample' if bad else 'proved',log=sha(path))
        except (ValueError,subprocess.TimeoutExpired) as e:
            row.update(status='unknown',error=str(e))
        rows[name]=row
    if len(rows)!=168:
        raise ValueError('missing run')
    stats=dict(Counter(r['status'] for r in rows.values()))
    save(out/'results.json',dict(summary=stats,rows=rows))
    print(stats)

if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
