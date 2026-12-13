"""Replay frozen models with the current Rust CLI. Never run workflow commands."""
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run import read, run, save, sha

FLAGS = ['transfer', 'untrusted_saved', 'untrusted_transfer', 'privileged_untrusted_download',
         'untrusted_use', 'privileged_untrusted_use', 'possible_privileged_untrusted_use']


def check(binary, d, ys, scenario, timeout):
    d.mkdir()
    args = ['--scenario', scenario] if scenario else []
    cmd = [binary, 'compile', *ys, *args, '--output', 'model.smv']
    row = dict(files=[sha(f) for f in ys], scenario=sha(scenario) if scenario else None,
               answers=None, compile=run(d, 'compile', cmd, 60))
    if row['compile']['status'] != 0:
        return row
    mapping = read(d / 'model.smv.map.json')
    row.update(model=sha(d / 'model.smv'), objects=len(mapping['objects']),
               diagnostics=[x['code'] for x in mapping['ir']['diagnostics']])
    cmd = [binary, 'verify', 'model.smv', '--log', 'check.log', '--timeout', str(timeout)]
    res = run(d, 'verify', cmd, timeout + 15)
    row['verify'] = res
    output = d / 'verify.out'
    if not output.is_file() or not output.stat().st_size:
        return row
    v = read(output)
    row.update(status=v['status'], initial=v['initial_states_nonempty'])
    if (res['status'] == v['exit_code'] == 0 and v['initial_states_nonempty'] is True
            and v['status'].startswith('completed-') and len(v['properties']) == 7):
        by_expr = {p['expression']: p['value'] for p in v['properties']}
        assert all(isinstance(by_expr['AG !' + k], bool) for k in FLAGS)
        row['answers'] = {k: not by_expr['AG !' + k] for k in FLAGS}
    return row


def main(binary, out, bundle, snapshots):
    if not __debug__:
        raise RuntimeError('Run without -O')
    out.mkdir()
    rows = {}
    for v in ('pre-incident', 'mitigation'):
        source = snapshots / v / '.github/workflows'
        rows[v] = check(binary, out / v, [source / f for f in ('bundle-size.yml', 'release.yml')], None, 35)
        print(v, rows[v].get('status'), rows[v].get('objects'), flush=True)
        save(out / 'results.json', rows)
    if bundle is None:
        return
    for line in (bundle / 'input-sha256.txt').read_text().splitlines():
        expected, filename = line.split(None, 1)
        assert sha(bundle / filename) == expected
    with (bundle / 'results-68.tsv').open() as f:
        old = list(csv.DictReader(f, delimiter='\t'))
    assert [r['id'] for r in old] == [f'{n:02}' for n in range(1, 69)]
    for prior in old:
        name = prior['id']
        source = bundle / 'cases' / name
        ys = [source / s for s in (source / 'workflow-order.txt').read_text().splitlines()]
        assert all(y.parent == source for y in ys)
        row = check(binary, out / name, ys, source / 'old-scenario.json', 300)
        assert all(prior[k] in ('reachable', 'unreachable') for k in FLAGS)
        orig = {k: prior[k] == 'reachable' for k in FLAGS}
        flips = None if not row['answers'] else [k for k in FLAGS if orig[k] != row['answers'][k]]
        rows[name] = dict(row, prior=orig, prior_status=prior['status'], old_model=prior['model_sha256'], flips=flips)
        save(out / 'results.json', rows)
        print(name, row.get('status'), flips, flush=True)


if __name__ == '__main__':
    main(*(None if v == '-' else Path(v).resolve() for v in sys.argv[1:]))
