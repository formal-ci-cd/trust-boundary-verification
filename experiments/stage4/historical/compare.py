"""Summarize raw trials. Keep missing answers separate from negative answers."""
from collections import Counter
import gzip
from hashlib import sha256
import json
import re

from archive import CURRENT, OLD, blob
from probes import HERE
from standard import FLAGS, Path, read, save, sha, sys


def locations(value):
    if isinstance(value, list):
        return set().union(*(locations(x) for x in value))
    if not isinstance(value, dict):
        return set()
    own = {Path(value['uri']).name} if 'uri' in value else set()
    return own.union(*(locations(x) for x in value.values()))


def findings(run):
    return sorted([r['ruleId'], sorted(locations(r))] for r in run['results'])


def scans(out):
    archive = 'results/core-artifact-tool-baselines/'
    meta = json.loads(blob(archive + 'property-level-comparison.json'))
    result = {}
    for tool in ('zizmor', 'codeql-default', 'codeql-broad'):
        spec = meta['outputs'][tool]
        data = blob(archive + spec['output'])
        raw = gzip.decompress(data)
        assert sha256(data).hexdigest() == spec['compressedSHA256']
        assert sha256(raw).hexdigest() == spec['rawSHA256']
        run, = json.loads(raw)['runs']
        result[tool] = findings(run)
        assert len(result[tool]) == spec['totalFindings']
    rows = {'archived': result}
    for label, rev in [('prior', OLD), ('current', CURRENT)]:
        w = out / 'inputs' / label / '.github/workflows'
        files = sorted(w.glob('*.yml'))
        source = {p.name: sha(p) for p in files}
        assert len(files) == 7 and all(p.read_bytes() == blob('.github/workflows/' + p.name, rev) for p in files)
        if rev == OLD:
            assert source == meta['inputSHA256']
        data = out / 'scanner'
        observed = {}
        for tool, path in [('zizmor', data / label), ('codeql-default', data / label / 'default'),
                           ('codeql-broad', data / label / 'broad')]:
            run, = read(path.with_suffix('.sarif'))['runs']
            log = path.with_suffix('.log').read_text()
            inv, = run['invocations']
            assert inv['executionSuccessful'] is True
            driver = run['tool']['driver']
            if tool == 'zizmor':
                assert sorted(Path(p).name for p in re.findall(r'completed (.+\.yml)', log)) == sorted(source)
            else:
                assert 'CodeQL scanned 7 out of 7' in log
                assert sorted(Path(a['location']['uri']).name for a in run['artifacts']) == sorted(source)
            hits = findings(run)
            observed[tool] = dict(version=driver['semanticVersion'], findings=hits,
                                  same_rules_and_files_as_archived=hits == result[tool])
            if tool != 'zizmor':
                observed[tool]['rules'] = len(driver['rules'])
        rows[label] = dict(inputs=source, scans=observed)
    return rows


def detailed(out, scans, fixed):
    pairs = {}
    probes = read(out / 'final/probes.json')
    assert len(probes) == 32
    for key, row in probes.items():
        label, name = key.split('-', 1)
        d = out / 'final' / key
        assert sha(d / 'model.smv') == row['model']
        assert all(h in scans[label]['inputs'].values() for h in row['inputs'])
        assert row['answers'] is not None and row['queries'].keys() == row['answers'].keys()
        assert sha(d / 'scenario.json') == row['scenario']
        if label == 'current':
            prior = probes['prior-' + name]
            assert all(row[k] == prior[k] for k in ('scenario', 'model', 'queries', 'answers', 'diagnostics'))
            pairs[name] = {k: row[k] for k in ('scenario', 'model', 'answers')}
            pairs[name]['diagnostics'] = Counter(row['diagnostics'])
    for i, k in enumerate(('01', '24', '20', '27', '57'), 1):
        row = probes[f'prior-A{i}-mixed']
        if not fixed:
            continue
        assert fixed[k]['files'] == row['inputs']
        assert fixed[k]['scenario'] == sha(HERE / ('A5.json' if i == 5 else 'A1-A4.json'))
        assert read(out / 'final' / f'prior-A{i}-mixed/scenario.json') == read(HERE / ('A5.json' if i == 5 else 'A1-A4.json'))
        assert fixed[k]['answers'] == {f: row['answers'][f] for f in FLAGS}
        pairs[f'A{i}-mixed']['standard_control'] = k
    return dict(models=len(probes), answers=sum(len(x['answers']) for x in probes.values()), identical_pairs=pairs)


def snapshot(out, folder, key, rows):
    d = out / folder / key
    x = rows[key]
    assert sha(d / 'model.smv') == x['model']
    text = (d / 'model.smv').read_text()
    diagnostics = read(d / 'model.smv.map.json')['ir']['diagnostics']
    opaque = sum('TanStack/config/.github/setup@main' in t['message'] and t['code'] == 'action-contract'
                 for t in diagnostics)
    inert = [f for f in FLAGS if f'  init({f}) := FALSE;' in text and f'  next({f}) := {f};' in text]
    return dict(files=x['files'], model=x['model'], status=x.get('status'), initial=x.get('initial'),
                objects=x['objects'], diagnostics=Counter(x['diagnostics']), opaque_setup=opaque,
                constant_false_self_loops=inert, answers=x['answers'])


def versions(out):
    trial = out / 'confirmation'
    assert sha(out / 'final/probes.json') == sha(trial / 'final/probes.json')
    results = read(trial / 'paper/results.json')
    assert len(results['rows']) == 16 and len(results['checkout']) == 5
    for k, row in results['rows'].items():
        for version in ('paper', 'current'):
            d = trial / 'paper' / (version + '-' + k)
            assert row[version]['model'] == sha(d / 'model.smv')
        if row['paper'] == row['current']:
            row['same_standard_model_and_result'] = True
            del row['paper']
        else:
            row['same_standard_model_and_result'] = False
    return results


def main(out, bundle):
    if not __debug__:
        raise RuntimeError('Run without -O')
    for name, expected in read(HERE / 'versions.json')['inputs'].items():
        root = bundle if name in ('results-68.tsv', 'input-sha256.txt') else HERE
        if root is not None:
            assert sha(root / name) == expected, name
    rows = read(out / 'standard/results.json')
    longer = read(out / 'extended/results.json')
    fixed = {k: r for k, r in rows.items() if k.isdigit()}
    assert len(fixed) == (68 if bundle else 0)
    dynamic = read(out / 'dynamic/results.json')
    manifest = read(HERE.parents[1] / 'public-cases/tanstack/manifest.json')
    tan = {}
    for name in ('pre-incident', 'mitigation'):
        assert rows[name]['files'] == [x['sha256'] for x in manifest['files']
                                       if x['variant'] == name and x['snapshot'].endswith('.yml')]
        assert longer[name]['model'] == rows[name]['model'] == dynamic[name]['model']
        tan[name] = {'35s': snapshot(out, 'standard', name, rows),
                     '300s': snapshot(out, 'extended', name, longer), 'dynamic60s': dynamic[name]}
    summary = {}
    for k, r in fixed.items():
        assert r['model'] == sha(out / 'standard' / k / 'model.smv')
        summary[k] = dict(model=r['model'], sha_changed=r['model'] != r['old_model'], objects=r['objects'],
                          status=r.get('status'), status_changed=r.get('status') != r['prior_status'],
                          flips=r['flips'], reachable=([f for f in FLAGS if r['answers'][f]] if r['answers'] else None))
    comparison = None if not fixed else dict(
        table=sha(bundle / 'results-68.tsv'), inputs=sha(bundle / 'input-sha256.txt'), flags=FLAGS,
        distinct_inputs=len({(tuple(r['files']), r['scenario']) for r in fixed.values()}),
        distinct_models=len({r['model'] for r in fixed.values()}),
        answers=sum(len(r['answers'] or {}) for r in fixed.values()),
        statuses=Counter(r['status'] for r in summary.values()), cases=summary)
    tools = scans(out)
    legacy = read(out / 'archive/archive.json')
    assert len(legacy) == 11
    report = dict(revisions=[OLD, CURRENT], tools=tools, archived_smv=legacy, tanstack=tan,
                  probes=detailed(out, tools, fixed), version_control=versions(out), fixed68=comparison)
    save(out / 'results.json', report)


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve(), None if sys.argv[2] == '-' else Path(sys.argv[2]).resolve())
