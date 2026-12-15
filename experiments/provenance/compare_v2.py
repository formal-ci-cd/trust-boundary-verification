"""Compare the submitted synthetic YAML byte-for-byte. Public pairs use prior tables only."""
from collections import Counter
import csv
import json
from pathlib import Path
import sys
from levels import sha,save,HERE,VALUES
from relay import inputs
from tools_comparison import checked_run
from compare import locations

def synthetic(root):
    tools=root/'tools'
    rows=inputs(root)
    observations={}
    index={}
    for name,row in rows.items():
        if 'static' not in row:
            continue
        case=row['static']
        index[name]=case
        files=sorted((tools/'inputs'/case/'.github/workflows').glob('*.yml'))
        if not files or {f.name:sha(f) for f in files}!={k:v for k,v in row['inputs'].items() if k.endswith('.yml')}:
            raise ValueError('input mismatch')
        if case in observations:
            continue
        observations[case]={}
        for suite in ('default','broad','zizmor'):
            run=checked_run(tools,case,files,suite)
            if any(r.get('kind','fail')!='fail' for r in run['results']):
                raise ValueError('not a warning')
            alerts=[]
            for result in run['results']:
                locs=sorted(locations(result,run.get('artifacts',[])))
                if not locs or any(p not in {f.name for f in files} for p,_,_ in locs):
                    raise ValueError('unmapped warning')
                alerts.append(dict(rule=result['ruleId'],locations=locs))
            observations[case][suite]=dict(counts=dict(Counter(a['rule'] for a in alerts)),alerts=alerts)
    if len(index)!=24 or len(observations)!=18:
        raise ValueError('missing analysis')
    return dict(index=index,observations=observations)

def previous():
    base=HERE.parent/'public-cases/registry/evaluation'
    path=base/'comparison-induction.csv'
    with path.open(encoding='utf-8-sig') as f:
        rows=list(csv.reader(f))[1:]
    with (base/'boundary-results.csv').open() as f:
        checks=list(csv.DictReader(f))
    ids=['rsshub','spire','attest','rust-gcc','cilium','tanstack']
    labels=['RSSHub','SPIRE','actions/attest','rustc_codegen_gcc','Cilium','TanStack']
    if len(rows)!=12:
        raise ValueError('unexpected comparison')
    result={}
    for i,(case,label) in enumerate(zip(ids,labels,strict=True)):
        pair=rows[2*i:2*i+2]
        for r,part in zip(pair,['前','後'],strict=True):
            if not r[0].startswith(label+' '+part):
                raise ValueError('wrong pair')
        data=dict(codeql=[r[2] for r in pair],zizmor=[r[3] for r in pair],
                  original=[r[1] for r in pair],reference=[r[4] for r in pair])
        if case!='tanstack':
            for side in ('before','after'):
                row,=[r for r in checks if r['id']==case+'-'+side and r['mode']=='base']
                data[side]=[row['explicit'],row['possible']]
            data['change']=data['before']!=data['after']
        result[label]=data
    return dict(baseline_sha=sha(path),boundary_sha=sha(base/'boundary-results.csv'),previous=result)

if __name__=='__main__':
    result=dict(**synthetic(Path(sys.argv[1])),**previous())
    save(Path(sys.argv[2]),result)
    print(Counter((name.split('-')[0],suite,sum(v['counts'].values()))
                  for name,t in result['observations'].items() for suite,v in t.items()))
