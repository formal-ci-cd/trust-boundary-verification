"""Inert relay controls. Only write files, never dispatch a workflow."""
from itertools import product
from pathlib import Path
import json
import shutil
import sys
from levels import make, save, sha, MEDIA, RIGHTS, VALUES

TRANSFORMS = ('direct','copy','variable','skip','replace','recreate','control')
OPERATIONS = ('constant','branch','argument')
# Independent of model variable names and emitted predicates.
def oracle(mode, operation, value, permission):
    forwarded = mode not in ('replace','recreate')
    read = value if forwarded else 'amber'
    called = operation!='branch' or read=='amber'
    argument = (read if operation=='argument' else 'fixed') if called else None
    return dict(forwarded=forwarded, read=read, called=called, argument=argument,
                permitted=called and permission=='write',
                use=permission=='write' and forwarded)

def create(folder, medium, mode, operation, value, permission):
    make(folder,medium,'idle','read',value)
    reader = folder/('1.yml' if medium=='artifact' else '0.yml')
    source = 'checked/entry.txt' if medium=='artifact' else 'library/a'
    header = reader.read_text().split('      - run: echo "ready"')[0]
    target = source if mode in ('direct','skip','replace','recreate') else 'out.txt'
    ops = {
        'direct':'echo "ready"',
        'copy':'cp '+source+' out.txt',
        'variable':f'v=$(cat {source})\necho "$v" > out.txt',
        'skip':f'if [ "blue" = "amber" ]; then\n  echo "amber" > {source}\nfi',
        'replace':f'echo "amber" > {source}',
        'recreate':f'rm -f {source}\necho "amber" > {source}',
        'control':f'v=$(cat {source})\nif [ "$v" = "amber" ]; then\n  echo "amber" > out.txt\nelse\n  echo "blue" > out.txt\nfi'}
    action = {'constant':'echo "fixed" > operation.txt',
              'branch':'if [ "$v" = "amber" ]; then\n  echo "fixed" > operation.txt\nfi',
              'argument':'echo "$v" > operation.txt'}[operation]
    def run(body):
        return '      - run: |\n'+''.join('          '+line+'\n' for line in body.splitlines())
    reader.write_text(header+run(ops[mode])+f'''      - uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9
        with:
          name: relay
          path: {target}
  inspect:
    needs: open
    runs-on: ubuntu-latest
    permissions:
      contents: {permission}
    steps:
      - uses: actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333
        with:
          name: relay
          path: final
'''+run('v=$(cat final/'+Path(target).name+')\n'+action))
    return oracle(mode,operation,value,permission)

def prepare(out):
    out.mkdir()
    (out/'cases').mkdir()
    tools=out/'tools'
    for name in ('codeql','zizmor','inputs'):
        (tools/name).mkdir(parents=True)
    rows,static={},{}
    for params in product(MEDIA,TRANSFORMS,OPERATIONS,VALUES,RIGHTS):
        medium, mode, operation, value, permission=params
        name='-'.join(params)
        d=out/'cases'/name
        answer=create(d,*params)
        row=dict(params=params,expected=answer,inputs={p.name:sha(p) for p in sorted(d.iterdir())})
        # Exact comparisons on direct and same-value overwrite for each operation.
        if mode in ('direct','replace') and permission=='write':
            files=sorted(d.glob('*.yml'))
            key=tuple((p.name,sha(p)) for p in files)
            if key not in static:
                static[key]=name
                dest=tools/'inputs'/name/'.github/workflows'
                dest.mkdir(parents=True)
                for f in files:
                    shutil.copyfile(f,dest/f.name)
            row['static']=static[key]
        rows[name]=row
    save(out/'expectations.json',rows)
    print(len(rows),len(static),sha(out/'expectations.json'))

if __name__=='__main__':
    prepare(Path(sys.argv[1]))
