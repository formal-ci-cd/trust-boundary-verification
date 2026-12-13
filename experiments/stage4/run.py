"""Offline comparisons for synthetic workflows only. Requires an empty output path."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def read(p):
    return json.loads(p.read_text())


def save(p, obj):
    p.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + '\n')


def run(d, name, cmd, seconds, stdin=None):
    start = time.monotonic()
    try:
        a = subprocess.run(cmd, cwd=d, input=stdin, capture_output=True, text=True, timeout=seconds)
        (d / (name + '.out')).write_text(a.stdout)
        (d / (name + '.err')).write_text(a.stderr)
        status = a.returncode
    except subprocess.TimeoutExpired:
        status = 'timeout'
    return {'status': status, 'ms': round((time.monotonic() - start) * 1000)}


def decode(text, keys):
    """Require all gates and an unambiguous answer per marker. No partial scores."""
    text = text.replace('NuSMV > ', '')
    marks = ['FSM', 'SEED', 'PICKED']
    for k in keys:
        marks.extend(['LEFT_' + k, 'RIGHT_' + k])
    if re.findall(r'^(FSM|SEED|PICKED|LEFT_\w+|RIGHT_\w+|COMPLETE)[ \t]*$', text, re.M) != marks + ['COMPLETE']:
        return None
    if re.search('TYPE ERROR|undefined identifier|ERROR:|aborting|syntax error|cannot assign|not well typed', text, re.I):
        return None
    if not re.search(r'^FSM *$.*?transition relation is total.*?^SEED *$', text, re.M | re.S):
        return None
    if not re.search(r'^SEED *$.*?-> State: 1.1 <-.*?^PICKED *$', text, re.M | re.S):
        return None
    spec = r'^-- specification .* is (true|false)[ \t]*$'
    if len(re.findall(spec, text, re.M)) != len(keys):
        return None
    results = {}
    for k in keys:
        block = re.search(rf'^LEFT_{k} *$(.*?)^RIGHT_{k} *$', text, re.M | re.S)
        answers = re.findall(spec, block[1], re.M) if block else []
        if len(answers) != 1:
            return None
        results[k] = answers[0] == 'false'
    return results


def model(d, files, case, compiler):
    scenario = case / 'scenario.json'
    expected = read(case / 'expected.json')
    result = {'scenario': sha(scenario), 'expected': {k: v for k, (_, v) in expected.items()}, 'answers': None}
    cmd = [compiler, 'compile', *files, '--scenario', scenario, '--trace-uses', '--output', 'model.smv']
    result['compile'] = run(d, 'compile', cmd, 45)
    if result['compile']['status'] != 0:
        return result
    mapping = read(d / 'model.smv.map.json')
    result['model'] = sha(d / 'model.smv')
    result['diagnostics'] = [x['code'] for x in mapping['ir']['diagnostics']]
    sites = [x for x in mapping['use_sites'] if x['kind'] == 'file-read']
    if len(sites) != 1 or not sites[0]['content_flag']:
        return result
    idx = sites[0]['symbol'].split('_')[-1]
    result['site'] = sites[0]
    steps = ['read_model -i model.smv', 'go', 'echo FSM', 'check_fsm',
             'echo SEED', 'pick_state -v', 'echo PICKED']
    for k, (q, _) in expected.items():
        assert re.fullmatch(r'\w+', k) and not re.search(r'["\n\r]', q)
        steps.extend([f'echo LEFT_{k}', f'check_ctlspec -p "AG !({q.replace("@", idx)})"', f'echo RIGHT_{k}'])
    commands = '\n'.join(steps + ['echo COMPLETE', 'quit', ''])
    (d / 'invoke.txt').write_text(commands)
    result['verify'] = run(d, 'verify', ['NuSMV', '-dynamic', '-int'], 60, commands)
    if result['verify']['status'] == 0:
        text = (d / 'verify.out').read_text() + '\n' + (d / 'verify.err').read_text()
        result['answers'] = decode(text, expected)
    return result


def main(out, compiler):
    if not __debug__:
        raise RuntimeError('Run without -O')
    subprocess.run(['shasum', '-a', '256', '-c', 'inputs.sha256'], cwd=HERE, check=True, stdout=subprocess.DEVNULL)
    out.mkdir()
    zizmor = ROOT / '.tools/bin/zizmor'
    tools = dict(compiler=sha(compiler), nusmv=sha(Path(shutil.which('NuSMV'))), zizmor=sha(zizmor))
    save(out / 'tools.json', tools)
    seen = {}
    for case in sorted((HERE / 'cases').iterdir()):
        d = out / case.name
        d.mkdir()
        files = sorted(case.glob('*.yml'))
        key = tuple((p.name, sha(p)) for p in files)
        if key not in seen:
            cmd = [zizmor, '--offline', '--no-config', '--no-progress', '--no-exit-codes',
                   '--persona', 'regular', '--format', 'json', *files]
            z = run(d, 'zizmor', cmd, 60)
            if z['status'] == 0:
                assert isinstance(read(d / 'zizmor.out'), list)
            seen[key] = {'id': case.name, **z}
        r = model(d, files, case, compiler)
        save(d / 'run.json', dict(r, files=key, zizmor=seen[key]))
        print(case.name, r['answers'] == r['expected'], r['answers'], flush=True)
    assert sha(compiler) == tools['compiler']


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
