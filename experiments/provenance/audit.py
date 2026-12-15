"""Reconcile both machines and build compact, aggregate-only evidence."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import argparse
import tarfile

from levels import sha, save, classify, pair, expected, VALUES, MEDIA, RIGHTS, REFERENCE, product
from paired import aggregate
from structure import SELECTION, stats


def require(test, explanation):
    if not test:
        raise ValueError(explanation)


def read(root):
    return json.loads(root.read_text())


def validate_levels(bdd, sat):
    cases = bdd['cases']
    keys = {'-'.join(v) for v in product(MEDIA,REFERENCE,RIGHTS,VALUES)}
    require(set(cases)==keys==set(sat['results']), 'population mismatch')
    results = {}
    for k, obs in cases.items():
        medium, mode, right, value = k.split('-')
        require(obs['status']=='match' and obs['expected']==expected(mode,right,value),k)
        require(not sat['results'][k]['differs'], 'SAT status mismatch')
        actual = classify(obs['answers'])
        require(actual == obs['actual'] == expected(mode,right,value), k)
        reference = {p:v for p,v in obs['answers'].items() if p not in ['joint','l2']}
        require(reference==sat['results'][k]['sat'], 'SAT mismatch '+k)
        results[k] = dict(assessed=actual, bdd=obs['answers'], sat=reference,
                          model=obs['sha256']['model.smv'], probes=obs['sha256']['probes.smv'])
    require(sum(len(v['bdd']) for v in results.values())==392, 'wrong BDD total')
    require(sum(len(v['sat']) for v in results.values())==312, 'wrong SAT total')
    require(len(bdd['pairs'])==24, 'wrong pair count')
    for name, p in bdd['pairs'].items():
        actual = pair(*(results[name+'-'+v]['assessed'] for v in VALUES))
        require(p['status']==('unexpressed' if actual is None else 'match'), 'wrong pair status')
        require(p['actual']==actual==p['expected'], 'wrong paired verdict')
    require(bdd['summary']==dict(inputs=48, match=48, mismatch=0, unknown=0,
            pairs=24, pairs_match=20, pairs_mismatch=0, pairs_unknown=0,
            pairs_unexpressed=4, solver_answers=392), 'unexpected BDD summary')
    require(sat['summary']==dict(inputs=48, differences=0, unknown_runs=0, answers=312),
            'unexpected SAT summary')
    return results


def two_machines(root,out):
    local = read(root/'levels4/results.json')
    rows = validate_levels(local, read(root/'cross2/sat.json'))
    for name, case in local['cases'].items():
        for f, digest in case['sha256'].items():
            require(sha(root/'levels4'/name/f)==digest, 'local evidence changed')
    for name,item in read(root/'cross2/sat.json')['results'].items():
        require(sha(root/'cross2'/(name+'.log')) == item['log'], name)
    with tarfile.open(root/'xeon-json.tar.gz') as t:
        b = t.extractfile('levels/results.json').read()
        xeon = json.loads(b)
        cross = json.load(t.extractfile('sat/sat.json'))
    require(rows==validate_levels(xeon, cross), 'platform differences')
    require(local['protocol']==xeon['protocol'], 'different protocols')
    for k in rows:
        for f in ('scenario.json','queries.json','request.txt','model.smv.map.json'):
            require(local['cases'][k]['sha256'][f]==xeon['cases'][k]['sha256'][f], f)
    t = read(root/'xeon-timings.json')
    require(t['source']==hashlib.sha256(b).hexdigest(), 'wrong timing input')
    require(t['solver']==xeon['binaries']['NuSMV'] and set(t['cases'])==set(rows), 'timing')
    require(t['answers']==1872 and aggregate(t['cases'])==t['summary'], 'timing metrics')
    twins=read(root/'twins1/summary.json')
    for name, row in twins['cases'].items():
        for f,digest in row['sha256'].items():
            require(sha(root/'twins1'/name/f)==digest, 'selection evidence changed')
    require(len(twins['cases'])==24 and all(v['status']=='match' and v['expected']==v['actual']
            for v in twins['cases'].values()), 'selection controls')
    save(out/'levels.json',dict(summary=local['summary'],cases=rows,pairs=local['pairs'],
                                binaries=dict(mac=local['binaries'],xeon=xeon['binaries']),
                                protocol=local['protocol']))
    save(out/'selection.json',dict(summary=twins['summary'], cases={
        name:{k:row[k] for k in ['expected','actual']} for name,row in twins['cases'].items()}))
    save(out/'timings.json',t)
    for kind in ('l1','l2','possible'):
        print(kind,Counter(v['assessed'][kind] for v in rows.values()))


def corpus(root,out):
    mac = read(root/'cohort/summary.json')
    xeon = read(root/'loaded/summary.json')
    require(mac['selection']==xeon['selection']==SELECTION, 'different selections')
    for f,s in [('cohort',mac),('loaded',xeon)]:
        require(sha(root/f/'observations.jsonl')==s['observations_digest'], f)
    left,right = [[json.loads(row) for row in (root/f/'observations.jsonl').read_text().splitlines()]
                   for f in ['cohort','loaded']]
    require(len(left)==len(right)==500, 'invalid population')
    for logs,summary in [(left,mac),(right,xeon)]:
        for group,items in [('all',logs), ('pilot',logs[:100]), ('remaining',logs[100:])]:
            check=stats(items)
            for name,record in summary[group].items():
                require(check[name]==record,'aggregate drift: '+group+' '+name)
    common=('status','coverage','jobs','steps','variables','has_objects','diagnostics')
    for key in common:
        require([row.get(key) for row in left]==[row.get(key) for row in right], key)
    require(sum(xeon['all']['loading'].values())==xeon['all']['statuses']['converted'],'denominator')
    save(out/'structure.json',dict(mac=mac,xeon=xeon,matched_fields=list(common)))
    print(xeon['all']['loading'],xeon['all']['rejection_reasons'])


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('root',type=Path)
    parser.add_argument('out',type=Path)
    a=parser.parse_args()
    a.out.mkdir()
    two_machines(a.root,a.out)
    corpus(a.root,a.out)
