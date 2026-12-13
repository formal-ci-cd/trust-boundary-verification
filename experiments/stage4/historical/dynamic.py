"""Additional diagnostic only. Same SMV and predicates, dynamic BDD variable reordering."""
from probes import answer
from standard import FLAGS, Path, read, save, sha, sys


def main(base):
    rows = read(base / 'standard/results.json')
    out = base / 'dynamic'
    out.mkdir()
    results = {}
    for key in ('pre-incident', 'mitigation'):
        d = out / key
        d.mkdir()
        smv = d / 'model.smv'
        smv.write_bytes((base / 'standard' / key / 'model.smv').read_bytes())
        if sha(smv) != rows[key]['model']:
            raise ValueError(key)
        results[key] = dict(model=sha(smv), answers=answer(d, {k: k for k in FLAGS}))
        print(key, results[key], flush=True)
        save(out / 'results.json', results)


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve())
