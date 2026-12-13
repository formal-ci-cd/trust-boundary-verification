"""Compare static and resolved paths. Never score an unsupported path as a negative."""
from pathlib import Path
import sys

from cases import HERE, VARIANTS, sha
sys.path.insert(0, str(HERE.parent/'validity'))
import validate as v
from probes import atom, answer, read, run, save


def questions(mapping, ac, mode):
    j, r = int(ac), int(ac)+1
    def cache_version(restore):
        symbol, = [f'version_j{idx}_s{s}' for idx, job in enumerate(mapping['ir']['jobs'])
                   for s, step in enumerate(job['steps']) for op in step['operations']
                   if op['kind'] == 'Cache' and op['restore'] == restore]
        return symbol

    version = (cache_version(False) if ac else 'object_1_version') + ' = ' + cache_version(True)
    source, dest = ('object_0', 'object_1') if ac else ('object_1', 'object_0')
    assert {o['id']: o['name'] for o in mapping['objects']} == {source: 'twins', dest: 'second-pair'}
    path = [[f'pc_j{j} = s1', source, f'env_j{j}_{atom("LOAD")} = {atom("kit")}'],
            [f'pc_j{j} = s2'], [f'pc_j{j} = s3', f'env_j{j}_{atom("STORE")} = {atom("kit")}'],
            [f'pc_j{j} = s4', dest], [f'pc_j{r} = s1'], [f'pc_j{r} = s2'], []]
    checks = {'seed': ('TRUE', True)}
    for i, (side, value) in enumerate([('a', 'orchid-63\n'), ('b', 'willow-92\n')]):
        rel = side+'/index.txt'
        first = f'file_j{j}_'+atom('/workspace/kit/'+rel)
        last = '/workspace/'+('kit/' if ac else 'shelf/')+rel
        final = f'file_j{r}_'+atom(last)
        site, = [s for s in mapping['use_sites'] if s['kind'] == 'file-read'
                 and (s['job'], s['step'], s['file']) == (r, 2+i, last)]
        for obj, n in [(source, 0), (dest, 3)]:
            member, = [m for m in mapping['members'] if m['object'] == obj and m['relative_path'] == rel]
            if obj == dest:
                assert member['source_file'] == first
            p = member['presence']
            path[n].extend([p, member['origin'], p+'_content = '+atom(value)])
        for f, n in [(first, 1), (first, 2), (final, 4)]:
            path[n].extend([f, f+'_shared', f+'_untrusted', f+'_content = '+atom(value)])
        privileged = side == 'a' or mode == 'plain'
        neg = '' if privileged else '!'
        path[5].extend([final, neg+final+'_untrusted', final+'_content = '+atom(value)])
        path[6].extend([site['content_flag'], site['content_value']+' = '+atom(value),
                        neg+site['privileged_symbol']])
        checks[side] = (site['privileged_symbol'], privileged)
    joint = ' & '.join(path.pop())
    for part in reversed(path):
        joint = ' & '.join(part)+f' & EF ({joint})'
    checks['joint'] = (joint, True)
    return {k: f'{version} & ({expr})' for k, (expr, _) in checks.items()}, {
        k: want for k, (_, want) in checks.items()}


def rq1(binary, out):
    v.main(binary, out, adjacent=True)
    old, new = read(v.HERE/'results.json'), read(out/'results.json')
    assert all(old[k] == new[k] for k in ('projections', 'negative_controls'))
    assert old['boundaries'].keys() == new['boundaries'].keys()
    for k, record in new['boundaries'].items():
        assert record == old['boundaries'][k.replace('-dynamic', '-static')], k
    return {k: row for k, row in new['boundaries'].items() if k.endswith('-dynamic')}


def main(before, after, out):
    inputs = out/'inputs'
    assert {str(f.relative_to(inputs)): sha(f) for f in inputs.rglob('*') if f.is_file()} == read(HERE/'inputs.json')
    cache, result = {}, {}
    for version, binary in [('before', before), ('after', after)]:
        rows = result[version] = {}
        for kind in ('ac', 'ca'):
            for mode in ('plain', 'reader'):
                for variant in VARIANTS:
                    case = f'{kind}-{mode}-{variant}'
                    root = inputs/case
                    d = out/version/case
                    d.mkdir(parents=True)
                    cmd = [binary, 'compile', *sorted(root.glob('*.yml')), '--scenario', root/'scenario.json',
                           '--trace-uses', '--output', 'model.smv']
                    if run(d, 'compile', cmd, 60)['status'] != 0:
                        raise RuntimeError('unknown: '+str(d))
                    mapping = read(d/'model.smv.map.json')
                    codes = [x['code'] for x in mapping['ir']['diagnostics']]
                    row = rows[case] = dict(model=sha(d/'model.smv'), diagnostics=codes)
                    print(version, case, codes, flush=True)
                    if 'workspace-path' in codes:
                        row['status'] = 'unknown'
                        assert variant == 'skip' or (version == 'before' and variant != 'direct')
                        if variant == 'skip':
                            assert not any(o['name'] == 'second-pair' for o in mapping['objects'])
                        continue
                    assert variant != 'skip'
                    q, expected = questions(mapping, kind == 'ac', mode)
                    save(d/'queries.json', q)
                    row['queries'] = sha(d/'queries.json')
                    signature = (row['model'], row['queries'])
                    if signature not in cache:
                        a = answer(d, q)
                        if a is None:
                            raise RuntimeError('unknown: '+str(d))
                        cache[signature] = d, a
                    src, a = cache[signature]
                    for f in ['model.smv', 'queries.json']:
                        assert (d/f).read_bytes() == (src/f).read_bytes()
                    row.update(answers=a, probe=str(src.relative_to(out)), status='agree' if a == expected else 'mismatch')
                    assert a == expected, (case, a, expected)
                    baseline = result['before'][f'{kind}-{mode}-direct']
                    assert row == baseline, case
    for case, row in result['after'].items():
        assert (row['status'] == 'unknown') == case.endswith('-skip')
        assert (result['before'][case]['status'] == 'unknown') == (not case.endswith('-direct'))
    result['unique_probes'] = len(cache)
    result['rq1'] = rq1(after, out/'validity')
    save(out/'results.json', result)


if __name__ == '__main__':
    if not __debug__:
        sys.exit('No -O')
    main(*(Path(f).resolve() for f in sys.argv[1:]))
