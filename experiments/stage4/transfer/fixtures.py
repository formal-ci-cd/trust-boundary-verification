"""Two inert synthetic workflows per topology at most. No shell execution."""
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
UPLOAD = 'actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9'
DOWNLOAD = 'actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333'
CACHE = '55cc8345863c7cc4c66a329aec7e433d2d1c52a9'
VALUES = {'a': 'orchid-63', 'b': 'willow-92'}
MODES = ('plain', 'skip', 'same-a', 'same-b', 'copy-a', 'copy-b', 'late', 'reader', 'both', 'readonly')
FIRST = f"""name: Pair
'on': pull_request
jobs:
  prepare:
    runs-on: ubuntu-latest
    steps:
      - run: mkdir -p bundle/a && echo "{VALUES['a']}" > bundle/a/index.txt
      - run: mkdir -p bundle/b && echo "{VALUES['b']}" > bundle/b/index.txt
      - uses: {UPLOAD}
        with:
          name: twins
          path: bundle
"""
AC = """name: Forward
'on':
  workflow_run:
    workflows: [Pair]
    types: [completed]
cache-mode: write
"""
CA = """name: Forward
'on': push
"""
BRIDGE = """jobs:
  forward:
    runs-on: ubuntu-latest
    permissions:
      actions: read
    steps:
"""
NOTE = '      - run: echo "log" > note.txt\n'


def write(root, side, value):
    return f'      - run: echo "{VALUES[value]}" > {root}/{side}/index.txt\n'


def workflow(ac, mode):
    text = (AC if ac else CA) + BRIDGE
    if ac:
        text += f"""      - uses: {DOWNLOAD}
        with:
          name: twins
          path: kit
          run-id: ${{{{ github.event.workflow_run.id }}}}
          github-token: ${{{{ secrets.GITHUB_TOKEN }}}}
"""
    else:
        text += f"""      - uses: actions/cache/restore@{CACHE}
        with:
          key: twins
          path: kit
"""
    if mode.startswith(('same-', 'copy-')):
        side = mode[-1]
        text += write('kit', side, side if mode.startswith('same') else ('b' if side == 'a' else 'a'))
    elif mode == 'both':
        text += write('kit', 'a', 'a')
    elif mode == 'skip':
        text += write('kit', 'a', 'b') + '        if: false\n'
    else:
        text += NOTE
    save = 'actions/cache/save@' + CACHE if ac else UPLOAD
    load = 'actions/cache/restore@' + CACHE if ac else DOWNLOAD
    field = 'key' if ac else 'name'
    dest = 'kit' if ac else 'shelf'
    text += f"""      - uses: {save}
        with:
          {field}: second-pair
          path: kit
"""
    text += write('kit', 'a', 'b') if mode == 'late' else NOTE
    text += f"""  inspect:
    needs: forward
    runs-on: ubuntu-latest
    permissions:
      contents: {'read' if mode == 'readonly' else 'write'}
    steps:
      - uses: {load}
        with:
          {field}: second-pair
          path: {dest}
"""
    text += write(dest, 'b', 'b') if mode in ('reader', 'both') else NOTE
    return text + ''.join(f'      - run: cat {dest}/{s}/index.txt\n' for s in 'ab')


def scenario(ac):
    def run(i, event):
        return dict(run=f'run{i}', event=event, default_branch='main', base_branch='main',
                    workflow_present=True, runner_os='Linux', fork=event == 'pull_request')
    spec = dict(operation_outcome=True, repository_visibility='public',
                repository_default_write=False, send_write_tokens=False, cache_inventory_complete=True)
    if ac:
        spec['runs'] = [dict(run(0, 'pull_request'), activity='opened', head_branch='orchard'),
                        run(1, 'workflow_run')]
    else:
        spec['runs'] = [run(0, 'push')]
        spec['cache_inventory'] = [
            dict(id='pair', key='twins', scope={'branch': 'main'}, version='packed',
                 path='/workspace/kit', created_order=1, untrusted=True,
                 members=[dict(relative_path=s + '/index.txt', contents=[v + '\n'])
                          for s, v in VALUES.items()])]
    return spec


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def generate(out):
    out.mkdir()
    for kind in ('ac', 'ca'):
        ac = kind == 'ac'
        for mode in MODES:
            d = out / f'{kind}-{mode}'
            w = d / '.github/workflows'
            w.mkdir(parents=True)
            if ac:
                (w / '01-pair.yml').write_text(FIRST)
            (w / '02-forward.yml').write_text(workflow(ac, mode))
            (d / 'scenario.json').write_text(json.dumps(scenario(ac), indent=2) + '\n')
    return {str(f.relative_to(out)): sha(f) for f in sorted(out.rglob('*')) if f.is_file()}


if __name__ == '__main__':
    digests = generate(Path(sys.argv[1]))
    lock = HERE / 'inputs.json'
    if sys.argv[2:] == ['--register']:
        with lock.open('x') as fp:
            json.dump(digests, fp, indent=2)
            fp.write('\n')
    if digests != json.loads(lock.read_text()):
        sys.exit('input mismatch')
    print(len(digests), 'files verified')
