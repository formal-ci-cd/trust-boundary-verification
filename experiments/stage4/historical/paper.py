"""Post-hoc: was the discrepancy with the paper caused by the compiler revision?"""
from archive import CURRENT, blob
from probes import HERE, trial
from standard import FLAGS, Path, check, read, save, sha, sys


def main(base, old, current):
    if not __debug__:
        raise RuntimeError('Run without -O')
    dest = base / 'paper'
    dest.mkdir()
    source = base / 'inputs/current/.github/workflows'
    paper = read(HERE.parent / 'results/versions.json')['paper']
    for f in source.glob('*.yml'):
        assert f.read_bytes() == blob('.github/workflows/' + f.name, paper)
    probes = read(base / 'final/probes.json')
    local = {}
    for n in range(1, 6):
        case = f'A{n}-' + ('valid' if n == 5 else 'requested')
        scenario = read(base / 'final' / ('current-' + case) / 'scenario.json')
        for f in scenario['files']:
            content = blob(f['path'], CURRENT)
            assert content == blob(f['path'], paper)
            f['contents'] = [content.decode()]
        producer, = source.glob('artifact-a%d-*-producer.yml' % (5 if n == 5 else 1))
        consumer, = source.glob('artifact-a%d-*-consumer.yml' % n)
        row = trial(current, dest / ('checkout-' + case), producer, consumer, n, scenario)
        baseline = probes['current-' + case]
        assert row['answers'] is not None and row['queries'] == baseline['queries']
        local[case] = dict(model=row['model'], scenario=row['scenario'], diagnostics=row['diagnostics'],
                           answers=row['answers'], unchanged=row['answers'] == baseline['answers'])
    rows = {}
    for key, probe in probes.items():
        if not key.startswith('current-'):
            continue
        case = key.removeprefix('current-')
        files = []
        for digest in probe['inputs']:
            f, = [p for p in source.glob('*.yml') if sha(p) == digest]
            files.append(f)
        scenario = base / 'final' / key / 'scenario.json'
        assert sha(scenario) == probe['scenario']
        pair = {}
        for name, binary in [('paper', old), ('current', current)]:
            r = check(binary, dest / (name + '-' + case), files, scenario, 60)
            pair[name] = {k: r.get(k) for k in ('model', 'status', 'objects', 'diagnostics', 'answers')}
        a, b = pair['paper']['answers'], pair['current']['answers']
        pair['flips'] = [k for k in FLAGS if a[k] != b[k]] if a and b else None
        pair['agrees_with_instrumented'] = b == {k: probe['answers'][k] for k in FLAGS} if b else None
        rows[case] = pair
        print(case, pair['flips'], pair['agrees_with_instrumented'], flush=True)
    assert len(rows) == 16
    save(dest / 'results.json', dict(paper=paper, rows=rows, checkout=local))


if __name__ == '__main__':
    main(*(Path(s).resolve() for s in sys.argv[1:]))
