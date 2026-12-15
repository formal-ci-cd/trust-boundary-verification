"""Rebuild the archived syntax sample. Only copy hash-verified bytes, never run YAML."""
import argparse
import csv
import gzip
import hashlib
import json
from pathlib import Path
import re
import tarfile

# Guillaume Cardoen, A dataset of GitHub Actions workflow histories, CC BY 4.0.
# https://doi.org/10.5281/zenodo.20340547
META = 'b557752520849d50a99d3750a8f62b68'
ARCHIVE = '6b1f38ba8327734f8d155f25e3011507'


def digest(file, algo='sha256'):
    h = hashlib.new(algo)
    with file.open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def rank(repository):
    return hashlib.sha256(('tbv-structure-v1\n' + repository.lower()).encode()).hexdigest()


def choose(rows, count=500):
    latest = {}
    for r in rows:
        repo = r['repository'].lower()
        if not (re.fullmatch(r'[a-z0-9_.-]+/[a-z0-9_.-]+', repo)
                and re.fullmatch(r'\.github/workflows/[^/]+\.(?i:ya?ml)', r['file_path'])
                and re.fullmatch('[a-f0-9]{64}', r['file_hash'])
                and re.fullmatch('[a-f0-9]{40}', r['commit_hash'])
                and r['committed_date'].isdigit() and r['git_change_type'] != 'D'):
            continue
        ident = (int(r['committed_date']), r['commit_hash'], r['file_path'], r['file_hash'])
        if repo not in latest or latest[repo] < ident:
            latest[repo] = ident
    if len(latest) < count:
        raise ValueError('not enough repositories')
    ordered = sorted(latest, key=rank)
    return len(latest), [dict(rank=rank(key), sha256=latest[key][-1]) for key in ordered[:count]]


def select(meta, dest):
    if digest(meta, 'md5') != META:
        raise ValueError('different metadata')
    with gzip.open(meta, 'rt', newline='') as stream:
        pop, chosen = choose(csv.DictReader(stream))
    data = dict(population=pop, metadata_sha256=digest(meta), sample=chosen)
    with dest.open('x') as fh:
        json.dump(data, fh, indent=2)
    print(pop, len(chosen), digest(dest))


def unpack(archive, manifest, dest):
    selected = json.loads(manifest.read_text())['sample']
    if len(selected) != 500 or len({item['rank'] for item in selected}) != 500:
        raise ValueError('incorrect sample size')
    extract_by_hash(archive, {item['sha256'] for item in selected}, dest)


def extract_by_hash(archive, needed, dest):
    if digest(archive, 'md5') != ARCHIVE:
        raise ValueError('different archive')
    if not all(re.fullmatch('[a-f0-9]{64}', key) for key in needed):
        raise ValueError('invalid file digest')
    dest.mkdir()
    with gzip.open(archive) as stream, tarfile.open(fileobj=stream, mode='r|', bufsize=1024*1024) as tar:
        while needed and (entry := tar.next()) is not None:
            tar.members.clear()
            key = entry.name.removeprefix('workflows/')
            if key not in needed or not entry.isfile():
                continue
            if entry.size > 16 * 1024 * 1024:
                raise ValueError('member exceeds read limit')
            block = tar.extractfile(entry).read()
            if hashlib.sha256(block).hexdigest() != key:
                raise ValueError('content mismatch')
            with (dest/(key+'.yml')).open('xb') as fh:
                fh.write(block)
            needed.remove(key)
    print('unique files missing', len(needed))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('step', choices=['select', 'unpack'])
    parser.add_argument('root', type=Path)
    args = parser.parse_args()
    root = args.root
    if args.step == 'select':
        select(root/'workflows.csv.gz', root/'selection.json')
    else:
        unpack(root/'workflows.tar.gz', root/'selection.json', root/'inputs')
