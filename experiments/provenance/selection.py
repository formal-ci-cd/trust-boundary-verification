"""Two synthetic caches with indistinguishable contents. No actual cache service."""
from copy import deepcopy
from itertools import product
import argparse
import json
from pathlib import Path
import shutil
import subprocess

from levels import CASES, HERE, atom, execute, save, sha


def generate(folder, exact, newest, untrusted, replace):
    folder.mkdir()
    base = CASES/'cache-exact'
    source = (base/'0.yml').read_text()
    if replace:
        if source.count('> local.txt') != 1:
            raise ValueError('changed control')
        source = source.replace('> local.txt', '> pkg/a')
    (folder/'0.yml').write_text(source)
    cfg = json.loads((base/'scenario.json').read_text())
    proto, = cfg['cache_inventory']
    cfg['cache_inventory'] = []
    for key in 'AB':
        item = deepcopy(proto)
        item.update(id=key, key='test-aaa' if exact==key else 'test-alt-'+key,
                    created_order=2 if key==newest else 1, untrusted=key==untrusted)
        cfg['cache_inventory'].append(item)
    save(folder/'scenario.json', cfg)


def probe(folder, binary, solver):
    subprocess.run([binary, 'compile','0.yml','--scenario','scenario.json','--trace-uses',
                    '--trace-cache-sources','--trace-member-receipts','--trace-write-scope',
                    'contents','--output','model.smv'], cwd=folder, check=True,
                   stdout=subprocess.DEVNULL)
    mapping = json.loads((folder/'model.smv.map.json').read_text())
    if {c['code'] for c in mapping['ir']['diagnostics']} != {'cache-inventory-closed'}:
        raise ValueError('unexpected diagnostics')
    site, = [s for s in mapping['use_sites'] if s['kind']=='file-read']
    if site['file']!='/workspace/pkg/a' or site['step']!=2 or site['job']!=0:
        raise ValueError('different read site')
    done = 'pc_j0 = done & !cancelled_j0 & ' + ' & '.join(
        f'outcome_j0_s{i} = {atom("success")}' for i in range(3))
    content = atom('witness\n')
    terms = {'value':f"{site['content_flag']} & {site['content_value']} = {content}",
             'use':site['scoped_write']['contents']}
    for index, obj in enumerate(mapping['objects'],1):
        if not obj.get('initial'):
            continue
        ident = obj['inventory_id']
        rec, = [r for r in mapping['member_receipts'] if r['object']==obj['id']
                and r['job']==0 and r['step']==0 and r['destination']==site['file']]
        terms['source'+ident] = f'cache_source_j0_s0 = {index}'
        terms['received'+ident] = rec['received']
        terms['l1'+ident] = rec['scoped_write']['contents']
    if len(terms)!=8:
        raise ValueError('missing source')
    probes = {'done':done}
    for name, term in terms.items():
        probes[name.lower()+'pos'] = f'{done} & ({term})'
        probes[name.lower()+'neg'] = f'{done} & !({term})'
    save(folder/'queries.json',probes)
    results = execute(folder, probes, solver)
    if not results['done']:
        raise ValueError('no successful completion')
    observed = {}
    for name in terms:
        yes, no = [results[name.lower()+sign] for sign in ['pos','neg']]
        if yes==no:
            raise ValueError('non-unique or missing '+name)
        observed[name] = yes
    return observed


def evaluate(binary,out):
    solver=Path(shutil.which('NuSMV')).resolve()
    out.mkdir()
    rows = {}
    for exact, newest, untrusted, replace in product(['A','B','neither'],'AB','AB',[False,True]):
        name = f'exact-{exact}_new-{newest}_untrusted-{untrusted}_replace-{int(replace)}'
        selected = newest if exact=='neither' else exact
        expected = {'value':True, 'use':selected==untrusted and not replace}
        for k in 'AB':
            expected['source'+k] = expected['received'+k] = selected==k
            expected['l1'+k] = selected==k==untrusted
        folder = out/name
        generate(folder,exact,newest,untrusted,replace)
        row = dict(expected=expected,status='unknown')
        rows[name] = row
        try:
            actual = probe(folder,binary,solver)
            row.update(actual=actual,status='match' if expected==actual else 'mismatch')
        except (ValueError,KeyError,subprocess.CalledProcessError) as exc:
            row['error']=str(exc)
        row['sha256'] = {f.name:sha(f) for f in sorted(folder.iterdir()) if f.is_file()}
    summary={k:sum(r['status']==k for r in rows.values()) for k in ('match','mismatch','unknown')}
    print(summary)
    save(out/'summary.json', dict(summary=summary, cases=rows, rules=sha(HERE/'selection-plan.md'),
                                   compiler=sha(binary), solver=sha(solver)))
    return summary['match']==24


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('compiler',type=Path)
    parser.add_argument('out',type=Path)
    args=parser.parse_args()
    raise SystemExit(0 if evaluate(args.compiler.resolve(strict=True),args.out) else 1)
