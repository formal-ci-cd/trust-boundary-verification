"""Recheck the subset of official Action contracts shared across revisions, offline.

Place each reviewed GitHub actions/<repo> archive under <root>/<repo>/<revision>/.
Compare entry point sources and metadata. This does not equate dist files or services.
"""

import hashlib
import json
import re
import sys
from pathlib import Path

CAT = Path("assets/official-compatibility.json")


def sha(x):
    return hashlib.sha256(x).hexdigest()


def read(p):
    return json.loads(p.read_text())


def check(root, group):
    name, ref = group["reference"].split("@")
    repo, *sub = name.split("/")[1:]
    rev = group["revision"]
    basis = group["basis"]
    assert re.fullmatch("[0-9a-f]{40}", rev) and basis.split("@")[0] == name
    assert ref == rev or re.fullmatch(r"v[0-9.]+", ref)

    def sources(h):
        folder = root / repo / h
        meta = folder.joinpath(*sub, "action.yml").read_bytes()
        src = {
            str(f.relative_to(folder)): sha(f.read_bytes())
            for f in sorted((folder / "src").rglob("*.ts"))
        }
        assert src
        deps = read(folder / "package.json")["dependencies"]
        return meta, sha(json.dumps(src, sort_keys=True).encode()), deps

    b = prior[basis]["revision"]
    if repo.startswith("setup-"):
        assert b == rev
    current, files, dep = sources(rev)
    old, src, olddep = sources(b)

    def norm(raw):
        return re.sub(rb"(?m)^( *using: *['\"]?)node[0-9]+", rb"\1node", raw)

    assert files == src and norm(old) == norm(current), name
    return {
        "add_revision": (name + "@" + rev not in prior and ref != rev),
        "reference": group["reference"],
        "revision": rev,
        "basis": basis,
        "basis_revision": b,
        "metadata_sha256": sha(current),
        "ts_digest": files,
        "dependency_changes": sorted(
            k for k in dep.keys() | olddep.keys() if dep.get(k) != olddep.get(k)
        ),
    }


prior = {}
for f in ["action", "setup-node", "setup-cache"]:
    prior.update(read(Path("assets/" + f + "-references.json"))["references"])
if __name__ == "__main__":
    root = Path(sys.argv[1])
    rows = read(CAT)
    verified = [check(root, row) for row in rows]
    refs = [
        key
        for row in verified
        for key in [row["reference"]]
        + ([row["reference"].split("@")[0] + "@" + row["revision"]] if row["add_revision"] else [])
    ]
    overlap = set(refs) & prior.keys()
    if overlap or len(refs) != len(set(refs)) or verified != rows:
        raise ValueError("catalog mismatch")
    print(len(rows), "contracts,", len(refs) - len(overlap), "additional references verified")
