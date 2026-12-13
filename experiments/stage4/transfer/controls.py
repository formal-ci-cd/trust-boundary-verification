"""Check source overlap, model scope and rejection of corrupted evidence in memory."""
from collections import Counter
from copy import deepcopy
from pathlib import Path
import subprocess
import sys

from audit import HERE, decode, read, sha, trace_check

REV = 'ef48c48750e494eb36bb6ddc448f097e954b8076'


def main(out):
    def git(*args, data=None):
        return subprocess.check_output(['git', *args], input=data)

    tree = git('ls-tree', '-r', '-z', REV).split(b'\0')
    old = [line.split(b'\t', 1)[0].split()[2] for line in tree if line.endswith((b'.yml', b'.yaml'))]
    inputs = out/'inputs'
    assert {str(f.relative_to(inputs)): sha(f) for f in inputs.rglob('*') if f.is_file()} == read(HERE/'inputs.json')
    new = [git('hash-object', '--stdin', data=p.read_bytes()).strip() for p in inputs.rglob('*.yml')]
    print('old, new, distinct new, overlap:', len(old), len(new), len(set(new)), len(set(new) & set(old)))
    assert len(new) == 30 and len(set(new)) == 21 and not set(new) & set(old)
    scope = Counter(read(p)['verdict'] for p in (out/'models').glob('*/model.smv.map.json'))
    print(scope)
    assert scope == {'unknown-coverage': 20}

    d = out/'models/ac-both'
    raw = (d/'probe.out').read_text()+'\n'+(d/'probe.err').read_text()
    q = read(d/'queries.json')
    assert decode(raw, q)['joint']
    for broken in (raw.replace('RIGHT_joint', 'absent'), raw+'\nTYPE ERROR\n',
                   raw.replace('transition relation is total', 'unverified'),
                   raw.replace('-> State: 1.1 <-', 'no seed')):
        assert broken != raw and decode(broken, q) is None

    mapping = read(d/'model.smv.map.json')
    local = read(out/'local.json')['ac-both']
    assert trace_check(raw, mapping, local)['hashes_matched'] == 8
    changed = deepcopy(local)
    item = next(e for e in changed['events'] if e['kind'] == 'read')
    item['sha256'] = '0'*64
    try:
        trace_check(raw, mapping, changed)
    except AssertionError:
        print('Rejected four corrupted logs and a changed local digest.')
    else:
        raise AssertionError('accepted a changed read')


if __name__ == '__main__':
    if not __debug__:
        sys.exit('No -O')
    main(Path(sys.argv[1]).resolve())
