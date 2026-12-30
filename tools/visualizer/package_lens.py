"""Package the local UI without experiments, uploads, .git, or other project files."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[2]


def package(output, image=None):
    tracked = subprocess.check_output(['git','ls-files','-z','--','src','assets'],cwd=ROOT)
    names = [x.decode() for x in tracked.split(b'\0') if x.endswith((b'.json',b'.rs'))]
    names += ['Cargo.lock','Cargo.toml','LICENSE']
    names += ['examples/validated-transfer/'+f for f in
              ['source.yml','reader.yml','settings.json','sender-only.json','trace.json']]
    names += ['tools/visualizer/'+f for f in ['Dockerfile','Dockerfile.dockerignore',
              'server.py','model.py','scan.py','examples.py']]
    names += ['tools/visualizer/static/'+f for f in
              ['scan.js','scan.html','scan.css','explorer.js','explorer.html','explorer.css',
               'index.html','app.js','rules.js','style.css']]
    paths = {name:name for name in names}
    paths.update({'compose.yaml':'compose.lens.yaml','README.md':'tools/visualizer/README.md',
                  **{'sample/'+f:'examples/validated-transfer/'+f for f in ['source.yml','reader.yml']}})
    output.parent.mkdir(exist_ok=True,parents=True)
    with zipfile.ZipFile(output,'x',compression=zipfile.ZIP_DEFLATED) as z:
        for dest,source in paths.items():
            p=ROOT/source
            if p.is_symlink() or not p.is_file():
                raise ValueError(source)
            z.write(p,'Workflow-Lens/'+dest)
        if image:
            z.write(image,'Workflow-Lens/workflow-lens.tar')
    with zipfile.ZipFile(output) as z:
        if bad:=z.testzip():
            raise ValueError(bad)
    with output.open('rb') as f:
        print(hashlib.file_digest(f,'sha256').hexdigest(),output,output.stat().st_size)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('output',type=Path)
    parser.add_argument('--image',type=Path)
    args=parser.parse_args()
    package(args.output,args.image)
