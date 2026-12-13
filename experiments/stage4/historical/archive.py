"""Check original CTL properties of archived SMV files (no archived code execution)."""
import json
import re
import subprocess

from probes import answer
from standard import Path, save, sha, sys

OLD = 'dfdde9141d773a2ac46c37ef0294678337f22cfe'
CURRENT = '8447f59077e44001ca58db501029dedaf2504786'


def blob(name, commit=OLD):
    return subprocess.check_output(['git', 'show', commit + ':' + name])


def cases():
    root = 'results/core-artifact-subset/'
    for x in json.loads(blob(root + 'analysis.json'))['results']:
        name = re.search('artifact-(a[1-5])-', x['consumer']['workflow']['file'])[1].upper()
        yield name, root + x['id'] + '.smv', x['status'], None
    for sub in ('', 'interleaving/', 'two-consumers/'):
        root = 'results/tanstack-cache-chain/' + sub
        meta = 'analysis-native.json' if sub else 'analysis.json'
        for x in json.loads(blob(root + meta))['cases']:
            name = x['variant']
            info = x['nusmv']
            yield (sub.rstrip('/') or 'sequential') + '-' + name, root + name + '.smv', info['verdict'], info['modelSHA256']


def main(dest):
    if not __debug__:
        raise RuntimeError('Run without -O')
    dest.mkdir()
    rows = {}
    for key, path, verdict, digest in cases():
        d = dest / key
        d.mkdir()
        model = d / 'model.smv'
        model.write_bytes(blob(path))
        assert not digest or digest == sha(model)
        expr, = re.findall('^CTLSPEC AG !(.+)$', model.read_text(), re.M)
        q = {'bad_path': expr}
        if key.startswith('two-consumers-'):
            fixed = ('save & key1 & restore1 & execute1 & key2 & restore2 & execute2'
                     ' & producer_pc = 4 & consumer1_pc = 2 & consumer2_pc = 2')
            for tag, outcome in [('neither', '!bad1 & !bad2'), ('first', 'bad1 & !bad2'),
                                 ('second', '!bad1 & bad2'), ('both', 'bad1 & bad2')]:
                q[tag] = fixed + ' & ' + outcome
        got = answer(d, q)
        expected = {'unsafe-counterexample': True, 'safe-within-model': False,
                    'possible': True, 'no-path-in-supported-model': False}[verdict]
        rows[key] = dict(file=path, model=sha(model), predicate=expr, prior=expected,
                         reachable=got['bad_path'] if got else None)
        if len(q) > 1:
            rows[key]['terminal_all_success'] = {k: got[k] if got else None for k in q if k != 'bad_path'}
        print(key, expected, got, flush=True)
    assert len(rows) == 11
    save(dest / 'archive.json', rows)


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve())
