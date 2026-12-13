"""Cross-check versioned SARIF, frozen YAML and finite model verdicts for the known regression."""
from collections import Counter
from pathlib import Path
import gzip
import hashlib
import json
import subprocess
import sys

from fixtures import CASES, HERE, SOURCE, read, save, sha

PRODUCER = 'bundle-size.yml'
CONSUMER = 'release.yml'
ENTRY = {'zizmor/dangerous-triggers', 'actions/cache-poisoning/poisonable-step',
         'actions/untrusted-checkout/medium'}


def locations(value):
    # Include related locations and code-flow thread locations. No merging across alerts.
    if isinstance(value, list):
        return set().union(*(locations(x) for x in value))
    if not isinstance(value, dict):
        return set()
    own = {Path(value['uri']).name} if 'uri' in value else set()
    return own.union(*(locations(x) for x in value.values()))


def summarize(run):
    rules, alerts = Counter(), []
    for item in run['results']:
        files = locations(item)
        assert files
        rule = item['ruleId']
        rules[rule] += 1
        alerts.append(dict(files=sorted(files), rule=rule,
                           entry=rule in ENTRY and PRODUCER in files,
                           dispatch='workflow_dispatch' in item['message']['text'],
                           both={PRODUCER, CONSUMER} <= files))
    return dict(total=len(alerts), rules=rules, entry=sum(r['entry'] for r in alerts),
                links=sum(r['both'] for r in alerts),
                dispatch_in_entry=sum(r['entry'] and r['dispatch'] for r in alerts),
                version=run['tool']['driver'].get('semanticVersion'))


def current(out):
    rows = {}
    manifest = read(SOURCE / 'manifest.json')
    for case in CASES:
        base = out / 'inputs' / case
        expected = {item['upstreamPath']: item['sha256'] for item in manifest['files']
                    if item['variant'] == case and item['snapshot'].endswith('.yml')}
        expected['.github/actions/tanstack-config-setup/action.yml'] = manifest['externalAction']['files'][0]['sha256']
        assert {str(p.relative_to(base)): sha(p) for p in base.rglob('*') if p.is_file()} == expected
        analyzed = {}
        for tool in ['default', 'broad', 'zizmor']:
            p = out / 'scanner' / case
            if tool != 'zizmor':
                p = p / tool
            run, = read(p.with_suffix('.sarif'))['runs']
            invocation, = run['invocations']
            assert invocation['executionSuccessful'] is True
            log = p.with_suffix('.log').read_text()
            if tool == 'zizmor':
                assert all(any('completed ' in line and line.endswith(path) for line in log.splitlines())
                           for path in expected)
            else:
                assert {a['location']['uri'] for a in run['artifacts']} == set(expected)
                assert 'CodeQL scanned 3 out of 3' in log
            row = summarize(run)
            if tool != 'zizmor':
                row['rule_count'] = len(run['tool']['driver']['rules'])
            analyzed[tool] = row
        rows[case] = dict(files=expected, scans=analyzed)
    return rows


def historical():
    def blob(name):
        return subprocess.check_output(['git', 'show', 'dfdde9141d773a2ac46c37ef0294678337f22cfe:' + name])
    data = json.loads(blob('results/tanstack-cache-chain/property-level-comparison.json'))
    rows = {}
    for tool in ('codeql-incident-available-default', 'codeql-current-security-and-quality',
                 'zizmor-current-regular'):
        rows[tool] = {}
        for case in CASES:
            spec = data['tools'][tool][case]
            packed = blob(spec['input'])
            raw = gzip.decompress(packed)
            assert spec['inputSHA256'] in [hashlib.sha256(x).hexdigest() for x in (packed, raw)]
            run, = json.loads(raw)['runs']
            row = summarize(run)
            assert row['total'] == spec['findingCount']
            assert row['entry'] == spec['targetEntryFindingCount']
            assert row['links'] == spec['sameFindingLinksProducerAndConsumer']
            rows[tool][case] = row
    return rows


def validate(rows):
    assert len(rows) == 10
    for case in CASES:
        before = case == CASES[0]
        for mode in ('baseline', 'expand'):
            row = rows[case + '-' + mode]
            assert row['objects'] == 0 and row['answers'] is None
            assert row['diagnostics']['NoModeledSharedObject'] == 1
        for mode in ('bound', 'no-origin', 'current-policy'):
            row = rows[case + '-' + mode]
            assert row['objects'] == 3 and row['diagnostics']['composite-cache-assumption'] == 3
            a = row['answers']
            assert a['live'] is True
            assert a['saved'] is (not before or mode != 'current-policy')
            assert a['untrusted_saved'] is (not before or mode == 'bound')
            assert a['restored'] is (before and mode != 'current-policy')
            for q in ('joint', 'materialized', 'possible_anywhere'):
                assert a[q] is (before and mode == 'bound'), (case, mode, q)
            assert a['explicit'] is False
            if a['materialized']:
                assert row['bounded_confirmation'] is True
                assert row['states']['saved'] < row['states']['restored'] < row['states']['may_read']


def main(out, models):
    if not __debug__:
        raise RuntimeError('Run without -O')
    rows = read(models / 'models.json')
    validate(rows)
    for name, row in rows.items():
        assert row['model'] == sha(models / 'models' / name / 'model.smv')
    report = dict(current=current(out), archived_different_inputs=historical(),
                  inputs={f.name: sha(f) for f in [HERE/'plan.md', HERE/'same-store.json',
                          HERE/'pre-incident.json', HERE/'mitigation.json', SOURCE/'manifest.json']},
                  models=rows)
    save(out / 'comparison.json', report)


if __name__ == '__main__':
    main(*(Path(v).resolve() for v in sys.argv[1:]))
