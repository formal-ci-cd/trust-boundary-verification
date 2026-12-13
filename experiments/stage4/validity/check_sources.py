"""Optional byte check against local copies. Does not fetch or execute Action code."""
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
catalog = json.loads((HERE.parents[2] / 'assets/action-references.json').read_text())['references']
base = Path(sys.argv[1])
for case, filename in [('artifact', '0.yml'), ('artifact', '1.yml'), ('cache', '0.yml')]:
    workflow = HERE.parent / f'cases/{case}-read-first' / filename
    ref, = [line.split('uses: ')[1] for line in workflow.read_text().splitlines()
            if line.strip().startswith('- uses: ')]
    action, rev = ref.split('@')
    entry = catalog[ref]
    if rev != entry['revision']:
        raise ValueError(ref)
    files = {**entry['sourceFiles'], 'action.yml': entry['metadataSha256']}
    for name, expected in files.items():
        path = base / action / rev / name
        if sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(path)
    print(ref, len(files))
