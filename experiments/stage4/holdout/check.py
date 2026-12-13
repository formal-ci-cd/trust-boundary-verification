"""Evaluate the registered nine observations. No invocation of workflow steps."""
from pathlib import Path
from collections import Counter
import argparse
import sys

from inputs import HERE, VALUE, expectations, sha
sys.path.insert(0, str(HERE.parent / 'historical'))
from probes import atom, answer, read, run, save

STAGES = 'source inbound offered retained stored delivered read used privileged'.split()


def terms(*expressions):
    return ' & '.join(expressions)


def queries(m, case, expected, *, legacy=False):
    kind, mode = case.split('-')
    ac = kind == 'ac'
    bridge, reader = int(ac), int(ac) + 1
    if [j['id'] for j in m['ir']['jobs']] != (['collect'] if ac else []) + ['arrange', 'exhibit']:
        raise ValueError('job order')
    diag = Counter(x['code'] for x in m['ir']['diagnostics'])
    if diag != {'cache-inventory-closed': 1, 'cache-version': 1 + int(ac)}:
        raise ValueError(diag)
    src, dst = ('object_0', 'object_1') if ac else ('object_1', 'object_0')
    names = {o['id']: (o['name'], o['cache']) for o in m['objects']}
    if names != {src: ('herbarium' if ac else 'autumn-724', not ac), dst: ('winter-724', ac)}:
        raise ValueError('supply candidates')
    site, = [s for s in m['use_sites'] if s['kind'] == 'file-read']
    final = '/workspace/' + ('tray' if ac else 'gallery') + '/petal.txt'
    if (site['job'], site['step'], site['file']) != (reader, 1, final):
        raise ValueError('read site')
    marker = atom(VALUE)
    match = 'version_j1_s2' if ac else 'object_1_version'
    version = match + (' != ' if mode == 'split' else ' = ') + ('version_j2_s0' if ac else 'version_j0_s0')

    def member(obj):
        entry, = [x for x in m['members'] if x['object'] == obj and x['relative_path'] == 'petal.txt']
        key = entry['presence']
        return terms(obj, key, f'{key}_content = {marker}'), entry['origin']

    def present(f):
        return terms(f, f'{f}_content = {marker}')

    first, initial_u = member(src)
    second, second_u = member(dst)
    start = 'file_j%d_' % bridge + atom('/workspace/tray/petal.txt')
    end = 'file_j%d_' % reader + atom(final)
    before = f'pc_j{bridge}'
    after = f'pc_j{reader}'
    observed = terms(site['content_flag'], site['content_value'] + ' = ' + marker)
    shared = terms(start + '_shared', start + '_untrusted')
    q = dict(
        source=terms(before + ' = s0', first, initial_u),
        inbound=terms(before + ' = s1', present(start), shared),
        offered=terms(before + ' = s2', present(start)),
        retained=terms(before + ' = s2', present(start), shared),
        stored=second,
        delivered=terms(after + ' = s1', present(end), end + '_shared'),
        read=observed,
        used=terms(observed, site['symbol']),
        privileged=terms(observed, site['privileged_symbol']))
    if not legacy:
        # A step position also follows a failed download or a cancelled/skipped write.
        # Observe the intended prefix, without conditioning on a later successful save.
        condition = m['ir']['jobs'][bridge]['steps'][1]['condition']
        if condition not in ('', 'false'):
            raise ValueError('unsupported relay step condition')
        outcome = 'skipped' if condition == 'false' else 'success'
        prefix = terms(f'!cancelled_j{bridge}', f'outcome_j{bridge}_s0 = {atom("success")}',
                       f'outcome_j{bridge}_s1 = {atom(outcome)}')
        q['retained_any'] = q['retained']
        q['offered'] = terms(q['offered'], prefix)
        q['retained'] = terms(q['retained'], prefix)
    # Keep final use unconditional, including prefixes of later failures.
    q['reader_ready'] = after + ' = s0'
    q['any_privileged'] = site['privileged_symbol']
    q['new_untrusted'] = terms(second, second_u)
    q['new_trusted'] = terms(second, '!' + second_u)
    # Require one ordered path through the positive observations. Also witness the
    # alternate state at the blocking point, not a conjunction of unrelated latches.
    chain = [q['source']]
    if expected[1] == '0':
        chain.append(terms(before + ' = s1', '!' + start))
    else:
        chain.append(q['inbound'])
        chain.append(q['retained'] if expected[3] == '1' else
                     terms(q['offered'], '!' + start + '_shared', '!' + start + '_untrusted'))
        if expected[4] == '0':
            chain.append(terms(q['reader_ready'], '!' + dst,
                               f'outcome_j{bridge}_s2 = ' + atom('skipped')))
        else:
            chain.append(terms(q['reader_ready'], second,
                               second_u if expected[3] == '1' else '!' + second_u))
            if expected[5] == '0':
                chain.append(terms(after + ' = s1', '!' + end))
            else:
                chain.append(terms(q['delivered'], ('' if expected[3] == '1' else '!') + end + '_untrusted'))
                if expected[6] == '0':
                    chain.append(f'outcome_j{reader}_s1 = ' + atom('skipped'))
                else:
                    chain.append(terms(observed, ('' if expected[7] == '1' else '!') + site['symbol'],
                                       ('' if expected[8] == '1' else '!') + site['privileged_symbol']))
    path = chain.pop()
    for part in reversed(chain):
        path = terms(part, 'EF (' + path + ')')
    q['joint'] = path
    return {k: terms(version, '(' + expr + ')') for k, expr in q.items()}


def evaluate(binary, out, case, expected, *, legacy=False):
    d = out / 'models' / case
    d.mkdir()
    source = out / 'inputs' / case
    ys = sorted((source / '.github/workflows').glob('*.yml'))
    cmd = [binary, 'compile', *ys, '--scenario', source / 'scenario.json',
           '--trace-uses', '--output', 'model.smv']
    row = dict(expected=expected, status='unknown')
    if run(d, 'compile', cmd, 60)['status'] != 0:
        return dict(row, reason='compile')
    m = read(d / 'model.smv.map.json')
    row.update(model=sha(d / 'model.smv'), diagnostics=[x['code'] for x in m['ir']['diagnostics']])
    try:
        q = queries(m, case, expected, legacy=legacy)
    except (ValueError, KeyError) as exc:
        return dict(row, reason=str(exc))
    save(d / 'queries.json', q)
    result = answer(d, q)
    row.update(queries=sha(d / 'queries.json'))
    if result is None or set(result) != set(q) or not result['source']:
        return dict(row, reason='probe or seed')
    actual = ''.join('1' if result[name] else '0' for name in STAGES)
    row.update(actual=actual, extra={k: v for k, v in result.items() if k not in STAGES},
               differences=[k for k, a, b in zip(STAGES, expected, actual, strict=True) if a != b])
    same = expected == actual and result['joint'] and result['any_privileged'] == result['privileged']
    return dict(row, status='agree' if same else 'disagree')


def main(binary, out, *, legacy=False):
    hashes = {str(p.relative_to(out / 'inputs')): sha(p)
              for p in (out / 'inputs').rglob('*') if p.is_file()}
    if hashes != read(HERE / 'inputs.json'):
        raise ValueError('input lock')
    (out / 'models').mkdir()
    rows = {}
    for case, expected in expectations().items():
        row = evaluate(binary, out, case, expected, legacy=legacy)
        rows[case] = row
        print(case, row['status'], row.get('actual'), row.get('reason', ''), flush=True)
    for case, row in rows.items():
        if row['status'] == 'agree' and rows[case[:2] + '-pass']['status'] != 'agree':
            row.update(status='unknown', reason='positive control')
    save(out / 'models.json', rows)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Do not use -O')
    parser = argparse.ArgumentParser()
    parser.add_argument('binary', type=Path)
    parser.add_argument('out', type=Path)
    parser.add_argument('--legacy', action='store_true', help='replay the original position-only queries')
    args = parser.parse_args()
    main(args.binary.resolve(), args.out.resolve(), legacy=args.legacy)
