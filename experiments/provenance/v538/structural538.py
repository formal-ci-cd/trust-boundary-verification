"""Anonymous, offline translation coverage on co-edited definitions. No reachability query."""

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

from archive538 import check, pairs, save


def rank(k):
    return hashlib.sha256(
        json.dumps(k, separators=(",", ":"), ensure_ascii=True).encode()
    ).hexdigest()


def select(w, *, limit=100, coordinates=None):
    files = pairs.read(w / "bundles.json")
    paths = {h: w / "files" / (h + ".yml") for _, d in files for h in d.values()}
    check(all(pairs.sha(p) == h for h, p in paths.items()), "digest")
    metadata = {}
    keys = sorted(paths)
    for i in range(0, len(keys), 250):
        metadata.update(pairs.syntax({h: paths[h] for h in keys[i : i + 250]}))
    check(metadata.keys() == paths.keys(), "syntax")
    stat = Counter(
        total_texts=len(keys), unparsed=sum(v is None for v in metadata.values())
    )
    allpairs = []
    locations = {}
    for (repo, rev), bundle in files:
        doc = {p: metadata[h] for p, h in bundle.items()}
        for a, b, f in pairs.pairs(doc, stat):
            stat["joined"] += 1
            if not f["pull_request"] or not f["artifact"]:
                continue
            stat["direct"] += 1
            if (
                not isinstance(doc[b]["events"], list)
                or len({Path(p).name.casefold() for p in doc}) != len(doc)
                or any(any(ord(c) < 32 for c in p) for p in doc)
            ):
                stat["excluded_path"] += 1
                continue
            if coordinates is not None:
                locations[rank([repo, rev, a, b])] = (repo, rev)
            allpairs.append(
                (rank([repo, rev, a, b]), repo, (bundle[a], bundle[b]), [a, b], bundle)
            )
    seen = set()
    proj = set()
    selected = []
    for marker, repo, identity, names, bundle in sorted(allpairs):
        if repo in proj or identity in seen:
            continue
        proj.add(repo)
        seen.add(identity)
        if len(selected) < limit:
            if coordinates is not None:
                coordinates.append(locations[marker])
            selected.append((names, {p: (paths[h], h) for p, h in bundle.items()}))
    stat.update(
        selected=len(selected),
        distinct_contents=len({r[2] for r in allpairs}),
        projects=len({r[1] for r in allpairs}),
        deduplicated=len(seen),
    )
    return stat, selected


def measure(w, b, out):
    out.mkdir(mode=0o700)
    stat, selected = select(w)
    print(stat, flush=True)
    hist = Counter()
    private = []
    for i, (names, bundle) in enumerate(selected):
        arm = []
        results = []
        for mode, subset in [
            ("pair", {n: bundle[n] for n in names}),
            ("coedit", bundle),
        ]:
            p = out / f"{i:03d}-{mode}"
            r = pairs.compile_pair(b, p, names, subset)
            if r["status"] == "flat":
                check(r["runs"] == 2, "run count")
            results.append(r)
            arm.append(
                r.get("reason", r["status"])
                if r["status"] == "rejected"
                else r["status"]
            )
        private.append(
            {
                "inputs": [bundle[n][1] for n in names],
                "support": {k: v[1] for k, v in bundle.items()},
                "results": results,
            }
        )
        hist["/".join(arm)] += 1
    save(out / "private.json", private)
    stats = {
        "prefilter": pairs.read(w / "stage1.json"),
        "bundles": pairs.read(w / "stage2.json"),
        "join": stat,
        "grid": hist,
        "compiler": pairs.sha(b),
    }
    save(out / "summary.json", stats)
    print(hist)


if __name__ == "__main__":
    src, b, first, second = map(Path, sys.argv[1:])
    for d in (first, second):
        measure(src, b.resolve(), d)
    for f in ("private.json", "summary.json"):
        check((first / f).read_bytes() == (second / f).read_bytes(), "replay")
