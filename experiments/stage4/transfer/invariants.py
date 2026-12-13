"""Check non-vacuity and search for a wrong state at each successful prefix."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

from fixtures import HERE, VALUES, generate, sha
from measure import all_of, atom, outcome, sign, answer, read, run, save

STAGES = ('store', 'restore', 'edit', 'read')


def checks(m, case, expected):
    kind, mode = case.split('-', 1)
    ac = kind == 'ac'
    j, r = int(ac), int(ac)+1
    version = 'version_j1_s2 = version_j2_s0' if ac else 'object_1_version = version_j0_s0'
    guards = [version]
    if ac:
        guards.extend(outcome(0, i) for i in range(3))
    guards.extend([outcome(j, 0), outcome(j, 1, 'skipped' if mode == 'skip' else 'success'), outcome(j, 2)])
    guard = {'store': all_of(*guards, f'pc_j{j} = s3')}
    guards.extend([outcome(j, 3), outcome(r, 0)])
    guard['restore'] = all_of(*guards, f'pc_j{r} = s1')
    guards.append(outcome(r, 1))
    guard['edit'] = all_of(*guards, f'pc_j{r} = s2')
    guard['read'] = all_of(*guards, outcome(r, 2), outcome(r, 3), f'pc_j{r} = done')
    goals = {k: [] for k in STAGES}
    dest, = [o['id'] for o in m['objects'] if o['name'] == 'second-pair']
    goals['store'].append(dest)
    for i, side in enumerate('ab'):
        rel = side+'/index.txt'
        member, = [p for p in m['members'] if p['object'] == dest and p['relative_path'] == rel]
        file = '/workspace/'+('kit/' if ac else 'shelf/')+rel
        symbol = f'file_j{r}_'+atom(file)
        site, = [s for s in m['use_sites'] if s['file'] == file and s['kind'] == 'file-read'
                 and s['job'] == r and s['step'] == 2+i]
        stored, restored, own, other, used, priv = [bits[i] == '1' for bits in expected]
        assert own != other
        marker = atom(VALUES[side if own else 'ba'[i]]+'\n')
        p = member['presence']
        goals['store'].extend([p, p+'_content = '+marker, sign(member['origin'], stored)])
        present = [symbol, symbol+'_content = '+marker]
        shared = symbol+'_shared'
        if side == 'a':
            flipped = shared
        edited = mode in ('both', 'reader') and side == 'b'
        goals['restore'].extend(present+[shared, sign(symbol+'_untrusted', restored)])
        goals['edit'].extend(present+[sign(shared, not edited), sign(symbol+'_untrusted', used)])
        goals['read'].extend([site['content_flag'], site['content_value']+' = '+marker,
                              sign(site['symbol'], used), sign(site['privileged_symbol'], priv)])
    queries = {}
    for k in STAGES:
        queries[k] = guard[k]
        queries['diff_'+k] = all_of(guard[k], '!('+all_of(*goals[k])+')')
    wrong = [sign(term, term != flipped) for term in goals['restore']]
    assert wrong.count('!'+flipped) == 1
    queries['control'] = all_of(guard['restore'], '!('+all_of(*wrong)+')')
    return queries


def main(binary, out):
    out.mkdir()
    assert generate(out/'inputs') == read(HERE/'inputs.json')
    baseline = read(HERE/'results/models.json')
    expected = read(HERE/'expected.json')

    def trial(case):
        d = out/case
        d.mkdir()
        inputs = out/'inputs'/case
        files = sorted((inputs/'.github/workflows').glob('*.yml'))
        cmd = [binary, 'compile', *files, '--scenario', inputs/'scenario.json',
               '--trace-uses', '--output', 'model.smv']
        if run(d, 'compile', cmd, 60)['status'] != 0:
            return dict(status='unknown', reason='compile')
        model = sha(d/'model.smv')
        assert model == baseline[case]['model'], case
        q = checks(read(d/'model.smv.map.json'), case, expected[case.split('-', 1)[1]])
        save(d/'queries.json', q)
        a = answer(d, q)
        row = dict(model=model, queries=sha(d/'queries.json'), answers=a)
        if a is None or not all(a[k] for k in STAGES):
            row['status'] = 'unknown'
        elif not a['control'] or any(a['diff_'+k] for k in STAGES):
            row['status'] = 'mismatch'
        else:
            row['status'] = 'agree'
        print(case, row['status'], flush=True)
        return row

    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = dict(zip(baseline, pool.map(trial, baseline), strict=True))
    save(out/'invariants.json', rows)


if __name__ == '__main__':
    if not __debug__:
        sys.exit('No -O')
    main(*(Path(p).resolve() for p in sys.argv[1:]))
