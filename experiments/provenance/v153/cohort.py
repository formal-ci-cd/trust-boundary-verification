"""Sample sibling definitions only at the same revision. Never infer ancestry by date."""

import csv
import gzip
import json
import re
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V))
from sample import digest, extract_by_hash


def collect(root, archive, out):
    if (
        digest(root)
        != json.loads((V / "v71/lock.json").read_text())["entries"]["roots.json"]
    ):
        raise ValueError("roots")
    meta = archive / "workflows.csv.gz"
    if (
        digest(meta)
        != "ba94d4b960d38d380fb1e3149c0859ed17d4fc0512ed7950521db24090cb34cf"
    ):
        raise ValueError("revision history")
    roots = json.loads(root.read_text())
    selected = {(r["repo"], r["commit"]): k for k, r in roots.items()}
    if len(selected) != 1000:
        raise ValueError("coordinates")
    files = {k: {} for k in roots}
    with gzip.open(meta, "rt", newline="") as stream:
        rows = csv.reader(stream)
        fields = next(rows)
        repo, rev, path, sha, change = [
            fields.index(f)
            for f in (
                "repository",
                "commit_hash",
                "file_path",
                "file_hash",
                "git_change_type",
            )
        ]
        for r in rows:
            k = selected.get((r[repo].lower(), r[rev]))
            if not k or r[change] == "D":
                continue
            if not re.fullmatch(r"\.github/workflows/[^/]+\.(?i:ya?ml)", r[path]):
                continue
            if not re.fullmatch("[a-f0-9]{64}", r[sha]):
                continue
            if files[k].setdefault(r[path], r[sha]) != r[sha]:
                raise ValueError("ambiguous file")
    if not all(files[k][r["path"]] == r["sha"] for k, r in roots.items()):
        raise ValueError("root mismatch")
    needed = {h for bundle in files.values() for h in bundle.values()}
    out.mkdir()
    extract_by_hash(archive / "workflows.tar.gz", needed, out / "files")
    if needed:
        raise ValueError("missing bytes")
    (out / "bundles.json").write_text(json.dumps(files, sort_keys=True, indent=2))
    print(
        len(files),
        sum(map(len, files.values())),
        sum(len(b) > 1 for b in files.values()),
    )


if __name__ == "__main__":
    collect(*map(Path, sys.argv[1:]))
