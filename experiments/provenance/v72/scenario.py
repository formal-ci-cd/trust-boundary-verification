"""Optional, offline by default. Generate conditional output rows from pinned JSON only."""

import argparse, json, re
from pathlib import Path
from collections import Counter
import yaml
from run import check, read, write, digest, HERE
from sources import Store

BLOBS = {
    "21d6785c521bb98576b662b84f5556aec6fa1a357070e38fdad1e148b536d12a",
    "c72265bff739faa65ca02fe5909ba9f90a8c2f654aa1ce1a53a5001a2cde3c11",
}


def pair(data):
    # Conditional values only. No claim about event selection or exact jq serialization.
    check(
        isinstance(data, list)
        and data
        and all(
            isinstance(v, dict) and all(type(x) == str for x in v.values())
            for v in data
        ),
        "array shape",
    )
    first = {}
    for v in data:
        first.setdefault((v["os_download_name"], v["python-version"]), v)
    return {
        k: json.dumps(a, separators=(",", ":"), ensure_ascii=False)
        for k, a in [
            ("test_matrix", data),
            ("build_matrix", [first[k] for k in sorted(first)]),
        ]
    }


def main(a):
    store = Store(a.cache, offline=not a.fetch)
    locked = read(HERE.parent / "v71/lock.json")["entries"]
    for p in ["resolved.json", "cases.json"]:
        check(digest(a.dataset / p) == locked[p], p)
    graph = read(a.dataset / "resolved.json")
    records = read(a.dataset / "cases.json")
    result = {}
    counts = Counter()
    for k, c in graph.items():
        if records[k]["snapshot"].get("error") != "matrix":
            continue
        n = c["nodes"][0]
        p = a.dataset / "blobs" / n["sha"]
        check(digest(p) == n["sha"], "source")
        workflow = yaml.load(p.read_bytes(), Loader=yaml.CBaseLoader)
        for job, j in workflow["jobs"].items():
            for s in j.get("steps", []):
                text = s.get("run", "")
                names = re.findall(r"jq -c \. < \./([\w./-]+\.json)\)", text)
                if not names:
                    continue
                files = [store.file(n["repo"], n["commit"], path) for path in names]
                counts.update(q["status"] for q in files)
                if not all(q["status"] == "ok" for q in files):
                    continue
                check(
                    len(files) == 2
                    and {q["sha"] for q in files} == BLOBS
                    and 'group_by(.os_download_name, .["python-version"])' in text
                    and k not in result,
                    "scenario inputs",
                )
                result[k] = dict(
                    workflow_sha256=n["sha"],
                    job=job,
                    step=s["id"],
                    rows=[pair(read(store.root / "blobs" / q["sha"])) for q in files],
                )
    check(
        len(result) == 1 and counts == {"http-404": 6, "ok": 2},
        "scenario sample changed",
    )
    write(a.out, result)
    print(dict(counts), len(result), digest(a.out))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ["dataset", "cache", "out"]:
        p.add_argument(k, type=Path)
    p.add_argument("--fetch", action="store_true")
    main(p.parse_args())
