"""Regression only on the two frozen snapshots. Evaluate offline model predicates, never steps."""
from collections import Counter
from pathlib import Path
import re
import subprocess
import sys

from fixtures import CASES, HERE, ROOT, SOURCE, read, save, sha


def atom(s):
    return 'v' + s.encode().hex()


def check(d, name, predicate, bounded=False):
    """One property per process. Unfinished checks have no truth value."""
    if bounded:
        cmd = ['NuSMV', '-int']
        start = 'go_bmc'
        check = 'check_invar_bmc_inc -a zigzag -k 32'
    else:
        cmd = ['NuSMV', '-dynamic', '-coi', '-int']
        start = 'go'
        check = 'check_invar'
    request = (f'read_model -i model.smv\n{start}\necho BEGIN\n'
               f'{check} -p "!({predicate})"\necho END\nquit\n')
    (d / (name + '.cmd')).write_text(request)
    try:
        proc = subprocess.run(cmd, cwd=d, input=request, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, timeout=100)
    except subprocess.TimeoutExpired:
        return None
    (d / (name + '.log')).write_text(proc.stdout)
    log = proc.stdout.replace('NuSMV > ', '')
    if proc.returncode or re.search('error|undefined|abort|not well typed|cannot assign|not built', log, re.I):
        return None
    block = re.findall(r'^BEGIN *$(.*?)^END *$', log, re.M | re.S)
    if len(block) != 1:
        return None
    values = re.findall(r'^-- invariant .+ is (true|false) *$', block[0], re.M)
    if values == ['false'] and '-> State: 1.1 <-' in block[0]:
        return True
    if values == ['true'] and not bounded:
        return False
    return None


def queries(manifest):
    jobs = manifest['ir']['jobs']
    p, = [i for i, j in enumerate(jobs) if j['run'] == 0 and j['id'] == 'benchmark-pr']
    c, = [i for i, j in enumerate(jobs) if j['run'] == 1 and j['id'] == 'release']
    permissions = jobs[c]['permissions']
    if permissions is None:
        permissions = manifest['ir']['workflows'][jobs[c]['run']]['permissions']
    assert permissions['id-token'] == 'write'
    objects = manifest['objects']
    assert len(objects) == 3 and all(obj['cache'] and obj['post'] for obj in objects)
    src, = [obj for obj in objects if obj['job'] == p]
    dst, = [obj for obj in objects if obj['job'] == c]
    assert src['name'] == dst['name'] and src['path'] == dst['path']
    s = dst['step']
    site, = [x for x in manifest['use_sites'] if x['job'] == c and x['step'] == s + 1
             and x['kind'] == 'opaque-may-read']
    assert jobs[c]['steps'][s + 1]['operations'] == [
        {'kind': 'Opaque', 'script': 'pnpm install --frozen-lockfile'}]
    assert '.runs.steps[4]' in site['source']
    obj = src['id']
    member, = [m for m in manifest['members'] if m['object'] == obj]
    others = ' & '.join('!' + o['id'] for o in objects if o != src)
    saved = f"{obj} & {member['presence']} & {others}"
    taint = f"{saved} & {obj}_untrusted & {member['origin']} & untrusted_saved"
    done = f"pc_j{c} = s{s+2} & outcome_j{c}_s{s+1} = {atom('success')}"
    restored = f"{saved} & cache_hit_j{c}_s{s} = {atom('true')} & transfer"
    joint = f"{taint} & {restored} & privileged_untrusted_download & {site['privileged_symbol']} & {done}"
    file = f"file_j{p}_{atom(src['path'])}"
    materialized = f"{joint} & pc_j{p} = done & {file} & {file}_untrusted"
    # Transfer is tested even if the producer is treated as trusted.
    return {'live': done + f" & pc_j{p} = done", 'saved': saved + ' & ' + done,
            'untrusted_saved': taint + ' & ' + done, 'restored': restored + ' & ' + done,
            'joint': joint, 'materialized': materialized,
            'possible_anywhere': 'possible_privileged_untrusted_use',
            'explicit': 'privileged_untrusted_use'}, (src, dst, site)


def trace(d, route):
    src, dst, site = route
    # Examine the very same SAT witness, including the identity selected at restoration.
    p, c, s = src['id'], dst['job'], dst['step']
    log = (d / 'witness.log').read_text()
    block = re.split(r'-> (State|Input): 1\.(\d+) <-', log)
    state = {}
    change = {}
    for kind, n, fragment in zip(block[1::3], block[2::3], block[3::3], strict=True):
        n = int(n)
        state.update(re.findall(r'^    (\w+) = (\w+) *$', fragment, re.M))
        if kind != 'State':
            continue
        if state.get(p + '_member_v_untrusted') == 'TRUE':
            change.setdefault('saved', n)
        if state.get(f'cache_hit_j{c}_s{s}') == atom('true') and 'restored' not in change:
            assert state[f'choice_j{c}_s{s}'] == str(int(p.split('_')[1]) + 1)
            file = f"file_j{c}_{atom(dst['path'])}"
            assert all(state[file + k] == 'TRUE' for k in ('', '_shared', '_untrusted'))
            change['restored'] = n
        if state.get(site['privileged_symbol']) == 'TRUE':
            assert state[f'may_read_j{c}'] == 'TRUE'
            change.setdefault('may_read', n)
    assert change['saved'] < change['restored'] < change['may_read']
    return change


def run(binary, root, out, case, mode):
    dest = out / (case + '-' + mode)
    dest.mkdir()
    files = [root / case / '.github/workflows' / f for f in ('bundle-size.yml', 'release.yml')]
    scenario = read(HERE / (case + '.json'))
    if mode == 'no-origin':
        scenario['assume_pr_merge_checkout'] = False
    if mode == 'current-policy':
        scenario['cache_policy'] = 'github-current-2026-11-14'
    save(dest / 'scenario.json', scenario)
    args = []
    if mode != 'baseline':
        path = SOURCE / 'composite-contracts.json' if mode == 'expand' else HERE / 'same-store.json'
        args = ['--composite-sources', path]
    cmd = [binary, 'compile', *files, '--output', dest / 'model.smv', '--scenario',
           dest / 'scenario.json', '--trace-uses', *args]
    subprocess.run(cmd, cwd=ROOT, timeout=60, check=True, stdout=subprocess.DEVNULL)
    model = read(dest / 'model.smv.map.json')
    result = dict(model=sha(dest / 'model.smv'), objects=len(model['objects']),
                  diagnostics=Counter(d['code'] for d in model['ir']['diagnostics']))
    if mode in ('baseline', 'expand'):
        result['answers'] = None
        return result
    q, route = queries(model)
    result['queries'] = q
    answers = {k: check(dest, k, v) for k, v in q.items()}
    result['answers'] = answers
    if answers['materialized']:
        result['bounded_confirmation'] = check(dest, 'witness', q['materialized'], True)
        if result['bounded_confirmation']:
            result['states'] = trace(dest, route)
    return result


def main(binary, out):
    if not __debug__:
        raise RuntimeError('Run without -O')
    inputs = out / 'inputs'
    meta = read(SOURCE / 'manifest.json')
    for entry in meta['files']:
        if entry['snapshot'].endswith('.yml'):
            assert sha(inputs / entry['snapshot']) == entry['sha256']
    action = meta['externalAction']['files'][0]
    assert sha(SOURCE / action['snapshot']) == action['sha256']
    models = out / 'models'
    models.mkdir()
    rows = {}
    for mode in ('baseline', 'expand', 'bound', 'no-origin', 'current-policy'):
        for case in CASES:
            key = case + '-' + mode
            row = run(binary, inputs, models, case, mode)
            print(key, row['objects'], row['answers'], flush=True)
            rows[key] = row
            save(models / (key + '.json'), row)
    save(out / 'models.json', rows)


if __name__ == '__main__':
    main(*(Path(x).resolve() for x in sys.argv[1:]))
