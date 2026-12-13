"""Generate inert research fixtures in an empty directory, never under .github in this repo."""
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
UPLOAD = 'actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9'
DOWNLOAD = 'actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333'
CACHE = '55cc8345863c7cc4c66a329aec7e433d2d1c52a9'
VALUE = 'marigold-724\n'
FIRST = f"""name: Samples
'on': pull_request
jobs:
  collect:
    runs-on: ubuntu-latest
    steps:
      - run: echo "marigold-724" > petal.txt
      - uses: {UPLOAD}
        with:
          name: herbarium
          path: petal.txt
"""
AC = f"""name: Shelve
'on':
  workflow_run:
    workflows: [Samples]
    types: [completed]
cache-mode: write
jobs:
  arrange:
    permissions:
      actions: read
    runs-on: ubuntu-latest
    steps:
      - uses: {DOWNLOAD}
        with:
          name: herbarium
          path: tray
          run-id: ${{{{ github.event.workflow_run.id }}}}
          github-token: ${{{{ secrets.GITHUB_TOKEN }}}}
"""
CA = f"""name: Shelve
'on': push
jobs:
  arrange:
    permissions:
      actions: read
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/restore@{CACHE}
        with:
          path: tray
          key: autumn-724
"""
COMMON = """  exhibit:
    needs: arrange
    runs-on: ubuntu-latest
    permissions:
      contents: {right}
    steps:
"""


def files(kind, mode):
    ac = kind == 'ac'
    result = {}
    if ac:
        result['collect.yml'] = FIRST
    target = 'caption.txt' if mode == 'sibling' else 'tray/petal.txt'
    workflow = AC if ac else CA
    workflow += f'      - run: echo "marigold-724" > {target}\n'
    if mode not in ['rebuild', 'sibling']:
        workflow += '        if: false\n'
    store = 'actions/cache/save@' + CACHE if ac else UPLOAD
    workflow += f'      - uses: {store}\n'
    if mode == 'disabled':
        workflow += '        if: false\n'
    workflow += '        with:\n'
    workflow += ('          key: winter-724\n          path: tray\n' if ac else
                 '          name: winter-724\n          path: tray/petal.txt\n')
    workflow += COMMON.format(right='read' if mode == 'readonly' else 'write')
    fetch = 'actions/cache/restore@' + CACHE if ac else DOWNLOAD
    selector = 'key' if ac else 'name'
    label = 'spring-406' if mode == 'divert' else 'winter-724'
    dest = 'tray' if ac else 'gallery'
    workflow += f"""      - uses: {fetch}
        with:
          {selector}: {label}
          path: {dest}
      - run: cat {dest}/petal.txt
"""
    if mode == 'unread':
        workflow += '        if: false\n'
    result['shelve.yml'] = workflow
    return result


def scenario(kind):
    def run(n, event):
        return dict(run=f'run{n}', event=event, default_branch='main', base_branch='main',
                    workflow_present=True, runner_os='Linux', fork=event == 'pull_request')
    pr = dict(run(0, 'pull_request'), activity='opened', head_branch='botany')
    result = dict(operation_outcome=True, repository_visibility='public',
                  repository_default_write=False, send_write_tokens=False,
                  cache_inventory_complete=True)
    if kind == 'ac':
        result['runs'] = [pr, run(1, 'workflow_run')]
    else:
        result['runs'] = [run(0, 'push')]
        result['cache_inventory'] = [
            dict(id='specimen', key='autumn-724', scope={'branch': 'main'}, version='sealed',
                 path='/workspace/tray', created_order=1, untrusted=True,
                 members=[dict(relative_path='petal.txt', contents=[VALUE])])]
    return result


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def expectations():
    return json.loads((HERE / 'expected.json').read_text())


def generate(out):
    out.mkdir()
    for case in expectations():
        kind, mode = case.split('-')
        folder = out / case / '.github/workflows'
        folder.mkdir(parents=True)
        for name, text in files(kind, mode).items():
            (folder / name).write_text(text)
        (out / case / 'scenario.json').write_text(json.dumps(scenario(kind), indent=2) + '\n')
    return {str(p.relative_to(out)): sha(p) for p in sorted(out.rglob('*')) if p.is_file()}


if __name__ == '__main__':
    digests = generate(Path(sys.argv[1]))
    lock = HERE / 'inputs.json'
    if len(sys.argv) == 3 and sys.argv[2] == '--register':
        with lock.open('x') as fp:
            json.dump(digests, fp, indent=2)
            fp.write('\n')
    if digests != json.loads(lock.read_text()):
        raise SystemExit('changed fixtures')
    print(len(digests), 'input hashes verified')
