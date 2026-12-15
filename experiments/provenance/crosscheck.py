"""Cross-check the frozen synthetic BDD probes with SAT. No new target selection."""
from pathlib import Path
import argparse
import json
import re
import shutil
import subprocess

from levels import HERE, MEDIA, REFERENCE, RIGHTS, VALUES, product, save, sha, decode


def parse(text, keys):
    text = text.replace('NuSMV > ', '')
    if re.search(r'error|\bundefined\b|aborting|not well typed|cannot assign', text, re.I):
        raise ValueError('solver diagnostic')
    props = ['FALSE'] + ['!probe_' + k for k in keys]
    found = re.findall(r'^-- invariant (.*?) +is (true|false) *$', text, re.M)
    if [s.strip() for s, _ in found] != props or found[0][1] != 'false':
        raise ValueError('missing proof, initial state, or answer')
    traces = re.split(r'^-- invariant .*? +is (?:true|false) *$', text, flags=re.M)[1:]
    for (prop, answer), trace in zip(found, traces, strict=True):
        if answer != 'false':
            continue
        if '-> State:' not in trace or (prop != 'FALSE' and not re.search(
                r'^\s*' + re.escape(prop.strip()[1:]) + r' = TRUE\s*$', trace, re.M)):
            raise ValueError('missing witness ' + prop)
    return {k: value == 'false' for k, (_, value) in zip(keys, found[1:], strict=True)}


def run(source, output):
    report = json.loads((source/'results.json').read_text())
    if any(sha(HERE / k) != report['protocol'][k] for k in ['plan.md', 'baseline.json', 'levels.py']):
        raise ValueError('wrong plan or runner')
    solver = Path(shutil.which('NuSMV')).resolve()
    if sha(solver) != report['binaries']['NuSMV']:
        raise ValueError('different NuSMV')
    expected = {'-'.join(case) for case in product(MEDIA, REFERENCE, RIGHTS, VALUES)}
    if set(report['cases']) != expected:
        raise ValueError('wrong case population')
    output.mkdir()
    results = {}
    for name, row in sorted(report['cases'].items()):
        d = source/name
        if row['status'] != 'match':
            raise ValueError('missing BDD result')
        for file in ['probes.smv', 'queries.json', 'probe.out', 'probe.err', 'request.txt']:
            if sha(d/file) != row['sha256'][file]:
                raise ValueError('input mismatch')
        serialized = json.loads((d/'queries.json').read_text())
        order = re.findall('^echo LEFT_([a-z0-9]+)$', (d/'request.txt').read_text(), re.M)
        if len(order) != len(serialized) or set(order) != set(serialized):
            raise ValueError('requests and expressions differ')
        queries = {k: tuple(serialized[k]) if isinstance(serialized[k], list)
                   else serialized[k] for k in order}
        bdd = decode((d/'probe.out').read_text(), (d/'probe.err').read_text(), queries)
        if bdd != row['answers']:
            raise ValueError('different BDD answers')
        # Nested EF is CTL, not a state invariant.
        keys = [k for k, expr in queries.items() if isinstance(expr, str)]
        commands = ['read_model -i probes.smv', 'go_bmc',
                    'check_invar_bmc_inc -a zigzag -k 1 -p "FALSE"']
        commands.extend(f'check_invar_bmc_inc -a zigzag -k 32 -p "!probe_{k}"' for k in keys)
        commands.extend(['quit', ''])
        request = '\n'.join(commands)
        (output/(name+'.request')).write_text(request)
        log = output/(name+'.log')
        try:
            proc = subprocess.run([solver, '-int'], input=request.encode(), stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, cwd=d, timeout=90)
            log.write_bytes(proc.stdout)
            if proc.returncode:
                raise ValueError('solver exit')
            answers = parse(log.read_text(), keys)
            results[name] = dict(sat=answers, log=sha(log),
                                 differs=[k for k in keys if answers[k] != bdd[k]])
        except (ValueError, subprocess.TimeoutExpired) as exc:
            results[name] = dict(unknown=str(exc))
    summary = dict(inputs=len(results), answers=sum(len(x.get('sat', {})) for x in results.values()),
                   differences=sum(len(x.get('differs', [])) for x in results.values()),
                   unknown_runs=sum('unknown' in x for x in results.values()))
    print(summary)
    save(output/'sat.json', dict(summary=summary, results=results))
    return summary == dict(inputs=48, answers=312, differences=0, unknown_runs=0)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('source', type=Path)
    ap.add_argument('output', type=Path)
    args = ap.parse_args()
    raise SystemExit(0 if run(args.source, args.output) else 1)
