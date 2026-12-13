"""Sensitivity only. Retain the 35-second trial separately."""
from standard import Path, sys, check, read, save


def main(binary, base, snapshots):
    trial = read(base / 'standard/results.json')
    out = base / 'extended'
    out.mkdir()
    rows = {}
    for name in ('pre-incident', 'mitigation'):
        w = snapshots / name / '.github/workflows'
        files = [w / f for f in ('bundle-size.yml', 'release.yml')]
        row = check(binary, out / name, files, None, 300)
        if row.get('model') != trial[name]['model']:
            raise ValueError(name)
        rows[name] = row
        save(out / 'results.json', rows)
        print(name, row.get('status'), row.get('answers'), flush=True)


if __name__ == '__main__':
    main(*(Path(v).resolve() for v in sys.argv[1:]))
