"""Prepare two fixed, already disclosed incident regression inputs. No workflow execution."""
import json
import shutil
import sys
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = ROOT / 'experiments/public-cases/tanstack'
CASES = ('pre-incident', 'mitigation')


def read(p):
    return json.loads(p.read_text())


def sha(p):
    return sha256(p.read_bytes()).hexdigest()


def save(p, value):
    with p.open('x') as f:
        json.dump(value, f, indent=2, ensure_ascii=False)
        f.write('\n')


def prepare(out):
    if not __debug__:
        raise RuntimeError('Run without -O')
    meta = read(SOURCE / 'manifest.json')
    action = meta['externalAction']['files'][0]
    assert sha(SOURCE / action['snapshot']) == action['sha256']
    out.mkdir()
    for case in CASES:
        paths = [p for p in meta['files'] if p['variant'] == case and p['snapshot'].endswith('.yml')]
        assert [Path(p['snapshot']).name for p in paths] == ['bundle-size.yml', 'release.yml']
        for entry in paths + [action]:
            original = SOURCE / entry['snapshot']
            assert sha(original) == entry['sha256']
            dest = out / case / (entry['upstreamPath'] if entry != action else '.github/actions/tanstack-config-setup/action.yml')
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(original, dest)
            assert sha(dest) == entry['sha256']


if __name__ == '__main__':
    prepare(Path(sys.argv[1]))
