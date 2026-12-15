"""Offline three-stage contrasts. No workflow, action, or shell in the fixtures runs."""
from __future__ import annotations

import argparse
import hashlib
from itertools import product
import json
from pathlib import Path
import re
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
CASES = HERE.parent / 'stage4/cases'
# Expectations from plan.md.  Members of each pair are ordered amber, blue.
REFERENCE = {
    'idle':     (False, False, (False, False)),
    'read':     (True,  True,  (False, False)),
    'constant': (True,  True,  (True, True)),
    'branch':   (True,  True,  (True, False)),
    'replace':  (False, False, (True, True)),
    'opaque':   (None,  True,  (None, None)),
}
VALUES = ('amber', 'blue')
MEDIA = ('artifact', 'cache')
RIGHTS = ('read', 'write')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + '\n')


def atom(value):
    return 'v' + value.encode().hex()


def expected(mode, permission, value):
    used, candidate, effects = REFERENCE[mode]
    write = permission == 'write'
    return dict(placed=True, completed=True, l1=write, possible=write and candidate,
                l2=None if used is None else write and used,
                record=effects[VALUES.index(value)])


def make(d, medium, mode, permission, value):
    """Derive inputs only from the checked-in, inert, one-member controls."""
    d.mkdir()
    artifact = medium == 'artifact'
    folder = CASES / (medium + '-read-first')
    cfg = json.loads((folder / 'scenario.json').read_text())
    j = int(artifact)
    if artifact:
        producer = (folder / '0.yml').read_text()
        if producer.count('"witness"') != 1:
            raise ValueError('changed producer')
        (d / '0.yml').write_text(producer.replace('"witness"', f'"{value}"'))
    else:
        member, = cfg['cache_inventory'][0]['members']
        member['contents'] = [value + '\n']
    save(d / 'scenario.json', cfg)
    path = 'checked/entry.txt' if artifact else 'library/a'
    reader = (folder / f'{j}.yml').read_text()
    header, rest = reader.split('      - run: cat ' + path + '\n')
    if 'contents: write' not in header or 'echo "witness"' not in rest:
        raise ValueError('changed reader')
    header = header.replace('contents: write', 'contents: ' + permission)
    # Keep the same command positions, including a never-taken branch in the
    # negative controls.  The record is local data, never an actual remote effect.
    setup = 'echo "amber" > ' + path if mode == 'replace' else 'echo "ready"'
    if mode == 'opaque':
        code = ['unknown_local_transform']
    else:
        code = []
        if mode == 'read':
            code.append('cat ' + path)
        elif mode != 'idle':
            code.append('decision=$(cat ' + path + ')')
        condition = {'branch': '$decision', 'replace': '$decision',
                     'constant': 'amber'}.get(mode, 'blue')
        code.extend([f'if [ "{condition}" = "amber" ]; then',
                     '  echo "written" > record.txt', 'fi'])
    body = header + '      - run: ' + setup + '\n      - run: |\n'
    body += ''.join('          ' + line + '\n' for line in code)
    (d / f'{j}.yml').write_text(body)


def compile_model(d, binary):
    inputs = sorted(p.name for p in d.glob('*.yml'))
    cmd = [binary, 'compile', *inputs, '--scenario', 'scenario.json', '--trace-uses',
           '--trace-write-scope', 'contents', '--output', 'model.smv']
    original = json.loads((HERE/'baseline.json').read_text())['inputs_sha256'][d.name]
    if set(inputs) != {f for f in original if f.endswith('.yml')}:
        raise ValueError('input set changed')
    for filename, digest in original.items():
        if filename != 'model.smv' and sha(d / filename) != digest:
            raise ValueError('input drift')
    old = subprocess.run([*cmd[:-1], 'plain.smv'], cwd=d, capture_output=True)
    if old.returncode or sha(d/'plain.smv') != original['model.smv']:
        raise ValueError('baseline model changed')
    rc = subprocess.run([*cmd, '--trace-member-receipts'], cwd=d, capture_output=True)
    (d / 'compile.out').write_bytes(rc.stdout)
    (d / 'compile.err').write_bytes(rc.stderr)
    if rc.returncode:
        raise ValueError('compiler rejected input')
    original_model = (d/'plain.smv').read_text()
    model = (d/'model.smv').read_text()
    if project(model) != original_model:
        raise ValueError('observer changed existing model')
    return json.loads((d / 'model.smv.map.json').read_text())


def project(text):
    # Delete only observer declarations/definitions and their own init/next
    # blocks. A reference from another equation remains and fails comparison.
    text = re.sub(r'^  next\(member_receipt_\d+(?:_untrusted)?\) := case\n(?:    [^\n]*\n)+  esac;\n',
                  '', text, flags=re.M)
    return re.sub(r'^  (?:init\(member_receipt_\d+(?:_untrusted)?\)|member_receipt_\d+\w*) :[^\n]*\n',
                  '', text, flags=re.M)


def queries(m, medium, mode):
    a = medium == 'artifact'
    j = int(a)
    job = m['ir']['jobs'][j]
    if job['id'] != 'open' or len(job['steps']) != 3:
        raise ValueError('unexpected step order')
    target = '/workspace/' + ('checked/entry.txt' if a else 'library/a')
    file = f'file_j{j}_' + atom(target)
    record = f'file_j{j}_' + atom('/workspace/record.txt')
    success = [f'outcome_j{j}_s{i} = ' + atom('success') for i in range(3)]
    obj = 'object_0' if a else 'object_1'
    receipt, = [r for r in m['member_receipts'] if r['job'] == j and r['step'] == 0
                and r['object'] == obj and r['destination'] == target]
    prefix = f'pc_j{j} = s1 & ' + success[0]
    placed = ' & '.join([prefix, receipt['received'], receipt['untrusted']])
    done = ' & '.join([f'pc_j{j} = done', f'!cancelled_j{j}', *success])
    # This fixture has one supply and only one restore site. These observations
    # are intentionally not a generic classifier for arbitrary workflows.
    q = dict(placed=placed, l1=placed + ' & ' + receipt['scoped_write']['contents'],
             completed=done, possible=done + ' & possible_privileged_untrusted_use')
    if file in m['variables']:
        prior = f'untrusted_transfer & {file} & {file}_shared & {file}_untrusted'
        q['disagree'] = f"{prefix} & !(({prior}) <-> {receipt['untrusted']})"
    if mode == 'opaque':
        return q
    if record not in m['variables']:
        raise ValueError('record was not modeled')
    reads = [s for s in m['use_sites'] if s['kind'] == 'file-read' and s['job'] == j]
    if mode == 'idle':
        if reads:
            raise ValueError('unexpected read')
        use = 'privileged_untrusted_use'
    else:
        site, = reads
        if not (site['step'] == 2 and site['file'] == target):
            raise ValueError('wrong observation')
        use = site['scoped_write']['contents']
    # EF (placed & EF (...)) links both observations in one history.
    q.update(l2=(q['l1'], f'{done} & {use}'),
             yes=done + ' & ' + record, no=done + ' & !' + record,
             joint=(q['l1'], f'{done} & {use} & {record}'))
    return q


def execute(d, q, solver):
    # Avoid matching a result to its position. Each sentinel is part of the
    # formula NuSMV echoes; all markers and the full printed shape are checked.
    src = (d / 'model.smv').read_text()
    definitions = []
    cmds = ['read_model -i probes.smv', 'go', 'echo FSM', 'check_fsm',
            'echo SEED', 'pick_state -v', 'echo PICKED']
    for k, expr in q.items():
        if not re.fullmatch('[a-z][a-z0-9]*', k):
            raise ValueError(k)
        # A CTL expression cannot appear in a combinational DEFINE.
        if isinstance(expr, str):
            definitions.append(f'  probe_{k} := {expr};')
            predicate = 'probe_' + k
        else:
            left, right = expr
            definitions.extend([f'  start_{k} := {left};', f'  goal_{k} := {right};'])
            predicate = f'(start_{k} & EF goal_{k})'
        cmds += ['echo LEFT_' + k, f'check_ctlspec -p "AG !{predicate}"', 'echo RIGHT_' + k]
    cmds += ['echo COMPLETE', 'quit', '']
    (d / 'probes.smv').write_text(src + '\nDEFINE\n' + '\n'.join(definitions) + '\n')
    (d / 'request.txt').write_text('\n'.join(cmds))
    try:
        rc = subprocess.run([solver, '-int'], input=(d / 'request.txt').read_bytes(),
                            capture_output=True, cwd=d, timeout=90)
    except subprocess.TimeoutExpired as exc:
        (d / 'probe.out').write_bytes(exc.stdout or b'')
        (d / 'probe.err').write_bytes(exc.stderr or b'')
        raise ValueError('timeout') from exc
    (d / 'probe.out').write_bytes(rc.stdout)
    (d / 'probe.err').write_bytes(rc.stderr)
    if rc.returncode:
        raise ValueError('solver exit ' + str(rc.returncode))
    return decode(rc.stdout.decode(), rc.stderr.decode(), q)


def decode(stdout, stderr, q):
    text = "\n".join(line.rstrip() for line in stdout.replace("NuSMV > ", "").splitlines())
    if re.search(r'error|\bundefined\b|aborting|not well typed|cannot assign',
                 text + '\n' + stderr, re.I):
        raise ValueError('solver diagnostic')
    marks = ['FSM', 'SEED', 'PICKED']
    for k in q:
        marks += ['LEFT_' + k, 'RIGHT_' + k]
    if re.findall(r'^(FSM|SEED|PICKED|LEFT_\w+|RIGHT_\w+|COMPLETE) *$', text, re.M) != marks + ['COMPLETE']:
        raise ValueError('missing or duplicated marker')
    if 'transition relation is total' not in text.split('FSM\n')[-1].split('SEED\n')[0]:
        raise ValueError('totality')
    if '-> State: 1.1 <-' not in text.split('SEED\n')[-1].split('PICKED\n')[0]:
        raise ValueError('empty initial states')
    if len(re.findall('^-- specification ', text, re.M)) != len(q) or not q:
        raise ValueError('answer count')
    result = {}
    for k, expr in q.items():
        block = text.split('LEFT_' + k + '\n')[1].split('RIGHT_' + k + '\n')[0]
        formula = f'AG !(start_{k} & EF goal_{k})' if isinstance(expr, tuple) else 'AG !probe_' + k
        answers = re.findall(r'^-- specification (.*?)  *is (true|false) *$', block, re.M)
        if len(answers) != 1 or answers[0][0].strip() != formula:
            raise ValueError('answer identity ' + k + ': ' + str(answers)[:100])
        result[k] = answers[0][1] == 'false'
    return result


def classify(answers):
    if answers.get('disagree'):
        raise ValueError('receipt disagrees with file state')
    if not answers['placed'] or not answers['completed']:
        raise ValueError('missing positive control')
    observed = {k: answers.get(k) for k in ('placed', 'completed', 'l1', 'l2', 'possible')}
    observed['record'] = None
    if answers.get('l2') and not (answers['l1'] and answers['possible']):
        raise ValueError('missing prerequisite for a read')
    if 'yes' in answers:
        if answers['yes'] == answers['no']:
            raise ValueError('missing or ambiguous effect')
        observed['record'] = answers['yes']
        if answers['joint'] != (answers['l2'] and answers['yes']):
            raise ValueError('joint inconsistent with deterministic effect')
    return observed


def pair(a, b):
    """Only a change in the observed effect can witness the mock contract."""
    if any(row['record'] is None for row in (a, b)):
        return None
    return a['record'] != b['record'] and a['l2'] and b['l2']


def evaluate(binary, solver, out):
    out.mkdir()
    cases, pairs = {}, {}
    digest = {p: sha(HERE/p) for p in ('plan.md', 'levels.py', 'baseline.json')}
    for medium, mode, right in product(MEDIA, REFERENCE, RIGHTS):
        key = '-'.join((medium, mode, right))
        valid = []
        for value in VALUES:
            name = key + '-' + value
            d = out / name
            make(d, medium, mode, right, value)
            pred = expected(mode, right, value)
            row = dict(expected=pred, status='unknown', actual=None)
            cases[name] = row
            try:
                m = compile_model(d, binary)
                row['diagnostics'] = [t['code'] for t in m['ir']['diagnostics']]
                allowed = {'cache-inventory-closed'} if medium == 'cache' else set()
                if mode == 'opaque':
                    allowed.add('shell-contract')
                if set(row['diagnostics']) != allowed:
                    raise ValueError('unsupported: ' + repr(row['diagnostics']))
                q = queries(m, medium, mode)
                save(d / 'queries.json', q)
                answers = execute(d, q, solver)
                row['answers'] = answers
                row['actual'] = classify(answers)
                row['status'] = 'match' if row['actual'] == pred else 'mismatch'
                valid.append(row['actual'])
            except (ValueError, KeyError) as exc:
                row['reason'] = str(exc)
            row['sha256'] = {p.name: sha(p) for p in sorted(d.iterdir()) if p.is_file()}
        pred = None if mode == 'opaque' else mode == 'branch' and right == 'write'
        status, actual = 'unknown', None
        if len(valid) == 2:
            actual = pair(*valid)
            if pred is None and actual is None:
                status = 'unexpressed'
            else:
                status = 'match' if pred == actual else 'mismatch'
        pairs[key] = dict(expected=pred, actual=actual, status=status)
    summary = dict(inputs=len(cases), pairs=len(pairs),
                   solver_answers=sum(len(v.get('answers', {})) for v in cases.values()),
                   **{s: sum(r['status'] == s for r in cases.values())
                      for s in ('match', 'mismatch', 'unknown')},
                   **{'pairs_' + s: sum(r['status'] == s for r in pairs.values())
                      for s in ('match', 'mismatch', 'unknown', 'unexpressed')})
    if len(cases) != 48 or len(pairs) != 24:
        raise ValueError('incomplete population')
    save(out/'results.json', dict(summary=summary, cases=cases, pairs=pairs, protocol=digest,
                                   binaries={'NuSMV': sha(Path(solver)), 'compiler': sha(binary)}))
    print(summary)
    return (summary['match'] == 48 and summary['pairs_match'] == 20
            and summary['pairs_unexpressed'] == 4 and summary['solver_answers'] == 392)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('binary', type=Path)
    parser.add_argument('output', type=Path)
    opt = parser.parse_args()
    raise SystemExit(0 if evaluate(opt.binary.resolve(strict=True), shutil.which('NuSMV'), opt.output) else 1)
