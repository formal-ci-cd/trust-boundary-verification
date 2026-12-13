"""RQ1. Check projections of fixed, synthetic success traces. Never execute YAML."""
from itertools import product
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
CASES = HERE.parent / 'cases'
sys.path.insert(0, str(HERE.parent / 'historical'))
from probes import answer, atom, read, run, save, sha

VALUE = 'witness\n'
LOCAL = 'local\n'


def reference(artifact, first, write, same):
    """One successful run sequence per input. No SMV symbols or compiler calls."""
    producer = saved = file = read_value = None
    if not artifact:
        saved = VALUE  # given, untrusted initial inventory
    shared = used = False
    steps = ['initial', 'start']
    if artifact:
        steps += ['generate', 'save', 'start_reader']
    steps += ['restore'] + (['read', 'replace'] if first else ['replace', 'read'])
    if not artifact:
        steps += ['post']
    for event in steps:
        if event == 'generate':
            producer = VALUE
        elif event == 'save':
            saved = producer
        elif event == 'restore':
            file, shared = saved, True
        elif event == 'read':
            read_value, used = file, shared
        elif event == 'replace':
            file, shared = VALUE if same else LOCAL, False
        yield dict(event=event, producer=producer, saved=saved, file=file, shared=shared,
                   read=read_value, used=used, bad=used and write)


def positions(artifact):
    # Each pair is (program counter, number of successful steps).
    if artifact:
        for pc, n in [('waiting', 0), ('s0', 0), ('s1', 1), ('done', 2)]:
            yield [(pc, n), ('waiting', 0)]
    else:
        yield [('waiting', 0)]
    for pc, n in [('s0', 0), ('s1', 1), ('s2', 2), ('done' if artifact else 'post0', 3)]:
        yield ([('done', 2)] if artifact else []) + [(pc, n)]
    if not artifact:
        yield [('done', 3)]


def guard(pos):
    terms = []
    for j, (pc, n) in enumerate(pos):
        terms.extend([f'pc_j{j} = {pc}', f'!cancelled_j{j}'])
        terms.extend(f'outcome_j{j}_s{s} = {atom("success")}' for s in range(n))
    return ' & '.join(terms)


def project(row, artifact, site):
    terms = []

    def flag(name, v):
        terms.append(name if v else '!' + name)

    def value(name, v):
        if v is not None:
            terms.append(f'{name} = {atom(v)}')

    def file(name, v, shared, untrusted):
        flag(name, v is not None)
        flag(name + '_shared', shared)
        flag(name + '_untrusted', untrusted)
        value(name + '_content', v)

    obj = 'object_0' if artifact else 'object_1'
    member = obj + '_member_' + atom('entry.txt' if artifact else 'a')
    saved = row['saved'] is not None
    for term in [obj, obj + '_untrusted', member + '_present', member + '_untrusted']:
        flag(term, saved)
    value(member + '_present_content', row['saved'])
    flag('untrusted_saved', artifact and saved)
    restored = row['file'] is not None
    if artifact:
        file('file_j0_' + atom('/workspace/packages/entry.txt'), row['producer'],
             False, row['producer'] is not None)
    else:
        flag('object_0', False)
        value('cache_hit_j0_s0', 'true' if restored else '')
    file(f'file_j{site["job"]}_' + atom(site['file']), row['file'], row['shared'], row['shared'])
    for term in ['transfer', 'untrusted_transfer']:
        flag(term, restored)
    flag(site['content_flag'], row['read'] is not None)
    value(site['content_value'], row['read'])
    for term in [site['symbol'], 'untrusted_use']:
        flag(term, row['used'])
    for term in [site['privileged_symbol'], 'privileged_untrusted_use']:
        flag(term, row['bad'])
    return ' & '.join(terms)


def checks(trace, artifact, site):
    # answer() returns reachability of each expression, including nested EX.
    queries = {}
    chain = None
    for row, pos in reversed(list(zip(trace, positions(artifact), strict=True))):
        g, p = guard(pos), project(row, artifact, site)
        queries['diff_' + row['event']] = (f'{g} & !({p})', False)
        chain = f'({g} & {p})' + (f' & EX ({chain})' if chain else '')
    queries['one_trace'] = (chain, True)
    end = trace[-1]
    queries['read_value'] = (site['content_flag'] + ' & ' + site['content_value'] +
                             ' = ' + atom(end['read']), True)
    queries['used'] = (site['symbol'], end['used'])
    queries['bad'] = (site['privileged_symbol'], end['bad'])
    # Sensitivity: the opposite reference value at the read must be distinguishable.
    other = LOCAL if end['read'] == VALUE else VALUE
    if other == VALUE or any(r['file'] == LOCAL for r in trace):
        queries['wrong_read'] = (site['content_flag'] + ' & ' + site['content_value'] +
                                 ' = ' + atom(other), False)
    return queries


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(old)
    return text.replace(old, new)


def compile_case(binary, d, case, transforms):
    d.mkdir()
    inputs = []
    for p in sorted(case.glob('*.yml')):
        body = p.read_text()
        for name, old, new in transforms:
            if name == p.name:
                body = replace_once(body, old, new)
        (d / p.name).write_text(body)
        inputs.append(p.name)
    (d / 'scenario.json').write_bytes((case / 'scenario.json').read_bytes())
    cmd = [binary, 'compile', *inputs, '--scenario', 'scenario.json', '--trace-uses',
           '--output', 'model.smv']
    if run(d, 'compile', cmd, 60)['status'] != 0:
        raise RuntimeError(f'{d}: compilation failed')
    return read(d / 'model.smv.map.json')


def verify(d, queries):
    save(d / 'queries.json', queries)
    result = answer(d, {k: v[0] for k, v in queries.items()})
    if result is None or result.keys() != queries.keys():
        raise RuntimeError(f'{d}: unknown, see probe logs')
    save(d / 'answers.json', result)
    return dict(model=sha(d / 'model.smv'), queries=sha(d / 'queries.json'),
                count=len(result), differences=[k for k in queries if queries[k][1] != result[k]],
                observations={k: v for k, v in result.items() if not k.startswith('diff_')})


def main_case(binary, out, kind, order, perm, value):
    artifact, first = kind == 'artifact', order == 'first'
    d = out / f'{kind}-{order}-{perm}-{value}'
    changes = []
    if perm == 'read':
        changes.append((f'{int(artifact)}.yml', 'contents: write', 'contents: read'))
    if value == 'different':
        changes.append((f'{int(artifact)}.yml', 'echo "witness"', 'echo "local"'))
    trace = list(reference(artifact, first, perm == 'write', value == 'same'))
    m = compile_case(binary, d, CASES / f'{kind}-read-{order}', changes)
    save(d / 'reference.json', trace)
    site, = [s for s in m['use_sites'] if s['kind'] == 'file-read']
    path = '/workspace/' + ('checked/entry.txt' if artifact else 'library/a')
    if (site['job'], site['step'], site['file']) != (int(artifact), 1 if first else 2, path):
        raise ValueError('unexpected read site')
    if [x['code'] for x in m['ir']['diagnostics']] != ([] if artifact else ['cache-inventory-closed']):
        raise ValueError(m['ir']['diagnostics'])
    return d.name, verify(d, checks(trace, artifact, site))


def boundaries(binary, out, *, adjacent=False):
    """Characterize limitations after inspection. These are not success predictions."""
    base = CASES / 'artifact-read-first'
    noop = "python3 -c 'print(7)'"
    for name, cmd in [('known', 'echo "7"'), ('opaque', noop)]:
        d = out / ('reader-' + name)
        m = compile_case(binary, d, base, [('1.yml', 'cat checked/entry.txt', cmd)])
        row = verify(d, {
            'restored': ('untrusted_transfer & pc_j1 = s1', True),
            'explicit': ('privileged_untrusted_use', False),
            'possible': ('possible_privileged_untrusted_use', name == 'opaque'),
        })
        row['diagnostics'] = [x['code'] for x in m['ir']['diagnostics']]
        yield d.name, row

    for opaque, dynamic in product([False, True], repeat=2):
        d = out / ('producer-' + ('opaque' if opaque else 'known') +
                   ('-dynamic' if dynamic else '-static'))
        pre = (f'      - run: {noop}\n' if opaque else '')
        pre += '      - run: echo "ITEM=packages/entry.txt" >> "$GITHUB_ENV"\n'
        changes = [('0.yml', '      - uses:', pre + '      - uses:')]
        if dynamic:
            changes.append(('0.yml', 'path: packages/entry.txt', 'path: ${{ env.ITEM }}'))
        m = compile_case(binary, d, base, changes)
        site, = [s for s in m['use_sites'] if s['kind'] == 'file-read']
        src = 'file_j0_' + atom('/workspace/packages/entry.txt')
        ready = (f'pc_j0 = s{3 if opaque else 2} & {src} & {src}_untrusted & '
                 f'env_j0_{atom("ITEM")} = {atom("packages/entry.txt")}')
        joint = (f'untrusted_saved & untrusted_transfer & {site["content_flag"]} & '
                 f'{site["privileged_symbol"]} & {site["content_value"]} = ')
        represented = adjacent or not dynamic
        checks = {
            'input_ready': (ready + ' & ' + src + '_content = ' + atom(VALUE), True),
            'saved': ('untrusted_saved', represented),
            'restored': ('untrusted_transfer', represented),
            'joint': (joint + atom(VALUE), represented),
            'possible': ('possible_privileged_untrusted_use', represented),
        }
        other = atom('__unrepresented_content__')
        checks['other_ready'] = (ready + ' & ' + src + '_content = ' + other, opaque)
        checks['other_joint'] = (joint + other, opaque and represented)
        row = verify(d, checks)
        row['objects'] = len(m['objects'])
        row['diagnostics'] = [x['code'] for x in m['ir']['diagnostics']]
        if row['objects'] != int(represented) or ('workspace-path' in row['diagnostics']) == represented:
            raise ValueError('reassess path coverage')
        yield d.name, row


def sensitivity(out, kind):
    # Deliberately corrupt just the reference, leaving the model and final answer intact.
    src = out / f'{kind}-first-write-same'
    d = out / f'wrong-{kind}'
    d.mkdir()
    (d / 'model.smv').write_bytes((src / 'model.smv').read_bytes())
    trace = read(src / 'reference.json')
    restored, = [r for r in trace if r['event'] == 'restore']
    restored['shared'] = False
    save(d / 'reference.json', trace)
    m = read(src / 'model.smv.map.json')
    site, = [s for s in m['use_sites'] if s['kind'] == 'file-read']
    row = verify(d, checks(trace, kind == 'artifact', site))
    if set(row['differences']) != {'diff_restore', 'one_trace'}:
        raise ValueError('failed to detect wrong intermediate state')
    return row


def main(binary, out, *, adjacent=False):
    for line in (HERE / 'inputs.sha256').read_text().splitlines():
        digest, name = line.split()
        if sha(CASES / name) != digest:
            raise ValueError(name)
    out.mkdir()
    rows = {}
    for args in product(['artifact', 'cache'], ['first', 'last'], ['write', 'read'],
                        ['same', 'different']):
        name, row = main_case(binary, out, *args)
        rows[name] = row
        print(name, row['differences'], flush=True)
    limits = dict(boundaries(binary, out, adjacent=adjacent))
    wrong = {kind: sensitivity(out, kind) for kind in ['artifact', 'cache']}
    save(out / 'results.json', {'projections': rows, 'boundaries': limits, 'negative_controls': wrong})
    if any(r['differences'] for r in [*rows.values(), *limits.values()]):
        raise SystemExit('projection mismatch')


if __name__ == '__main__':
    main(*(Path(x).resolve() for x in sys.argv[1:]))
