"""Collect changed workflow siblings at the exact pinned commit. No checkouts."""
import csv
import gzip
import json
from collections import defaultdict
from pathlib import Path
import re
import sys
from sample import rank, digest, META
from structure import SELECTION

def collect(root, dest):
    source = root/'workflows.csv.gz'
    manifest = root/'selection.json'
    if digest(source, 'md5') != META or digest(manifest) != SELECTION:
        raise ValueError('input drift')
    cohort = json.loads(manifest.read_text())['sample']
    groups = {x['rank']: defaultdict(lambda: defaultdict(set)) for x in cohort}
    repo = None
    with gzip.open(source, 'rt', newline='') as stream:
        for r in csv.DictReader(stream):
            if r['repository'] != repo:
                repo = r['repository']
                group = groups.get(rank(repo))
            if group is None or r['git_change_type'] == 'D':
                continue
            name, commit, key = r['file_path'], r['commit_hash'], r['file_hash']
            if (re.fullmatch(r'\.github/workflows/[^/]+\.(?i:ya?ml)',name)
                    and re.fullmatch('[a-f0-9]{40}',commit)
                    and re.fullmatch('[a-f0-9]{64}',key) and r['committed_date'].isdigit()):
                group[int(r['committed_date']),commit][name].add(key)
    plans = []
    unique = set()
    for row in cohort:
        histories = groups[row['rank']]
        latest = histories[max(histories)]
        name = max(latest)
        if max(latest[name]) != row['sha256']:
            raise ValueError('different primary input')
        files = {n:next(iter(v)) for n,v in sorted(latest.items()) if len(v)==1}
        plans.append(dict(primary=name, files=files, ambiguous=len(latest)-len(files)))
        unique.update(files.values())
    with dest.open('x') as f:
        json.dump(plans, f, sort_keys=True)
    print(len(plans), sum(len(x['files'])>1 for x in plans), len(unique), digest(dest),flush=True)

if __name__ == '__main__':
    collect(*map(Path,sys.argv[1:]))
