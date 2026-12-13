"""Registered paired observations. Fail closed on an incomplete probe."""
from collections import Counter
from pathlib import Path
import sys

from fixtures import HERE, MODES, VALUES, sha
sys.path.insert(0, str(HERE.parent / 'historical'))
from probes import atom, answer, read, run, save
from run import decode

FIELDS = ('stored', 'restored', 'own', 'other', 'used', 'privileged')


def all_of(*parts):
    return ' & '.join(parts)


def sign(x, positive):
    return x if positive else '!' + x


def outcome(j, s, status='success'):
    return f'outcome_j{j}_s{s} = {atom(status)}'


def queries(mapping, case, expected):
    kind, mode = case.split('-', 1)
    ac = kind == 'ac'
    j, r = int(ac), int(ac) + 1
    if [job['id'] for job in mapping['ir']['jobs']] != (['prepare'] if ac else []) + ['forward', 'inspect']:
        raise ValueError('job order')
    source, dest = ('object_0', 'object_1') if ac else ('object_1', 'object_0')
    if {o['id']: (o['name'], o['cache']) for o in mapping['objects']} != {
            source: ('twins', not ac), dest: ('second-pair', ac)}:
        raise ValueError('objects')
    version = 'version_j1_s2 = version_j2_s0' if ac else 'object_1_version = version_j0_s0'
    q = {'seed': 'TRUE'}
    path = [[f'pc_j{j} = s0'], [f'pc_j{j} = s1', outcome(j, 0)],
            [f'pc_j{j} = s2', outcome(j, 1, 'skipped' if mode == 'skip' else 'success')],
            [f'pc_j{j} = s3', outcome(j, 2)], [f'pc_j{r} = s0', outcome(j, 3)],
            [f'pc_j{r} = s1', outcome(r, 0)], [f'pc_j{r} = s2', outcome(r, 1)],
            [outcome(r, 2), outcome(r, 3)]]

    def member(obj, rel):
        m, = [m for m in mapping['members'] if m['object'] == obj and m['relative_path'] == rel]
        return m['presence'], m['origin']

    for i, side in enumerate('ab'):
        rel = side + '/index.txt'
        final = '/workspace/' + ('kit/' if ac else 'shelf/') + rel
        start = f'file_j{j}_' + atom('/workspace/kit/' + rel)
        end = f'file_j{r}_' + atom(final)
        src, origin = member(source, rel)
        dst, saved = member(dest, rel)
        site, = [s for s in mapping['use_sites'] if s['kind'] == 'file-read'
                 and (s['job'], s['file'], s['step']) == (r, final, 2+i)]
        own = atom(VALUES[side] + '\n')
        other = atom(VALUES['ba'[i]] + '\n')
        flag, value = site['content_flag'], site['content_value']
        used, priv = site['symbol'], site['privileged_symbol']
        # Each scored predicate is independent of the expected answer.
        predicates = (all_of(dest, dst, saved),
                      all_of(f'pc_j{r} = s1', end, end+'_shared', end+'_untrusted'),
                      all_of(flag, value+' = '+own), all_of(flag, value+' = '+other),
                      all_of(flag, used), all_of(flag, priv))
        for k, expr in zip(FIELDS, predicates, strict=True):
            q[k+'_'+side] = expr

        # Joint witness only. Follow both paths in the same transition sequence.
        initial, restored, same, different, retained, right = (pair[i] == '1' for pair in expected)
        assert initial == restored and same != different
        marker = own if same else other
        path[0].extend([source, src, origin, src+'_content = '+own])
        path[1].extend([start, start+'_content = '+own, start+'_shared', start+'_untrusted'])
        path[2].extend([start, start+'_content = '+marker, sign(start+'_shared', initial),
                        sign(start+'_untrusted', initial)])
        stored = [dest, dst, dst+'_content = '+marker, sign(saved, initial)]
        path[3].extend(stored)
        path[4].extend(stored)
        if mode == 'late' and side == 'a':
            path[4].extend([start, start+'_content = '+other, '!'+start+'_untrusted'])
        path[5].extend([end, end+'_content = '+marker, end+'_shared', sign(end+'_untrusted', restored)])
        path[6].extend([end, end+'_content = '+marker, sign(end+'_untrusted', retained)])
        path[7].extend([flag, value+' = '+marker, sign(used, retained), sign(priv, right)])
    parts = [all_of(*step) for step in path]
    joint = parts.pop()
    for part in reversed(parts):
        joint = all_of(part, 'EF (' + joint + ')')
    q['joint'] = joint
    return {k: all_of(version, '('+expr+')') for k, expr in q.items()}


def evaluate(binary, out, case, expected):
    d = out / 'models' / case
    d.mkdir()
    inputs = out / 'inputs' / case
    files = sorted((inputs / '.github/workflows').glob('*.yml'))
    row = dict(status='unknown', expected=expected)
    cmd = [binary, 'compile', *files, '--scenario', inputs/'scenario.json',
           '--trace-uses', '--output', 'model.smv']
    rc = run(d, 'compile', cmd, 60)
    if rc['status'] != 0:
        return dict(row, reason='compile '+str(rc['status']))
    m = read(d/'model.smv.map.json')
    row.update(model=sha(d/'model.smv'), diagnostics=[a['code'] for a in m['ir']['diagnostics']])
    try:
        q = queries(m, case, expected)
    except (ValueError, KeyError, TypeError) as e:
        return dict(row, reason=str(e))
    save(d/'queries.json', q)
    row['queries'] = sha(d/'queries.json')
    a = answer(d, q)
    if a is None or a.keys() != q.keys() or not a['seed']:
        return dict(row, reason='probe or seed' if (d/'probe.out').exists() else 'timeout')
    actual = [''.join(str(int(a[k+'_'+s])) for s in 'ab') for k in FIELDS]
    diffs = [f'{k}_{s}' for k, pair in zip(FIELDS, expected, strict=True)
             for s, bit in zip('ab', pair, strict=True) if a[k+'_'+s] != bool(int(bit))]
    return dict(row, actual=actual, joint=a['joint'], differences=diffs,
                status='agree' if not diffs and a['joint'] else 'disagree')


def main(binary, out):
    inputs = out/'inputs'
    assert {str(f.relative_to(inputs)): sha(f) for f in inputs.rglob('*') if f.is_file()} == read(HERE/'inputs.json')
    expected = read(HERE/'expected.json')
    assert tuple(expected) == MODES
    (out/'models').mkdir()
    rows = {}
    for mode in MODES:
        for kind in ('ac', 'ca'):
            case = kind+'-'+mode
            row = evaluate(binary, out, case, expected[mode])
            if row['status'] == 'agree' and mode != 'plain' and rows[kind+'-plain']['status'] != 'agree':
                row.update(status='unknown', reason='positive control')
            rows[case] = row
            print(case, row['status'], row.get('actual'), row.get('joint'), row.get('reason', ''), flush=True)
    print(Counter(r['status'] for r in rows.values()))
    save(out/'models.json', rows)


if __name__ == '__main__':
    if not __debug__:
        sys.exit('No -O')
    main(*(Path(f).resolve() for f in sys.argv[1:]))
