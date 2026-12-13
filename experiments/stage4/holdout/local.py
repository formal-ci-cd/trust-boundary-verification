"""Local file operations only. No workflow, Action, shell or credential execution."""
from pathlib import Path
from hashlib import sha256
import json
import re
import subprocess
import sys
import tarfile
import zipfile

from inputs import HERE, expectations, sha


def yaml(p):
    code = 'puts JSON.generate(YAML.safe_load(File.read(ARGV.fetch(0))))'
    return json.loads(subprocess.check_output(['ruby', '-ryaml', '-rjson', '-e', code, p]))


def replay(root, case):
    src = root / 'inputs' / case
    work = root / 'local' / case
    work.mkdir()
    store, log = {}, []

    def record(event, path=None, **props):
        if path is not None:
            props.update(path=str(path.relative_to(work)), sha256=sha(path))
        log.append(dict(event=event, **props))

    def publish(fmt, key, p, member, version='same'):
        archive = work / (str(len(store)) + '.' + fmt)
        if fmt == 'zip':
            with zipfile.ZipFile(archive, 'x') as z:
                z.write(p, member)
        else:
            with tarfile.open(archive, 'x') as t:
                t.add(p, arcname=member)
        store[fmt, key, version] = archive
        record('archive', p, key=key, fmt=fmt, member=member)

    def request(step, space):
        spec = step['with']
        if step['uses'].startswith('actions/download-artifact@'):
            fmt, key, version = 'zip', spec['name'], 'same'
        else:
            fmt, key = 'tar', spec['key']
            version = 'different' if case.endswith('-split') else 'same'
        archive = store.get((fmt, key, version))
        if not archive:
            record('miss', key=key, fmt=fmt, version=version)
            return
        if fmt == 'zip':
            with zipfile.ZipFile(archive) as z:
                name, = z.namelist()
                data = z.read(name)
            dest = space / spec['path'] / name
        else:
            with tarfile.open(archive) as t:
                name, = t.getnames()
                data = t.extractfile(name).read()
            dest = space / name
        if not dest.resolve().is_relative_to(space):
            raise ValueError(dest)
        dest.parent.mkdir(exist_ok=True)
        dest.write_bytes(data)
        record('unpack', dest, fmt=fmt, key=key, member=name)

    def echo(step, space):
        match = re.fullmatch(r'echo "([a-z0-9-]+)" > ([a-z./]+)', step['run'])
        if not match or '..' in match[2] or match[2].startswith('/'):
            raise ValueError(step)
        dest = space / match[2]
        record_before = sha(dest) if dest.exists() else None
        dest.write_bytes((match[1] + '\n').encode())
        record('write', dest, previous=record_before)
        return dest

    workflows = src / '.github/workflows'
    jobs = yaml(workflows / 'shelve.yml')['jobs']
    bridge = jobs['arrange']['steps']
    reader = jobs['exhibit']['steps']
    seed, relay, last = [work / name for name in ['seed', 'relay', 'last']]
    for space in [seed, relay, last]:
        space.mkdir()
    if (workflows / 'collect.yml').exists():
        step, send = yaml(workflows / 'collect.yml')['jobs']['collect']['steps']
        p = echo(step, seed)
        if send['with']['path'] != p.name:
            raise ValueError(send)
        publish('zip', send['with']['name'], p, p.name)
    else:
        stock, = json.loads((src / 'scenario.json').read_text())['cache_inventory']
        entry, = stock['members']
        data, = entry['contents']
        p = seed / Path(stock['path']).name / entry['relative_path']
        p.parent.mkdir()
        p.write_bytes(data.encode())
        publish('tar', stock['key'], p, str(p.relative_to(seed)))
    request(bridge[0], relay)
    arrived = (relay / 'tray/petal.txt').is_file()
    if bridge[1].get('if', True):
        echo(bridge[1], relay)
    sent = False
    if bridge[2].get('if', True):
        spec = bridge[2]['with']
        p = relay / spec['path']
        if p.is_dir():
            p, = p.iterdir()
            publish('tar', spec['key'], p, str(p.relative_to(relay)))
            sent = True
        elif p.is_file():
            publish('zip', spec['name'], p, p.name)
            sent = True
        else:
            record('empty')
    else:
        record('save_skipped')
    request(reader[0], last)
    path = last / reader[1]['run'].removeprefix('cat ')
    delivered = path.is_file()
    consumed = delivered and reader[1].get('if', True)
    if consumed:
        data = path.read_bytes()
        record('read', path, size=len(data))
        if sha256(data).hexdigest() != log[0]['sha256']:
            raise ValueError('unexpected content')
    else:
        record('no_read')
    return dict(physical=[arrived, sent, delivered, consumed], events=log)


def main(root):
    base = root / 'inputs'
    if {str(p.relative_to(base)): sha(p) for p in base.rglob('*') if p.is_file()} != json.loads(
            (HERE / 'inputs.json').read_text()):
        raise ValueError('fixtures changed')
    (root / 'local').mkdir()
    rows = {case: replay(root, case) for case in expectations()}
    with (root / 'local.json').open('x') as fp:
        json.dump(rows, fp, indent=2)
        fp.write('\n')


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve())
