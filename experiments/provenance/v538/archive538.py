"""Structural sample from an existing archived corpus. No network or job execution."""

import csv
import gzip
import hashlib
import json
import re
import sys
import tarfile
from collections import Counter
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V), str(V / "v153")]
import pairs
from pairs import check
from sample import ARCHIVE, digest, extract_by_hash

O = V.parents[1] / "outputs"
A = O / "provenance-study-v1/archive"
META = "ba94d4b960d38d380fb1e3149c0859ed17d4fc0512ed7950521db24090cb34cf"


def save(p, data):
    with p.open("x") as f:
        json.dump(data, f, sort_keys=True, indent=2)
        f.write("\n")


def receivers(w):
    w.mkdir(mode=0o700)
    p = A / "workflows.tar.gz"
    check(digest(p, "md5") == ARCHIVE, "archive")
    match = set()
    stat = Counter()
    with (
        gzip.open(p) as stream,
        tarfile.open(fileobj=stream, mode="r|", bufsize=1024 * 1024) as t,
    ):
        while (e := t.next()) is not None:
            t.members.clear()
            if not e.isfile():
                continue
            stat["files"] += 1
            key = e.name.removeprefix("workflows/")
            if e.size > 16 * 1024 * 1024 or not re.fullmatch("[0-9a-f]{64}", key):
                stat["excluded"] += 1
                continue
            raw = t.extractfile(e).read()
            if b"workflow_run" in raw and b"actions/download-artifact@" in raw.lower():
                check(hashlib.sha256(raw).hexdigest() == key, "bytes")
                match.add(key)
    stat["prefilter_hashes"] = len(match)
    save(w / "hashes.json", sorted(match))
    save(w / "stage1.json", stat)
    print(stat, flush=True)


def rows():
    with gzip.open(A / "workflows.csv.gz", "rt", newline="") as f:
        reader = csv.reader(f)
        fields = next(reader)
        a, b, c, d, e = [
            fields.index(n)
            for n in (
                "repository",
                "commit_hash",
                "file_path",
                "file_hash",
                "git_change_type",
            )
        ]
        for r in reader:
            if r[e] == "D" or not re.fullmatch(
                r"\.github/workflows/[^/]+\.(?i:ya?ml)", r[c]
            ):
                continue
            if not re.fullmatch("[a-f0-9]{40}", r[b]) or not re.fullmatch(
                "[a-f0-9]{64}", r[d]
            ):
                continue
            yield (r[a].lower(), r[b]), r[c], r[d]


def cohort(w):
    check(digest(A / "workflows.csv.gz") == META, "metadata")
    excluded = {
        v["repo"].lower()
        for v in pairs.read(O / "provenance-v71/dataset/roots.json").values()
    }
    excluded.update(
        json.loads(v)["repository"].lower()
        for v in (O / "public-policy-2026-12-03/sample-dataset/snapshots.jsonl")
        .read_text()
        .splitlines()
    )
    check(len(excluded) == 1099, "previous sample")
    keys = set(pairs.read(w / "hashes.json"))
    hits = {k for k, p, h in rows() if h in keys}
    stat = Counter(revisions=len(hits))
    data = {k: {} for k in hits if k[0] not in excluded}
    stat["nonoverlapping"] = len(data)
    conflict = set()
    for k, p, h in rows():
        if k in data and data[k].setdefault(p, h) != h:
            conflict.add(k)
    keep = {k: v for k, v in data.items() if k not in conflict and 1 <= len(v) <= 40}
    stat.update(
        eligible_bundles=len(keep),
        conflict=len(conflict),
        single=sum(len(v) == 1 for v in keep.values()),
    )
    hashes = {h for v in keep.values() for h in v.values()}
    stat["texts"] = len(hashes)
    save(w / "bundles.json", [[list(k), v] for k, v in sorted(keep.items())])
    save(w / "stage2.json", stat)
    print(stat, flush=True)
    extract_by_hash(A / "workflows.tar.gz", hashes, w / "files")
    check(not hashes, "missing input")


if __name__ == "__main__":
    root = Path(sys.argv[1])
    receivers(root)
    cohort(root)
