"""Recompute the headline figures from the committed evidence, without the 1.4 GB archive."""
from collections import Counter
import json
from statistics import median

from audit import require
from levels import HERE, MEDIA, REFERENCE, RIGHTS, VALUES, product, expected, classify, pair, sha
from paired import aggregate
from structure import SELECTION


def load(name):
    return json.loads((HERE/'results'/(name+'.json')).read_text())


def check():
    levels = load('levels')
    for name, digest in levels['protocol'].items():
        require(sha(HERE/name)==digest, name)
    rows = levels['cases']
    population = {'-'.join(parts) for parts in product(MEDIA, REFERENCE, RIGHTS, VALUES)}
    require(set(rows)==population, 'missing inputs')
    for name, row in rows.items():
        medium, mode, right, value = name.split('-')
        require(classify(row['bdd'])==row['assessed']==expected(mode, right, value), name)
        require(row['sat']=={k:v for k,v in row['bdd'].items() if k not in ('joint','l2')}, name)
    n = sum(len(x['bdd']) for x in rows.values())
    m = sum(len(x['sat']) for x in rows.values())
    require((n,m)==(392,312), 'wrong denominators')
    pairs = {}
    for parts in product(MEDIA, REFERENCE, RIGHTS):
        key = '-'.join(parts)
        result = pair(*(rows[key+'-'+v]['assessed'] for v in VALUES))
        require(result==levels['pairs'][key]['actual']==levels['pairs'][key]['expected'],key)
        pairs[key] = result
    require(len(levels['pairs'])==len(pairs)==24, 'missing pairs')
    require(Counter(pairs.values())=={True:2,False:18,None:4}, 'effect verdicts')
    for field,want in [('l1',{True:24,False:24}),('l2',{True:12,False:28,None:8}),
                       ('possible',{True:16,False:32})]:
        require(Counter(x['assessed'][field] for x in rows.values())==want, field)
    print(f'三段階　48入力，BDD {n}回答，SAT共通 {m}回答．模擬操作への影響 2組，変化なし18組，未表現4組')
    twins = load('selection')['cases']
    for a,b,c,d in product(('A','B','neither'),'AB','AB','01'):
        result = twins[f'exact-{a}_new-{b}_untrusted-{c}_replace-{d}']
        chosen = b if a=='neither' else a
        terms = result['actual']
        require(terms==result['expected'] and terms['value'], 'wrong content or selection')
        for k in 'AB':
            require(terms['source'+k]==terms['received'+k]==(chosen==k),'wrong receipt')
            require(terms['l1'+k]==(k==chosen==c),'wrong origin')
        require(terms['use']==(chosen==c and d=='0'), 'wrong read')
    require(len(twins)==24, 'wrong twin count')
    print('同値のCache　24入力で選択元と上書き後の利用を照合')
    comparison = load('comparison')
    evidence = comparison['observations']
    idx = comparison['index']
    require(len(evidence)==36 and set(idx)==population and set(idx.values())==set(evidence), 'comparison cohort')
    diffs = set()
    observed = set()
    for case in comparison['comparisons']:
        f,s = case['first'],case['second']
        observed.add((f,s))
        for suite in ['default','broad','zizmor']:
            require(case['unchanged'][suite] and all(evidence[idx[f+'-'+v]][suite]==
                    evidence[idx[s+'-'+v]][suite] for v in VALUES), 'different rule counts')
        require(case['mock_changed']==(pairs[f]!=pairs[s]), 'wrong comparison')
        if case['mock_changed']:
            diffs.add((f,s))
    require(len(observed)==8 and len(diffs)==4,'incomplete comparison')
    print('既存手法　規則別警告数が不変の8比較のうち模擬操作への影響が変化したもの4比較')
    cost=load('timings')
    require(set(cost['cases'])==population and cost['answers']==m*6, 'incomplete timings')
    require(aggregate(cost['cases'])==cost['summary'], 'timing summary')
    faster=sum(median(v['time_ms'] for v in x['bdd']) < median(v['time_ms'] for v in x['sat'])
               for x in cost['cases'].values())
    print(f'合成例の時間比較　BDDの中央値が低い入力 {faster}/48')
    corpus=load('structure')
    for source in ('mac','xeon'):
        sample=corpus[source]
        require(sample['selection']==SELECTION and sample['distinct_contents']==498, 'selection drift')
        for group,n,c,objects in [('pilot',100,96,15),('remaining',400,359,80),('all',500,455,95)]:
            section=sample[group]
            require(section['n']==n and section['statuses']=={'converted':c,'rejected':n-c}, group)
            require(section['has_objects']==objects and section['coverage']=={'unknown-coverage':c}, group)
            if source=='xeon':
                require(section['loading']=={'loaded':c} and sum(section['rejection_reasons'].values())==n-c,group)
    print('一般OSS　変換と読込み455/500，未受理45，保存物の候補あり95．安全性の採点は対象外')


if __name__=='__main__':
    check()
