"""Recover original coordinates from the public archive; retain no author metadata."""

import csv, gzip, hashlib, json, re, sys
from pathlib import Path

META = "ba94d4b960d38d380fb1e3149c0859ed17d4fc0512ed7950521db24090cb34cf"
OLD = "2f1165ba5f96a8b95be0f16df8cfe66f9c7ff6f2cb92b5f52bf1aaf761b3dce1"
PIN = {
    "dev": (
        "provenance-study-v1/selection.json",
        "ab36cd700d31fd712bdd8ee0fc0f8b6069d313af731cde42ee0b6005e265cc9f",
    ),
    "confirm": (
        "provenance-v6/holdout/selection.json",
        "bc3fca911042c041f3ba9a4512d1a415169ab0c5a3c1620478253f327345a684",
    ),
}


def check(t, k):
    if not t:
        raise ValueError(k)


def read(p):
    return json.loads(p.read_bytes())


def write(p, v):
    with p.open("x") as f:
        json.dump(v, f, ensure_ascii=False, sort_keys=True, indent=2)
        f.write("\n")


def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def hashdata(b):
    return hashlib.sha256(b).hexdigest()


def rank(s):
    return hashdata(("tbv-structure-v1\n" + s.lower()).encode())


def build(history, outputs, baseline, d):
    check(
        digest(history) == META and digest(baseline / "base/records.json") == OLD,
        "source digest",
    )
    ids = {}
    for name, (locator, pin) in PIN.items():
        file = outputs / locator
        check(digest(file) == pin, "selection")
        sample = read(file)
        check(
            sample["metadata_sha256"] == META and len(sample["sample"]) == 500,
            "original",
        )
        for i, r in enumerate(sample["sample"]):
            ids[r["rank"]] = (f"{name}-{i:03}", r["sha256"])
    check(len(ids) == 1000, "unique ranks")
    best = {}
    with gzip.open(history, "rt", newline="") as f:
        rows = csv.DictReader(f)
        prev = None
        for r in rows:
            repo = r["repository"].lower()
            if prev != repo:
                prev = repo
                selected = ids.get(rank(repo))
            if not selected or r["git_change_type"] == "D":
                continue
            path = r["file_path"]
            rev = r["commit_hash"]
            h = r["file_hash"]
            tm = r["committed_date"]
            if not (
                re.fullmatch(r"[a-z0-9_.-]+/[a-z0-9_.-]+", repo)
                and re.fullmatch(r"\.github/workflows/[^/]+\.(?i:ya?ml)", path)
                and re.fullmatch("[a-f0-9]{64}", h)
                and re.fullmatch("[a-f0-9]{40}", rev)
                and tm.isdigit()
            ):
                continue
            key = selected[0]
            best[key] = max(best.get(key, ()), (int(tm), rev, path, h, repo))
    check(len(best) == 1000, "selection coverage")
    out = {}
    original = read(baseline / "base/records.json")
    check(len(original) == len(best), "baseline")
    for r in original:
        k = r["key"]
        date, commit, path, h, repo = best[k]
        check(
            ids[rank(repo)] == (k, h)
            and h == r["source"] == digest(baseline / "base" / k / "input.yml"),
            "identity " + k,
        )
        check("\\" not in path and len(Path(path).parts) == 3, "path")
        out[k] = dict(repo=repo, commit=commit, path=path, sha=h, date=date)
    check(len(out) == 1000, "unique")
    write(d, out)
    print(
        "matched roots",
        len(out),
        "unique contents",
        len({o["sha"] for o in out.values()}),
    )


if __name__ == "__main__":
    build(*map(Path, sys.argv[1:]))
