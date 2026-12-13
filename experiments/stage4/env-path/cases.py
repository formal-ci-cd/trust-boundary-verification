"""Paired synthetic inputs for the env-path extension."""
from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/'transfer'))
from fixtures import FIRST, workflow, scenario, NOTE, sha

VARIANTS = ('direct', 'load', 'store', 'both', 'skip')


def fixtures(out):
    out.mkdir()
    for kind in ('ac', 'ca'):
        ac = kind == 'ac'
        for mode in ('plain', 'reader'):
            for variant in VARIANTS:
                d = out/f'{kind}-{mode}-{variant}'
                d.mkdir()
                if ac:
                    (d/'01.yml').write_text(FIRST)
                before, after = workflow(ac, mode).split('  inspect:\n')
                assert before.count('          path: kit\n') == 2
                load = '${{ env.LOAD }}' if variant in ('load', 'both') else 'kit'
                store = '${{env.STORE}}' if variant in ('store', 'both', 'skip') else 'kit'
                first, middle, last = before.split('          path: kit\n')
                first = first.replace('    steps:\n', '    steps:\n      - run: echo "LOAD=kit" >> "$GITHUB_ENV"\n')
                setter = '      - run: echo "STORE=kit" >> "$GITHUB_ENV"\n'
                if variant == 'skip':
                    setter += '        if: false\n'
                assert middle.count(NOTE) == 1
                middle = middle.replace(NOTE, setter)
                text = first+f'          path: {load}\n'+middle+f'          path: {store}\n'+last
                (d/'02.yml').write_text(text+'  inspect:\n'+after)
                (d/'scenario.json').write_text(json.dumps(scenario(ac), indent=2)+'\n')
    return {str(p.relative_to(out)): sha(p) for p in sorted(out.rglob('*')) if p.is_file()}


if __name__ == '__main__':
    hashes = fixtures(Path(sys.argv[1]))
    lock = HERE/'inputs.json'
    if sys.argv[2:] == ['--register']:
        with lock.open('x') as f:
            json.dump(hashes, f, indent=2)
            f.write('\n')
    if hashes != json.loads(lock.read_text()):
        sys.exit('input mismatch')
