"""Recompute the v2 results from the local run directory. Never run external workflows."""
from collections import Counter, defaultdict
from pathlib import Path
import json
import sys
from levels import HERE, sha, save, decode as bdd
from relay import inputs, queries, decode, score, project
from crosscheck import parse as sat
from compare_v2 import synthetic, previous
from structure_v2 import summary, plans
from intermediate import obligation

def check(ok,what):
    if not ok:
        raise ValueError(what)

def read(file):
    return json.loads(file.read_text())

def lines(file):
    return list(map(json.loads,file.read_text().splitlines()))

def unique(rows,key):
    table={r[key]:r for r in rows}
    check(len(table)==len(rows) and rows,'duplicate or empty '+key)
    return table

def effect(left,right):
    def result(r):
        return r['arg'] if r['permitted'] else None
    a,b=map(result,[left,right])
    if a==b:
        return 'unchanged'
    check(any(r['use'] and r['affected'] and r['permitted'] for r in (left,right)),'unsupported effect')
    return 'presence' if a is None or b is None else 'argument'

def controls(v):
    before=inputs(v/'relay')
    a=unique(lines(v/'r1/runs.jsonl'),'name')
    b=read(v/'sat/sat.json')['results']
    check(len(a)==168 and set(a)==set(b)==set(before),'case mismatch')
    groups=defaultdict(dict)
    answers=0
    proofs=read(v/'intermediate/results.json')['rows']
    check(set(proofs)==set(a),'missing intermediate result')
    for name,r in a.items():
        d=v/'r1'/name
        s=b[name]
        check(r['status']=='match' and r['limits']==['region-not-tracked'],name)
        check(r['smv']==sha(d/'model.smv') and r['baseline']==sha(d/'old.smv') and
              project((d/'model.smv').read_text())==(d/'old.smv').read_text(),'baseline drift')
        mapping=read(d/'model.smv.map.json')
        q=queries(mapping)
        inv=v/'intermediate'/(name+'.smv')
        expected=(d/'model.smv').read_text()+'\nDEFINE\n  probe_inconsistent := '+obligation(mapping)+';\n'
        check(inv.read_text()==expected and sha(inv)==proofs[name]['sha'],'wrong invariant')
        invlog=inv.with_suffix('.log')
        check(sha(invlog)==proofs[name]['log'] and proofs[name]['status']=='proved'
              and not sat(invlog.read_text(),['inconsistent'])['inconsistent'],'inconsistent model')
        check(read(d/'queries.json')==q and sha(d/'queries.json')==r['query'],'queries modified')
        probe=(d/'model.smv').read_text()+'\nDEFINE\n'+''.join(f'  probe_{k} := {val};\n' for k,val in q.items())
        check((d/'probes.smv').read_text()==probe and s['model']==sha(d/'probes.smv'),'solver inputs')
        log=v/'sat'/(name+'.log')
        check(s['log']==sha(log) and r['log']==sha(d/'probe.out'),'log changed')
        observed=bdd((d/'probe.out').read_text(),(d/'probe.err').read_text(),q)
        check(observed==sat(log.read_text(),list(q))==s['sat']==r['answers'],name)
        answers+=len(q)
        obs=decode(observed)
        check(obs==r['observed'] and not score(before[name],obs),name)
        medium,mode,operation,value,right=before[name]['params']
        groups['-'.join([medium,mode,operation,right])][value]=obs
    pairs={}
    for name,p in groups.items():
        check(set(p)=={'amber','blue'},'incomplete pair')
        pairs[name]=effect(p['amber'],p['blue'])
    check(len(pairs)==84,'wrong denominator')
    return dict(answers=answers,inputs=len(a),pairs=pairs,intermediate_proved=len(proofs),
                effect=dict(Counter(pairs.values())),
                privileged_use=sum(x['observed']['use'] for x in a.values()),
                binaries=read(v/'r1/versions.json'),recompiled=read(v/'recompiled.json'))

def comparisons(v,pairs):
    data=dict(**synthetic(v/'relay'),**previous())
    check(data==read(v/'comparison.json'),'SARIF changed')
    changes=[]
    for name,i in sorted(data['index'].items()):
        if '-direct-' not in name:continue
        j=data['index'][name.replace('-direct-','-replace-')]
        for suite in ('default','broad','zizmor'):
            x,y=[data['observations'][case][suite] for case in (i,j)]
            check(x==y,'different rules or spans')
        if '-amber-' in name:
            key=name.replace('-amber-','-')
            changes.append(dict(pair=key,direct=pairs[key],replace=pairs[key.replace('-direct-','-replace-')]))
    check(len(changes)==6,'missing pairs')
    return dict(controls=changes,**data)

def secondary(v):
    tw=read(v/'twins/summary.json')['cases']
    comp=read(v/'compact-twins/summary.json')['cases']
    check(len(tw)==len(comp)==24,'twin count')
    keys=set()
    for x,y in zip(tw,comp,strict=True):
        for k in ['selector','newer','replaced','origin','expected','answers']:
            check(x[k]==y[k],k)
        check(x['status']==y['status']=='match','twin')
        keys.add(tuple(x[k] for k in ['selector','newer','replaced','origin']))
    check(len(keys)==24,'duplicate twin')
    pub=read(v/'publish/results.json')
    check(len(pub)==24 and all(r['status']=='match' for r in pub.values()),'second save')
    for name,row in pub.items():
        d=v/'publish'/name
        check(sha(d/'model.smv')==row['smv'] and sha(d/'0.yml')==row['yaml'],'publish drift')
        q=read(d/'queries.json')
        order=[line.split('LEFT_')[1] for line in (d/'request.txt').read_text().splitlines()
               if line.startswith('echo LEFT_')]
        check(set(order)==set(q) and len(order)==len(q),'wrong publication probes')
        check(row['answers']==bdd((d/'probe.out').read_text(),(d/'probe.err').read_text(),
                                  {k:q[k] for k in order}),'publish answers')
    for folder,table in [('twins',tw),('compact-twins',comp)]:
        for row in table:
            d=v/folder/f"{row['selector']}-{row['newer']}-{int(row['replaced'])}"/row['origin']
            check(sha(d/'model.smv')==row['smv'],'twin drift')
            q=read(d/'queries.json')
            order=[line.split('LEFT_')[1] for line in (d/'request.txt').read_text().splitlines()
                   if line.startswith('echo LEFT_')]
            check(len(order)==len(q) and set(order)==set(q),'wrong twin probes')
            check(bdd((d/'probe.out').read_text(),(d/'probe.err').read_text(),
                      {k:q[k] for k in order})==row['answers'],'twin answers')
    return dict(twins=len(keys),equal_trust_legacy_only=sum(r['expected']['legacy'] and
                not r['expected']['trace'] for r in tw),publish=len(pub),
                published=sum(r['answers']['saved'] for r in pub.values()),
                carried=sum(r['answers']['carried'] for r in pub.values()),
                joint=sum(r['answers']['joint'] for r in pub.values()))

def cohort(v):
    results={}
    trials={}
    for name in ('normal','structure'):
        rows=lines(v/name/'rows.jsonl')
        trials[name]=rows
        stats=summary(rows)
        meta=read(v/name/'summary.json')
        check(all(stats[k]==meta[k] for k in stats),'summary drift')
        results[name]=meta
    for x,y,n in zip(trials['normal'],trials['structure'],plans(v),strict=True):
        check(x['siblings']==y['siblings']==len(n['files'])-1,'sibling count')
        for mode in ['single','multi']:
            for k in ['sha','status','reason','coverage','objects','jobs']:
                check(x[mode].get(k)==y[mode].get(k),'model drift')
    chosen={r['id'] for r in trials['normal'] if r['multi'].get('reason')=='resource-bound'
            or r['multi'].get('witness')=='timeout'}
    for name in ('shared','compact','save'):
        tests=unique(lines(v/(name+'.jsonl')),'id')
        check(set(tests)==({238} if name=='save' else chosen),'retry coverage')
        results[name]=list(tests.values())
    return results

def audit(v):
    primary=controls(v)
    return dict(primary=primary,comparison=comparisons(v,primary['pairs']),
                extra=secondary(v),cohort=cohort(v))

if __name__=='__main__':
    result=audit(Path(sys.argv[1]))
    p=result['primary']
    print(p['inputs'],p['answers'],p['effect'],result['extra'])
    if len(sys.argv)>2:
        dest=Path(sys.argv[2])
        check(not dest.exists(),'destination exists')
        save(dest,result)
    else:
        check(result==read(HERE/'results/v2.json'),'published summary changed')
