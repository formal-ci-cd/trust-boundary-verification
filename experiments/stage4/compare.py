"""Derive case, pair and timing tables from the three offline runs."""
from collections import Counter
from pathlib import Path
import re
import sys

from run import HERE, decode, read, save, sha


def zizmor(rows):
    positions = []
    for row in rows:
        for loc in row['locations']:
            if loc['symbolic']['kind'] == 'Primary':
                path = loc['symbolic']['key']['Local']['verbatim_path']
                line = loc['concrete']['location']['start_point']['row'] + 1
                positions.append([row['ident'], Path(path).name, line])
    assert len(positions) == len(rows)
    return positions


def codeql(sarif):
    run, = sarif['runs']
    assert run['invocations'][0]['executionSuccessful']
    positions = []
    for row in run['results']:
        loc = row['locations'][0]['physicalLocation']
        path = loc['artifactLocation']['uri']
        positions.append([row['ruleId'], Path(path).name, loc['region']['startLine']])
    return positions


def order_witness(text, site):
    """Project one finished_read counterexample, including unchanged state values."""
    block = text.split('LEFT_finished_read', 1)[1].split('RIGHT_finished_read', 1)[0]
    f = "file_j%d_v%s" % (site['job'], site['file'].encode().hex())
    signals = [f + '_shared', site['content_flag'], site['privileged_symbol'], 'pc_j' + str(site['job'])]
    state, trace = {}, []
    parts = re.split(r'-> State: ([0-9.]+) <-', block)
    for label, segment in zip(parts[1::2], parts[2::2], strict=True):
        state.update(re.findall(r'^ +([a-zA-Z0-9_]+) = (\w+)', segment.split('-> Input:')[0], re.M))
        values = [state[key] for key in signals]
        if not trace or values != trace[-1][1:]:
            trace.append([label, *values])
    assert trace and trace[-1][1:3] == ['FALSE', 'TRUE'] and trace[-1][-1] == 'done'
    return trace


def collect(folder, case):
    name = case.name
    d = folder / 'local' / name
    r = read(d / 'run.json')
    inputs = [[p.name, sha(p)] for p in sorted(case.glob('*.yml'))]
    assert inputs == r['files'] and r['scenario'] == sha(case / 'scenario.json')
    assert r['expected'] == {k: v for k, (_, v) in read(case / 'expected.json').items()}
    if r['answers'] is not None:
        assert r['model'] == sha(d / 'model.smv')
        log = (d / 'verify.out').read_text() + '\n' + (d / 'verify.err').read_text()
        assert r['answers'] == decode(log, r['expected'])
        idx = r['site']['symbol'].split('_')[-1]
        actual = [s for s in (d / 'invoke.txt').read_text().splitlines() if s.startswith('check_ctlspec')]
        assert actual == [f'check_ctlspec -p "AG !({q.replace("@", idx)})"'
                          for q, _ in read(case / 'expected.json').values()]
        assert decode(log.replace('LEFT_ready', 'X'), r['expected']) is None
        assert decode(log + '\nTYPE ERROR', r['expected']) is None
    files = list(case.glob('*.yml'))
    yaml = '\n'.join(p.read_text() for p in files)
    inventory = read(case / 'scenario.json').get('cache_inventory')
    declared = ('uses: actions/upload-artifact@' in yaml and 'uses: actions/download-artifact@' in yaml
                or bool(inventory) and 'uses: actions/cache@' in yaml)
    data = dict(inputs=inputs, scenario=r['scenario'], model=r.get('model'), declared=declared,
                site=r['site']['file'] if 'site' in r else None, expected=r['expected'],
                answers=r['answers'], diagnostics=r.get('diagnostics'))
    if r['answers'] and r['answers'].get('finished_read'):
        data['trace'] = order_witness(log, r['site'])
    z = r['zizmor']
    ref = folder / 'local' / z['id']
    assert read(ref / 'run.json')['files'] == inputs
    zlog = (ref / 'zizmor.err').read_text() if z['status'] == 0 else ''
    z_ok = all('completed ' in line for line in zlog.splitlines() if '.yml' in line)
    z_ok &= all('/' + y.name in zlog for y in files) and 'ERROR' not in zlog
    data['zizmor'] = zizmor(read(ref / 'zizmor.out')) if z_ok else None
    cq = folder / 'codeql' / name
    if (cq / 'reuse').exists():
        cq = cq.parent / (cq / 'reuse').read_text().strip()
    assert read(folder / 'local' / cq.name / 'run.json')['files'] == inputs
    status, ms = map(int, (cq / 'status').read_text().split())
    log = (cq / 'tool.log').read_text()
    count = len(inputs)
    data['codeql'] = None
    if status == 0 and f'CodeQL scanned {count} out of {count} GitHub Actions files' in log:
        sarif = read(cq / 'results.sarif')
        run, = sarif['runs']
        assert run['tool']['driver']['semanticVersion'] == '2.27.6'
        assert {Path(a['location']['uri']).name for a in run['artifacts']} == {y.name for y in files}
        data['codeql'] = codeql(sarif)
    costs = dict(compile=r['compile']['ms'], verify=r.get('verify', {}).get('ms'),
                 zizmor=z['ms'] if z['id'] == name else None, codeql=ms if cq.name == name else None)
    return data, costs


def contrasts():
    for kind, base, negatives in [
        ('artifact', 'positive', ['absent', 'local-same', 'readonly']),
        ('cache', 'exact', ['local-same', 'lookup', 'readonly', 'trusted', 'wrong-scope', 'wrong-version'])
    ]:
        for other in negatives:
            yield 'prior', kind + '-' + base, kind + '-' + other
        yield 'order', kind + '-read-first', kind + '-read-last'
    yield 'preserve', 'cache-exact', 'cache-prefix'


def pair(cases, group, left, right):
    a, b = cases[left], cases[right]
    result = dict(group=group, left=left, right=right, same_yaml=a['inputs'] == b['inputs'])
    for tool in ('zizmor', 'codeql'):
        result[tool + '_same_rules'] = None
        if a[tool] is not None and b[tool] is not None:
            result[tool + '_same_rules'] = sorted(i[0] for i in a[tool]) == sorted(i[0] for i in b[tool])
    x, y = a['answers'], b['answers']
    if not x or not y or not (x['ready'] and y['ready']):
        return dict(result, status='unknown')
    stages = ['declared', 'transfer', 'untrusted_use', 'boundary']
    if group == 'order':
        assert a['scenario'] == b['scenario']
        a_yaml, b_yaml = [sum((p.read_text().splitlines() for p in sorted((HERE / 'cases' / c).glob('*.yml'))), [])
                          for c in (left, right)]
        assert a_yaml[:-2] + a_yaml[-2:][::-1] == b_yaml
        if not (x['finished_read'] and y['finished_read']):
            return dict(result, status='unknown')
    answers = [[a['declared'], b['declared']]] + [[x[k], y[k]] for k in stages[1:]]
    first = next((k for k, (u, v) in zip(stages, answers) if u != v), None)
    return dict(result, status='match' if x == a['expected'] and y == b['expected'] else 'diff',
                first_difference=first, distinguishes=[u != v for u, v in answers])


def main(folder):
    if not __debug__:
        raise RuntimeError('Run without -O')
    inventory = {p: v for v, p in (l.split('  ', 1) for l in (HERE / 'inputs.sha256').read_text().splitlines())}
    assert inventory == {str(f.relative_to(HERE)): sha(f) for f in (HERE / 'cases').glob('*/*') if f.is_file()}
    cases, costs = {}, {}
    for f in sorted((HERE / 'cases').iterdir()):
        cases[f.name], costs[f.name] = collect(folder, f)
    pairs = [pair(cases, *args) for args in contrasts()]
    assert len(cases) == 16 and len(pairs) == 12
    save(folder / 'comparison.json', dict(cases=cases, pairs=pairs))
    save(folder / 'timings.json', costs)
    print('answered', sum(len(c['answers'] or {}) for c in cases.values()))
    print(Counter((p['group'], p['status'], p.get('first_difference')) for p in pairs))
    for tool in ('zizmor', 'codeql'):
        alerts = [i[0] for c in cases.values() if c[tool] is not None for i in c[tool]]
        print(tool, Counter(alerts), 'unknown', sum(c[tool] is None for c in cases.values()))
        print('related', [a for a in alerts if re.match(r'^(cache-poisoning|artipacked)$|^actions/(artifact|cache)-poisoning(/|$)', a)])


if __name__ == '__main__':
    main(Path(sys.argv[1]))
