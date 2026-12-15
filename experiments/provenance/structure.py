"""Compile a fixed anonymous archive sample; retain aggregate coverage, not model queries."""
import argparse
from collections import Counter
from pathlib import Path
import json
import statistics
import re
import shutil
import subprocess
import tempfile
import time

from sample import digest, rank

SELECTION = 'ab36cd700d31fd712bdd8ee0fc0f8b6069d313af731cde42ee0b6005e265cc9f'
VERDICTS = {'finite-model-only', 'unknown-coverage', 'no-modeled-shared-object'}


def rejection(message):
    for reason, indicators in [
            ('external-workflow', ('外部再利用workflow',)),
            ('local-reference', ('No such file or directory', 'ローカル参照')),
            ('calling-convention', ('再利用workflow', 'workflow_call')),
            ('resource-bound', ('の上限', '上限を超え')),
            ('matrix', ('matrix',)),
            ('continue-on-error', ('continue-on-error',)),
            ('dependency', ('needs',)),
            ('shape', ('mappingが必要', 'onイベントが必要', 'steps配列', 'runまたはuses')),
            ('syntax', ('YAML', 'deserializ', 'parse error'))]:
        if any(token in message for token in indicators):
            return reason
    return 'other'


def syntax_check(solver, root):
    request = b'read_model -i model.smv\nflatten_hierarchy\nshow_vars -s\nquit\n'
    try:
        proc = subprocess.run([solver, '-int'], cwd=root, input=request,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90)
    except subprocess.TimeoutExpired:
        return 'timeout'
    text = proc.stdout.decode(errors='replace')
    if proc.returncode or re.search(r'error|\bundefined\b|aborting|not well typed|cannot assign', text, re.I):
        return 'diagnostic'
    if len(re.findall(r'Number of bits: [0-9]+', text)) != 1:
        return 'incomplete'
    return 'loaded'


def convert(binary, folder, sha, solver=None):
    item = folder/(sha + '.yml')
    if not item.is_file():
        return dict(status='missing')
    if digest(item) != sha:
        raise ValueError('archive member mismatch')
    # Only a single file is made visible in each workspace; no action checkout,
    # shell invocation, network fetch, actual service or security query.
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        (root/'input.yml').write_bytes(item.read_bytes())
        started = time.monotonic()
        rc = subprocess.run([binary, 'compile', 'input.yml', '--output', 'model.smv'],
                            cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        elapsed = round((time.monotonic()-started)*1000, 2)
        if rc.returncode != 0:
            return dict(status='rejected' if rc.returncode == 1 else 'runtime-error', ms=elapsed,
                        reason=rejection(rc.stderr.decode(errors='replace')))
        mapping = json.loads((root/'model.smv.map.json').read_text())
        model_bytes = (root/'model.smv').stat().st_size
        if not model_bytes or mapping['verdict'] not in VERDICTS:
            raise ValueError('empty model or unexpected manifest')
        jobs = mapping['ir']['jobs']
        return dict(status='converted', ms=elapsed, coverage=mapping['verdict'],
                    loading=syntax_check(solver,root) if solver else 'not-tested',
                    jobs=len(jobs), steps=sum(len(job['steps']) for job in jobs),
                    model_bytes=model_bytes, variables=len(mapping['variables']),
                    has_objects=bool(mapping['objects']),
                    diagnostics=sorted({r['code'] for r in mapping['ir']['diagnostics']}))


def stats(rows):
    if not rows:
        raise ValueError('empty cohort')
    ok = [r for r in rows if r['status'] == 'converted']
    counts = Counter(r['status'] for r in rows)
    if not ok:
        raise ValueError('no models')
    def distribution(key):
        values = [x[key] for x in ok]
        return dict(min=min(values), median=statistics.median(values), max=max(values))
    return dict(n=len(rows), statuses=dict(counts),
                rejection_reasons=dict(Counter(r['reason'] for r in rows if 'reason' in r)),
                loading=dict(Counter(r.get('loading','not-tested') for r in ok)),
                coverage=dict(Counter(r['coverage'] for r in ok)),
                has_objects=sum(r['has_objects'] for r in ok),
                by_diagnostic=dict(Counter(c for r in ok for c in r['diagnostics'])),
                converted_only={k: distribution(k) for k in ('ms','jobs','steps','variables','model_bytes')})


def measure(binary, root, output, previous, solver=None):
    manifest = root/'selection.json'
    if digest(manifest) != SELECTION:
        raise ValueError('unexpected sample')
    rows = json.loads(manifest.read_text())['sample']
    if len(rows) != 500 or len({r['rank'] for r in rows}) != 500:
        raise ValueError('different population')
    output.mkdir()
    result = dict(compiler=digest(binary), selection=SELECTION, solver=digest(solver) if solver else None,
                  distinct_contents=len({r['sha256'] for r in rows}))
    if previous:
        old = {rank(json.loads(line)['repository']) for line in previous.read_text().splitlines()}
        result['overlap_with_prior_100'] = len(old & {r['rank'] for r in rows})
    records = []
    with (output/'observations.jsonl').open('x') as sink:
        for i, r in enumerate(rows, 1):
            obs = convert(binary,root/'inputs',r['sha256'],solver)
            records.append(obs)
            sink.write(json.dumps(obs, sort_keys=True) + '\n')
            sink.flush()
            if i == 100:
                result['pilot'] = stats(records)
                print('pilot',result['pilot']['statuses'],flush=True)
    result.update(remaining=stats(records[100:]), all=stats(records),
                  observations_digest=digest(output/'observations.jsonl'))
    with (output/'summary.json').open('x') as fh:
        json.dump(result,fh,indent=2,sort_keys=True)
        fh.write('\n')
    print('all', result['all']['statuses'],result['all']['coverage'])
    return 'runtime-error' not in result['all']['statuses']


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('binary', type=Path)
    ap.add_argument('archive_root', type=Path)
    ap.add_argument('output', type=Path)
    ap.add_argument('--previous', type=Path)
    ap.add_argument('--check-syntax',action='store_true')
    args=ap.parse_args()
    solver = shutil.which('NuSMV') if args.check_syntax else None
    if args.check_syntax and not solver:
        ap.error('NuSMV missing')
    raise SystemExit(0 if measure(args.binary.resolve(strict=True), args.archive_root, args.output,
                                 args.previous, Path(solver) if solver else None) else 1)
