"""Recheck the known before/after pair. No network or execution of steps."""
import argparse
import os
import subprocess
import tempfile
from pathlib import Path

from fixtures import CASES, ROOT, prepare, save
from model import run


def classification(row):
    a = row.get('answers')
    if (not a or a.get('live') is not True or a.get('untrusted_saved') is not True
            or any(v is None for v in a.values())):
        return 'unknown'
    if (a['materialized'] and a['joint'] and a['restored'] and a['possible_anywhere']
            and row.get('bounded_confirmation') and row.get('states')):
        return 'conditional-may-read'
    if not any(a[k] for k in ('restored', 'joint', 'materialized', 'possible_anywhere', 'explicit')):
        return 'blocked-in-model'
    return 'unknown'


def main():
    if not __debug__:
        raise RuntimeError('Run without -O')
    parser = argparse.ArgumentParser()
    parser.add_argument('--binary', type=Path)
    parser.add_argument('--out', type=Path, help='new output directory')
    args = parser.parse_args()
    if args.out is None:
        out = Path(tempfile.mkdtemp(prefix='composite-check-'))
    else:
        out = args.out.resolve()
        out.mkdir()
    print(out, flush=True)
    if args.binary is None:
        env = dict(os.environ, CARGO_TARGET_DIR=str(out / 'target'))
        subprocess.run(['cargo', 'build', '--offline', '--locked'], cwd=ROOT, check=True, env=env)
        binary = out / 'target/debug/workflow-smv'
    else:
        binary = args.binary.resolve()
    prepare(out / 'inputs')
    results = {}
    for case in CASES:
        row = run(binary, out / 'inputs', out, case, 'bound')
        row['verdict'] = classification(row)
        results[case] = row
        save(out / (case + '.json'), row)
        print(case, row['verdict'], row.get('states', {}), flush=True)
    save(out / 'results.json', results)
    if any(row['verdict'] == 'unknown' for row in results.values()):
        raise SystemExit(2)


if __name__ == '__main__':
    main()
