"""Run offline zizmor and aggregate existing SARIF from these exact synthetic sources."""
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys

from inputs import expectations, HERE, sha


def read(p):
    return json.loads(p.read_text())


def require(test, context):
    if not test:
        raise ValueError(context)


def locations(tree, known):
    if isinstance(tree, list):
        for row in tree:
            yield from locations(row, known)
    if isinstance(tree, dict):
        if 'physicalLocation' in tree:
            loc = tree['physicalLocation']
            artifact = loc['artifactLocation']
            uri = artifact.get('uri') or known[artifact['index']]['location']['uri']
            start = loc['region']['startLine']
            yield [Path(uri).name, start, loc['region'].get('endLine', start)]
        for value in tree.values():
            yield from locations(value, known)


def checked_run(out, name, files, suite):
    root = out / 'codeql' / name
    stem = out / 'zizmor' / name if suite == 'zizmor' else root / suite
    log = stem.with_suffix('.log').read_text()
    run, = read(stem.with_suffix('.sarif'))['runs']
    invocation, = run['invocations']
    require(invocation['executionSuccessful'], stem)
    driver = run['tool']['driver']
    if suite == 'zizmor':
        require(driver['semanticVersion'] == '1.33.1', stem)
        for f in files:
            require(any('completed ' in s and s.endswith('/' + f.name) for s in log.splitlines()), f)
    else:
        require(driver['semanticVersion'] == '2.27.6' and (root / (suite + '.ok')).exists(), stem)
        require('codeql/actions-queries/0.6.41/' in log, stem)
        require(len(driver['rules']) == (17 if suite == 'default' else 27), stem)
        require({a['location']['uri'] for a in run['artifacts']} ==
                {'.github/workflows/' + p.name for p in files}, files)
        require(f'CodeQL scanned {len(files)} out of {len(files)}' in log, stem)
        hashes = {Path(line.split()[1]).name: line.split()[0]
                  for line in (root / 'hashes.txt').read_text().splitlines()}
        require(hashes == {p.name: sha(p) for p in files}, root)
    return run


def summarize(out, name, files, suite):
    run = checked_run(out, name, files, suite)
    workflow, = [p for p in files if p.name == 'shelve.yml']
    lines = workflow.read_text().splitlines()

    def line(fragment):
        position, = [i for i, text in enumerate(lines, 1) if fragment in text]
        return position

    store = line('uses: actions/cache/save@' if name.startswith('ac-') else 'uses: actions/upload-artifact@')
    read_at = line('run: cat ')
    alerts = []
    for item in run['results']:
        locs = list(locations(item, run.get('artifacts', [])))
        require(locs and all(p in [f.name for f in files] for p, _, _ in locs), item)
        spans = [(i, j) for p, i, j in locs if p == workflow.name]
        both = all(any(i <= target <= j for i, j in spans) for target in [store, read_at])
        alerts.append(dict(rule=item['ruleId'], locations=locs, both=both))
    return dict(alerts=alerts, store=store, read=read_at)


def main(out):
    base = out / 'inputs'
    require({str(p.relative_to(base)): sha(p) for p in base.rglob('*') if p.is_file()} ==
            read(HERE / 'inputs.json'), 'input lock')
    dest = out / 'zizmor'
    dest.mkdir()
    rows = {}
    for case in expectations():
        files = sorted((base / case / '.github/workflows').glob('*.yml'))
        if case.endswith('-split'):
            origin = case[:2] + '-pass'
            require({p.name: sha(p) for p in files} ==
                    {p.name: sha(p) for p in (base / origin / '.github/workflows').glob('*.yml')}, case)
            rows[case] = dict(reuse=origin)
            continue
        cmd = [HERE.parents[2] / '.tools/bin/zizmor', '--offline', '--no-config', '--no-exit-codes',
               '--no-progress', '--persona', 'regular', '--format', 'sarif', *files]
        with (dest / (case + '.sarif')).open('x') as data, (dest / (case + '.log')).open('x') as log:
            subprocess.run(cmd, stdout=data, stderr=log, timeout=90, check=True)
        rows[case] = {}
        for suite in ['default', 'broad', 'zizmor']:
            row = summarize(out, case, files, suite)
            rules = Counter(a['rule'] for a in row['alerts'])
            if case.endswith('-pass'):
                print(case, suite, dict(rules))
            reference = rows[case[:2] + '-pass'][suite] if not case.endswith('-pass') else row
            row['same_rules'] = rules == Counter(a['rule'] for a in reference['alerts'])
            rows[case][suite] = row
    with (out / 'scans.json').open('x') as fp:
        json.dump(rows, fp, indent=2)
        fp.write('\n')


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve())
