"""Post hoc comparison of common flags. Report visibility omitted separately, always retain inventory."""
from pathlib import Path
import re
import sys

from run import HERE, decode, read, run, save, sha


def probe(case, dest, compiler, variant):
    d = dest / case.name
    d.mkdir()
    scenario = case / 'scenario.json'
    if variant != 'original':
        data = read(scenario)
        assert data.pop('repository_visibility') == 'public'
        scenario = d / 'scenario.json'
        save(scenario, data)
    inputs = sorted(case.glob('*.yml'))
    if variant == 'v4':
        pins = ['ea165f8d65b6e75b540449e92b4886f43607fa02', 'd3f86a106a0bac45b974a628896c90dbdf5c8093']
        for path, pin in zip(inputs, pins, strict=True):
            text, n = re.subn(r'(actions/(?:upload|download)-artifact@)[0-9a-f]{40}', r'\g<1>' + pin, path.read_text())
            assert n == 1
            (d / path.name).write_text(text)
        inputs = sorted(d.glob('*.yml'))
    cmd = [compiler, 'compile', *inputs, '--scenario',
           scenario, '--output', 'model.smv']
    status = run(d, 'compile', cmd, 45)['status']
    if status != 0:
        msg = (d / 'compile.err').read_text() if status != 'timeout' else ''
        field = re.search(r'unknown field `(\w+)`', msg)
        return {'compile': status, 'unsupported': field[1] if field else None, 'answers': None}
    m = d / 'model.smv'
    flags = re.findall(r'^CTLSPEC NAME no_(\w+) := AG !\1;', m.read_text(), re.M)
    assert len(set(flags)) == len(flags) == 7
    commands = ['read_model -i model.smv', 'go', 'echo FSM', 'check_fsm',
                'echo SEED', 'pick_state -v', 'echo PICKED']
    for k in flags:
        commands.extend([f'echo LEFT_{k}', f'check_ctlspec -p "AG !{k}"', f'echo RIGHT_{k}'])
    stdin = '\n'.join(commands + ['echo COMPLETE', 'quit', ''])
    (d / 'invoke.txt').write_text(stdin)
    rc = run(d, 'verify', ['NuSMV', '-dynamic', '-int'], 60, stdin)['status']
    answers = None
    if rc == 0:
        answers = decode((d / 'verify.out').read_text() + '\n' + (d / 'verify.err').read_text(), flags)
    mapping = read(d / 'model.smv.map.json')
    return {'compile': status, 'model': sha(m), 'verify': rc, 'answers': answers,
            'diagnostics': [v['code'] for v in mapping['ir']['diagnostics']],
            'objects': len(mapping['objects'])}


def main(out, old, new):
    if not __debug__:
        raise RuntimeError('Run without -O')
    out.mkdir()
    data = {}
    for variant in ('original', 'reduced', 'v4'):
        for label, exe in [('paper', old), ('current', new)]:
            name = label + '_' + variant
            dest = out / name
            dest.mkdir()
            print(name, sha(exe), flush=True)
            cases = sorted((HERE / 'cases').glob('artifact-*' if variant == 'v4' else '*'))
            data[name] = {p.name: probe(p, dest, exe, variant) for p in cases}
    save(out / 'revisions.json', data)


if __name__ == '__main__':
    main(*(Path(s).resolve() for s in sys.argv[1:]))
