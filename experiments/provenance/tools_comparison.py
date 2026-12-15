"""Compare only the local, frozen synthetic controls, without executing them."""
from collections import Counter
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

from levels import HERE, MEDIA, RIGHTS, VALUES, sha, save
sys.path.insert(0, str(HERE.parent/'stage4/holdout'))
from compare import checked_run


def group(source):
    hashes = json.loads((HERE/'baseline.json').read_text())['inputs_sha256']
    unique, index = {}, {}
    for case, records in sorted(hashes.items()):
        inputs = sorted((source/case).glob('*.yml'))
        key = tuple((p.name, sha(p)) for p in inputs)
        if not key or dict(key) != {k:v for k,v in records.items() if k.endswith('.yml')}:
            raise ValueError('unexpected inputs')
        index[case] = unique.setdefault(key, case)
    if len(index)!=48 or len(unique)!=36:
        raise ValueError('different sample')
    return index


def prepare(source, out):
    out.mkdir()
    (out/'codeql').mkdir()
    (out/'zizmor').mkdir()
    for case in sorted(set(group(source).values())):
        dest = out/'inputs'/case/'.github/workflows'
        dest.mkdir(parents=True)
        for file in (source/case).glob('*.yml'):
            shutil.copyfile(file, dest/file.name)


def zizmor(out):
    for folder in sorted((out/'inputs').iterdir()):
        stem=out/'zizmor'/folder.name
        cmd=[HERE.parents[1]/'.tools/bin/zizmor','--offline','--no-config','--no-exit-codes',
             '--no-progress','--persona','regular','--format','sarif']
        files=sorted((folder/'.github/workflows').glob('*.yml'))
        with stem.with_suffix('.sarif').open('xb') as dat, stem.with_suffix('.log').open('xb') as log:
            subprocess.run([*cmd,*files], stdout=dat, stderr=log, timeout=90, check=True)


def collect(source, out):
    idx=group(source)
    checks=json.loads((source/'results.json').read_text())
    observations={}
    for case in sorted(set(idx.values())):
        files=sorted((out/'inputs'/case/'.github/workflows').glob('*.yml'))
        if [(p.name,sha(p)) for p in files] != [(p.name,sha(p)) for p in sorted((source/case).glob('*.yml'))]:
            raise ValueError('wrong inputs')
        observations[case]={}
        for suite in ('default','broad','zizmor'):
            run=checked_run(out,case,files,suite)
            observations[case][suite]=dict(Counter(i['ruleId'] for i in run['results']))
    comparisons=[]
    for medium in MEDIA:
        for perm in RIGHTS:
            branch=f'{medium}-branch-{perm}'
            for other in ('constant','replace'):
                peer=f'{medium}-{other}-{perm}'
                x,y=[checks['pairs'][k] for k in (branch,peer)]
                if not (x['status']==y['status']=='match'):
                    raise ValueError('unscored controls')
                equal={s:all(observations[idx[branch+'-'+v]][s]==observations[idx[peer+'-'+v]][s]
                             for v in VALUES) for s in ('default','broad','zizmor')}
                comparisons.append(dict(first=branch,second=peer,unchanged=equal,
                                        mock_changed=x['actual']!=y['actual']))
    save(out/'comparison.json',dict(observations=observations,index=idx,comparisons=comparisons))
    print(len(observations),len(comparisons),sum(r['mock_changed'] for r in comparisons))


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('command',choices=['prepare','zizmor','collect'])
    ap.add_argument('source',type=Path)
    ap.add_argument('output',type=Path)
    arg=ap.parse_args()
    if arg.command=='prepare':
        prepare(arg.source,arg.output)
    elif arg.command=='zizmor':
        zizmor(arg.output)
    else:
        collect(arg.source,arg.output)
