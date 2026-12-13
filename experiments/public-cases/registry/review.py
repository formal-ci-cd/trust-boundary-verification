"""Offline provenance checks and outcome-independent pilot selection. Never execute YAML."""
import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
QUOTAS = {'artifact-other-run': 2, 'artifact-same-run': 3, 'cache-direct': 3, 'cache-setup': 2}
CASES_SHA = 'd0530420e197904c79ffd1c60ead259b54703541c3dc8f27917bf8f415f7ff38'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def require(ok, name):
    if not ok:
        raise ValueError(name)


def check_file(path, expected):
    require(path.is_file() and digest(path.read_bytes()) == expected, f'missing or changed: {path}')


def registry(snapshots):
    path = HERE/'cases.json'
    check_file(path, CASES_SHA)
    records = json.loads(path.read_text())['cases']
    require(len(records) == len({r['id'] for r in records}) == 9, 'case ids')
    counts = Counter(r['status'] for r in records)
    require(counts == {'paired': 4, 'partial': 1, 'report': 3, 'reference': 1}, counts)
    checked = 0
    for r in records:
        require(all(u.startswith('https://') for u in r['sources']), r['id'])
        if r['status'] == 'reference':
            manifest = (HERE/r['existing_manifest']).resolve()
            meta = json.loads(manifest.read_text())
            for item in meta['files'] + meta['externalAction']['files']:
                check_file(manifest.parent/item['snapshot'], item['sha256'])
            continue
        if r['status'] not in ('paired', 'partial'):
            require('files' not in r, r['id'])
            continue
        require(all(re.fullmatch('[0-9a-f]{40}', r[k]) for k in ('parent', 'fix')), r['id'])
        require(r['parent'] != r['fix'] and any(f['before'] != f['after'] for f in r['files']), r['id'])
        require(len({f['path'] for f in r['files']}) == len(r['files']), r['id'])
        for f in r['files']:
            for i, k in enumerate(('before', 'after')):
                name = f"{r['id']}-{i}-{Path(f['path']).name}.txt"
                require(re.fullmatch('[0-9a-f]{64}', f[k]), name)
                if snapshots:
                    check_file(snapshots/name, f[k])
                    checked += 1
    print('registry', dict(counts), 'external text snapshots checked', checked)
    if snapshots:
        require(checked == 16, 'expected 16 snapshots')
    return records


def rank(row):
    value = 'tbv-pilot-v1\n'+row['repository'].lower()+'\n'+row['commit']
    return digest(value.encode())


def select(root, excluded):
    manifest = root/'snapshots.jsonl'
    rows = [json.loads(s) for s in manifest.read_text().splitlines()]
    require(len(rows) == len({r['repository'].lower() for r in rows}) == 100, 'sample')
    population = Counter(r['group'] for r in rows)
    require(population == {'artifact-other-run': 2, 'artifact-same-run': 30,
                           'cache-direct': 33, 'cache-setup': 35}, population)
    total = 0
    for row in rows:
        for path, wanted in row['workflow_sha256'].items():
            check_file(root/'yaml'/row['repository']/row['commit']/path, wanted)
            total += 1
    require(total == 531, total)

    chosen = []
    for group, n in QUOTAS.items():
        candidates = [r for r in rows if r['group'] == group and r['repository'].lower() not in excluded]
        require(len(candidates) >= n, group)
        for row in sorted(candidates, key=rank)[:n]:
            chosen.append(dict(id=f'P{len(chosen)+1:02}', group=group, key=rank(row),
                               files=len(row['workflow_sha256'])))
    return dict(manifest=digest(manifest.read_bytes()), repositories=len(rows), workflows=total,
                population=population, pilot=chosen)


def sheet(records, selection):
    ids = [(r['id'], version) for r in records if r['status'] in ('paired', 'partial')
           for version in ('before', 'after')]
    ids.extend((r['id'], 'frozen') for r in selection['pilot'])
    return [dict(case=k, version=v) for k, v in ids]


def packet(out, sample, snapshots, records, selection, template):
    """Keep raw texts and the answer-free worksheets local, outside workflow directories."""
    out.mkdir()
    entries = []

    def add(case, version, name, data, wanted):
        require(digest(data) == wanted and Path(name).name == name, name)
        path = out/case/version/(name+'.txt')
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('xb') as f:
            f.write(data)
        check_file(path, wanted)
        entries.append(dict(case=case, version=version, path=str(path.relative_to(out)), sha256=wanted))

    for r in records:
        for f in r.get('files', []):
            basename = Path(f['path']).name
            for i, k in enumerate(('before', 'after')):
                raw = snapshots/f"{r['id']}-{i}-{basename}.txt"
                add(r['id'], k, basename, raw.read_bytes(), f[k])
    corpus = [json.loads(line) for line in (sample/'snapshots.jsonl').read_text().splitlines()]
    index = {rank(r): r for r in corpus}
    for selected in selection['pilot']:
        row = index[selected['key']]
        root = sample/'yaml'/row['repository']/row['commit']
        for name, wanted in sorted(row['workflow_sha256'].items()):
            add(selected['id'], 'frozen', name, (root/name).read_bytes(), wanted)
    with (out/'index.json').open('x') as f:
        json.dump(entries, f, ensure_ascii=False, indent=2)
        f.write('\n')
    for reviewer in ('A', 'B'):
        with (out/f'reviewer-{reviewer}.csv').open('xb') as f:
            f.write(template.read_bytes())
    print('packet files', len(entries))


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--snapshots', type=Path)
    p.add_argument('--sample', type=Path)
    p.add_argument('--create', action='store_true')
    p.add_argument('--packet', type=Path, help='new local output directory')
    args = p.parse_args()
    records = registry(args.snapshots)
    lock, template = HERE/'pilot.json', HERE/'annotation.csv'
    if args.create:
        require(args.sample and not lock.exists() and not template.exists(), 'need sample and new outputs')
    if args.sample:
        result = select(args.sample, {r['project'].lower() for r in records})
        if args.create:
            with lock.open('x') as f:
                json.dump(result, f, indent=2)
                f.write('\n')
        require(result == json.loads(lock.read_text()), 'selection changed')
    result = json.loads(lock.read_text())
    require(Counter(r['group'] for r in result['pilot']) == QUOTAS, 'strata')
    require(len({r['key'] for r in result['pilot']}) == sum(QUOTAS.values()), 'overlap')
    expected = sheet(records, result)
    columns = 'case version reviewer path_id policy assumptions source save restore retained read write joint change evidence notes'.split()
    if args.create:
        with template.open('x', newline='') as f:
            w = csv.DictWriter(f, columns, lineterminator='\n')
            w.writeheader()
            w.writerows(expected)
    with template.open(newline='') as f:
        reader = csv.DictReader(f)
        require(reader.fieldnames == columns and list(reader) ==
                [{k: row.get(k, '') for k in columns} for row in expected], 'template changed')
    print('pilot', len(result['pilot']), 'workflows', sum(r['files'] for r in result['pilot']),
          'blank records', len(expected), 'sample rechecked', bool(args.sample))
    if args.packet:
        require(args.sample and args.snapshots, 'packet needs sample and snapshots')
        packet(args.packet, args.sample, args.snapshots, records, result, template)


if __name__ == '__main__':
    main()
