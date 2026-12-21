"""Closed v144 archive only. Freeze object labels without invoking the Rust binary."""

import csv
import hashlib
import json
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

V = Path(__file__).resolve().parents[1]


def check(value, label):
    if not value:
        raise ValueError(label)


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def record(path, data):
    with path.open("x") as f:
        json.dump(data, f, sort_keys=True, indent=2)
        f.write("\n")


def corpus(z):
    pin = json.loads((V / "v144/summary.json").read_text())["zip_sha256"]
    check(sha(z.read_bytes()) == pin, "only the frozen synthetic ZIP is supported")
    with zipfile.ZipFile(z) as archive:
        index = json.loads(archive.read("manifest.json"))
        check(len(index) + 1 == len(archive.namelist()), "archive size")
        blobs = {k: archive.read(k) for k in index}
    check({k: sha(v) for k, v in blobs.items()} == index, "input hash")
    rows = list(
        csv.DictReader(blobs["observations.csv"].decode("utf-8-sig").splitlines())
    )
    scenarios = {}
    for r in rows:
        raw = tuple(blobs[r[n]] for n in ["source", "reader", "settings"])
        options = json.loads(r["options"])
        flags = tuple(
            x
            for x in ("--assume-upload-input", "--require-artifact-selection")
            if x in options
        )
        entry = (raw, flags, r["media"], r["generator"])
        check(
            scenarios.setdefault(r["scenario"], entry) == entry, "conflicting setting"
        )
    check(
        len(rows) == 6688
        and len(scenarios) == len({x[0] for x in scenarios.values()}) == 4960,
        "units",
    )
    return scenarios


def target_ids(producer, reader):
    """Candidate declarations in the v144 grammar, before run-time step guards."""
    from reference import key, load_yaml

    def operations(blob):
        return [
            s
            for job in load_yaml(blob)["jobs"].values()
            for s in job["steps"]
            if "uses" in s
        ]

    sources = list(map(key, operations(producer)))
    targets = set()
    for step in operations(reader):
        spec = step["with"]
        check(
            not {"restore-keys", "pattern", "artifact-ids"} & spec.keys(),
            "not a single selector",
        )
        requested = key(step)
        for i, source in enumerate(sources):
            if source == requested:
                targets.add(i)
            elif source[0] == requested[0] == "cache":
                check(not source[1].startswith(requested[1]), "unsupported prefix")
    check(targets, "unexpressed: no object candidate")
    return targets


def expected(raw):
    # transfer checks file bytes in an isolated temporary directory. It only recognizes
    # commands from the fixed list in v119, never arbitrary input.
    from reference import transfer

    selected = target_ids(raw[0], raw[1])
    outcomes = []
    for drop in (False, True) if b"overwrite: true" in raw[0] else (False,):
        fork, saved, received, _ = transfer(*raw, drop)
        ids = {n for n, members in saved if members and n in selected}
        check(all(r[0] in ids for r in received), "restored without saving")
        outcomes.append(
            [
                fork,
                fork and bool(ids),
                fork and bool(received),
                fork and any(r[-1] for r in received),
            ]
        )
    return "".join("1" if any(x) else "0" for x in zip(*outcomes, strict=True))


REFERENCE = "51e4f883d99b3d6a00f65d1bd058cf37a1fe7f2a17630f98078434b8363f4913"


def freeze(z, d):
    sys.path.insert(0, str(V / "v119"))
    scenarios = corpus(z)
    from tempfile import TemporaryDirectory

    from reference import generate

    # Check all-success fixture primitives before any label can be released.
    with TemporaryDirectory() as workspace:
        t = Path(workspace)
        ok = generate(
            t,
            "make -f /dev/null --eval='example:;mkdir -p container; echo amber > container/sample.txt' example",
        )
        check(
            ok and (t / "container/sample.txt").read_bytes() == b"amber\n",
            "GNU Make --eval required (tested on 4.3)",
        )
    rows = {}
    for key, (raw, flags, medium, generator) in sorted(scenarios.items()):
        rows[key] = {
            "hashes": list(map(sha, raw)),
            "flags": list(flags),
            "media": medium,
            "generator": generator,
            "expected": expected(raw),
            "ctl": False,
        }
    negative = defaultdict(list)
    for key, r in rows.items():
        if r["expected"][2] == "1":
            r["ctl"] = True
        else:
            negative[(r["expected"], r["media"], r["generator"])].append(key)
    for group in negative.values():
        for k in sorted(group, key=lambda k: sha(k.encode()))[:2]:
            rows[k]["ctl"] = True
    check(
        sha((json.dumps(rows, sort_keys=True, indent=2) + "\n").encode()) == REFERENCE,
        "reference drift",
    )
    record(d, rows)
    print(
        sha(d.read_bytes()),
        Counter(r["expected"] for r in rows.values()),
        sum(r["ctl"] for r in rows.values()),
    )


if __name__ == "__main__":
    freeze(*map(Path, sys.argv[1:]))
