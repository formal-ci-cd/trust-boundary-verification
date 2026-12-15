"""Linux-only paired cost measurement of the closed synthetic suite."""
from __future__ import annotations

import argparse
from itertools import product
import json
from pathlib import Path
import re
import shutil
from statistics import median
import subprocess
import time

from crosscheck import parse
from levels import MEDIA, REFERENCE, RIGHTS, VALUES, save, sha

METHODS = ('bdd','sat')


def measure(folder, path, solver, request):
    path.mkdir()
    cmd = path/'request.txt'
    cmd.write_text(request)
    log = path/'solver.log'
    peak = None
    t0 = time.monotonic_ns()
    with cmd.open('rb') as f, log.open('xb') as h:
        with subprocess.Popen([solver, '-int'], cwd=folder, stdin=f, stdout=h,
                              stderr=subprocess.STDOUT) as proc:
            state = Path('/proc') / str(proc.pid) / 'status'
            while proc.poll() is None:
                if time.monotonic_ns()-t0 > 90 * 10**9:
                    proc.kill()
                    raise ValueError('timeout')
                try:
                    status = state.read_text()
                except (FileNotFoundError, ProcessLookupError):
                    continue
                m = re.search(r'^VmHWM:\s+(\d+) kB$', status, re.M)
                if m and re.search(r'^Name:\s+NuSMV$', status, re.M):
                    peak = max(peak or 0,int(m.group(1)))
                time.sleep(.002)
    elapsed = (time.monotonic_ns()-t0)/1e6
    if proc.returncode or peak is None:
        raise ValueError(f'exit={proc.returncode}, peak={peak}')
    return log.read_text().replace('NuSMV > ', ''), dict(
        time_ms=round(elapsed,3), peak_kib=peak, log=sha(log), request=sha(cmd))


def inputs(keys, mode):
    if mode == 'bdd':
        return '\n'.join(['read_model -i probes.smv', 'go', 'check_ctlspec -p "FALSE"',
            *[f'check_ctlspec -p "AG !probe_{k}"' for k in keys], 'quit', ''])
    return '\n'.join(['read_model -i probes.smv','go_bmc',
                      'check_invar_bmc_inc -a zigzag -k 1 -p "FALSE"',
                      *[f'check_invar_bmc_inc -a zigzag -k 32 -p "!probe_{k}"' for k in keys],
                      'quit', ''])


def answers(text, keys, mode):
    if mode=='sat':
        return parse(text,keys)
    if re.search(r'error|\bundefined\b|aborting|not well typed|cannot assign',text,re.I):
        raise ValueError('diagnostic')
    rows=re.findall(r'^-- specification (.*?) +is (true|false) *$',text,re.M)
    if [x[0].strip() for x in rows]!=['FALSE']+['AG !probe_'+k for k in keys] or rows[0][1]!='false':
        raise ValueError('missing BDD proof or initial state')
    return {k:r[1]=='false' for k,r in zip(keys,rows[1:],strict=True)}


def aggregate(data):
    if len(data)!=48:
        raise ValueError('incomplete cohort')
    result={}
    for method in METHODS:
        result[method]={}
        for metric in ['time_ms','peak_kib']:
            vals=[]
            for sample in data.values():
                group=sample[method]
                if len(group)!=3:
                    raise ValueError('incomplete repetition')
                vals.append(median([x[metric] for x in group]))
            result[method][metric]=dict(min=min(vals),median=median(vals),max=max(vals))
    return result


def run(source,output):
    output.mkdir()
    solver=Path(shutil.which('NuSMV')).resolve()
    model=json.loads((source/'results.json').read_text())
    if model['binaries']['NuSMV']!=sha(solver):
        raise ValueError('different solver')
    cases=model['cases']
    if set(cases)!={'-'.join(row) for row in product(MEDIA, REFERENCE, RIGHTS, VALUES)}:
        raise ValueError('different cases')
    records={key:{m:[] for m in METHODS} for key in cases}
    compared=0
    for turn in range(3):
        for i,(name,row) in enumerate(sorted(cases.items())):
            root=source/name
            if row['status']!='match' or any(sha(root/f)!=row['sha256'][f]
                                            for f in ('probes.smv','queries.json')):
                raise ValueError('model or input mismatch')
            keys=[k for k,v in json.loads((root/'queries.json').read_text()).items() if isinstance(v,str)]
            expected={k:row['answers'][k] for k in keys}
            for mode in METHODS if (turn+i)%2==0 else reversed(METHODS):
                case=output/f'{name}-{turn}-{mode}'
                text,record=measure(root,case,solver,inputs(keys,mode))
                if answers(text,keys,mode)!=expected:
                    raise ValueError('mismatched answers')
                records[name][mode].append(record)
                compared+=len(keys)
    if compared!=1872:
        raise ValueError('bad denominator')
    summary=aggregate(records)
    print(summary)
    save(output/'timings.json', dict(summary=summary,solver=sha(solver),answers=compared,
                                      cases=records,source=sha(source/'results.json')))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('source',type=Path)
    p.add_argument('output',type=Path)
    args=p.parse_args()
    run(args.source,args.output)
