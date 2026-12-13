"""Replay only the frozen filesystem operations. Do not run workflow code."""
from pathlib import Path
import json
import re
import subprocess
import sys
import tarfile
import zipfile

from fixtures import HERE, sha


def yaml(p):
    ruby = 'puts JSON.generate(YAML.safe_load(File.read(ARGV.fetch(0))))'
    return json.loads(subprocess.check_output(['ruby', '-ryaml', '-rjson', '-e', ruby, p]))


def child(root, name):
    p = root / name
    if not p.resolve().is_relative_to(root.resolve()) or p == root:
        raise ValueError(name)
    return p


def replay(src, work):
    work.mkdir()
    store, events, original, reads = {}, [], {}, {}

    def record(kind, p, **extra):
        events.append(dict(kind=kind, path=str(p.relative_to(work)), sha256=sha(p), **extra))

    def publish(fmt, key, root, path):
        base = child(root, path)
        archive = work / (key+'.'+fmt)
        assert (fmt, key) not in store
        with (zipfile.ZipFile(archive, 'x') if fmt == 'zip' else tarfile.open(archive, 'x')) as f:
            for p in sorted(base.rglob('*')):
                if not p.is_file():
                    continue
                name = str(p.relative_to(base if fmt == 'zip' else root))
                if fmt == 'zip':
                    f.write(p, name)
                else:
                    f.add(p, arcname=name)
                if not store:
                    original[str(p.relative_to(base))] = p.read_bytes()
                record('save', p, key=key, member=name)
        store[fmt, key] = archive

    def restore(fmt, key, root, path):
        archive = store[fmt, key]
        with (zipfile.ZipFile(archive) if fmt == 'zip' else tarfile.open(archive)) as f:
            for name in (f.namelist() if fmt == 'zip' else f.getnames()):
                data = f.read(name) if fmt == 'zip' else f.extractfile(name).read()
                p = child(child(root, path) if fmt == 'zip' else root, name)
                p.parent.mkdir(parents=True, exist_ok=True)
                with p.open('xb') as fp:
                    fp.write(data)
                record('restore', p, key=key, member=name)

    def operation(root, cmd):
        if cmd.startswith('mkdir -p '):
            child(root, cmd[9:]).mkdir(parents=True, exist_ok=True)
        elif cmd.startswith('cat '):
            p = child(root, cmd[4:])
            rel = str(p.relative_to(root).relative_to(p.relative_to(root).parts[0]))
            assert rel not in reads
            reads[rel] = p.read_bytes()
            record('read', p)
        else:
            match = re.fullmatch(r'echo "([a-z0-9-]+)" > ([a-z./]+)', cmd)
            if not match:
                raise ValueError(cmd)
            p = child(root, match[2])
            old = sha(p) if p.is_file() else None
            p.write_bytes((match[1]+'\n').encode())
            record('write', p, previous=old)

    inv = json.loads((src/'scenario.json').read_text()).get('cache_inventory', [])
    for stock in inv:
        root = work/'stock'
        path = stock['path'].removeprefix('/workspace/')
        for m in stock['members']:
            p = child(child(root, path), m['relative_path'])
            p.parent.mkdir(parents=True, exist_ok=True)
            content, = m['contents']
            p.write_bytes(content.encode())
            record('stock', p)
        publish('tar', stock['key'], root, path)
    for y in sorted((src/'.github/workflows').glob('*.yml')):
        for name, job in yaml(y)['jobs'].items():
            root = work/name
            root.mkdir()
            for step in job['steps']:
                if step.get('if') is False:
                    continue
                if 'run' in step:
                    for cmd in step['run'].split(' && '):
                        operation(root, cmd)
                    continue
                func, fmt, label = {
                    'actions/upload-artifact': (publish, 'zip', 'name'),
                    'actions/download-artifact': (restore, 'zip', 'name'),
                    'actions/cache/save': (publish, 'tar', 'key'),
                    'actions/cache/restore': (restore, 'tar', 'key'),
                }[step['uses'].split('@')[0]]
                spec = step['with']
                func(fmt, spec[label], root, spec['path'])
    assert sorted(original) == sorted(reads) == ['a/index.txt', 'b/index.txt']
    own = [original[k] for k in sorted(original)]
    assert own[0] != own[1]
    actual = [''.join(str(int(reads[k] == v)) for k, v in zip(sorted(reads), values, strict=True))
              for values in (own, own[::-1])]
    return dict(actual=actual, events=events)


def main(out):
    inputs = out/'inputs'
    assert {str(f.relative_to(inputs)): sha(f) for f in inputs.rglob('*') if f.is_file()} == json.loads((HERE/'inputs.json').read_text())
    (out/'local').mkdir()
    rows = {f.name: replay(f, out/'local'/f.name) for f in sorted(inputs.iterdir())}
    (out/'local.json').write_text(json.dumps(rows, indent=2)+'\n')
    print('workspaces checked', len(rows))


if __name__ == '__main__':
    if not __debug__:
        sys.exit('No -O')
    main(Path(sys.argv[1]).resolve())
