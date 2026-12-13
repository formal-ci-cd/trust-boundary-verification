"""Read saved results, without running old workflows or relabelling timeouts."""
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys

from compare import codeql, zizmor
from run import read, save, sha

PAPER = '713305e512c1c6a47008100519670ac091abf4b3'


def old(name):
    return subprocess.check_output(['git', 'show', f'{PAPER}:benchmarks/results/{name}'])


def historical():
    summary = old('summary.md').decode()
    groups = summary.split('## 変異コーパス v4')
    assert len(groups) == 2
    provenance = {}
    for line in old('provenance_legacy.tsv').decode().splitlines():
        case, revision, model, *_ = line.split('\t')
        provenance[case] = [revision, model]
    out = []
    for group, count, text in zip(('original19', 'additional3'), (19, 3), groups):
        rows = [s.split('|') for s in text.splitlines() if s.startswith('| ') and not s.startswith('| 構成 ')]
        assert len(rows) == count
        for row in rows:
            name, result = (v.strip() for v in row[1:3])
            z = json.loads(old('zizmor/' + name + '.json'))
            c = json.loads(old('codeql/' + name + '.sarif'))
            if isinstance(z, dict):
                assert z == {'findings': []}
            item = dict(group=group, case=name, summary=result,
                        zizmor=zizmor(z if isinstance(z, list) else z['findings']),
                        zizmor_format='list' if isinstance(z, list) else 'empty-wrapper',
                        codeql=codeql(c))
            if group == 'original19':
                item['revision'], item['model'] = provenance[name]
                item['ctl_status'] = json.loads(old('ours/' + name + '.json'))['status']
            out.append(item)
    assert len({v['case'] for v in out}) == 22
    return out


def crosswalk(folder, dest):
    population = read(folder / 'population.json')
    for path, digest in population['files'].items():
        assert sha(Path(path)) == digest
    trials = population['attempts']
    panel = {r['id']: r for r in read(folder / 'panel-results.json')['records']}
    supplement = {r['id']: r for r in read(folder / 'supplement-results.json')['records']}
    later = {r['id']: r for r in read(folder / 'time-extension.json')}
    rows = read(folder / 'recompiled.json')['rows']
    keys = {r['id'] for r in rows}
    assert len(keys) == len(rows) == 208 and len(panel) == 20 and len(supplement) == 46
    assert len(trials) == 48 and {t['id'] for t in trials} <= keys
    assert not panel.keys() & supplement.keys() and panel.keys() | supplement.keys() <= keys
    assert sum(t['status'] == 'timeout' for t in trials) == 46
    with dest.open('x') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['n', 'id_sha256', 'series', 'old', 'two_day', 'pre', 'v3', 'changed_pre',
                    'td6v4', 'td6v8', 'set', 'both', 'old_final_flips', 'extended_both'])
        for row in rows:
            key = row['id']
            attempts = [t for t in trials if t['id'] == key]
            status = {t['attempt']: t['status'] for t in attempts}
            assert len(status) == len(attempts) and set(status) <= {'td6v4', 'td6v8'}
            case = panel.get(key) or supplement.get(key)
            subset = 'panel' if key in panel else 'small' if key in supplement else ''
            both = case['old_final'] is not None if case else ''
            if case:
                assert row['n'] == case['n']
            w.writerow([row['n'], hashlib.sha256(key.encode()).hexdigest(), row['series'],
                        row['old'], row['two_day'], row['pre'], row['final'], row['pre'] != row['final'],
                        status.get('td6v4', ''), status.get('td6v8', ''), subset, both,
                        len(case['old_final']) if both else '',
                        later[key]['old_final'] is not None if key in later else ''])


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run without -O')
    save(Path(sys.argv[1]) / 'archive.json', historical())
    if len(sys.argv) > 2:
        crosswalk(Path(sys.argv[2]), Path(sys.argv[1]) / 'crosswalk.csv')
