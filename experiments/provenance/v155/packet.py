"""Check frozen source bytes and prepare blinded worksheets. No solver or scanner."""

import csv
import json
import sys
from collections import Counter
from pathlib import Path

from reference155 import V, check, record, sha

PINS = {
    "snapshot": "6015fa94af2196abcf09aaf9110f313596e88a51f0b96612bec040b06dfeaab2",
    "siblings": "65f28b911a16d11c70e06c17f68c8fa58683d12c621d79f5c94badb0cbb29dd0",
}
COLUMNS = [
    "item",
    "unit_hash",
    "reviewer",
    "prior_knowledge",
    "setting_evidence",
    "save_evidence",
    "receipt_evidence",
    "same_object_evidence",
    "blocker_evidence",
    "label",
    "note",
]


def stable(obj):
    return sha(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode())


def locked(p, h):
    blob = p.read_bytes()
    check(sha(blob) == h, p.name)
    return blob


def freeze(outputs, dest):
    prev = outputs / "provenance-v153"
    snapshots = locked(
        outputs / "public-policy-2026-12-03/sample-dataset/snapshots.jsonl",
        "a3a1aed333d624d9988dabcb9f7f42ca1917ab8a287619715dc6f8634bad02cb",
    )
    stores = list(map(json.loads, snapshots.splitlines()))
    bundles = json.loads(
        locked(
            prev / "bundles/bundles.json",
            "d9436cf67578d874cc406518f7e3b99733bb308d5cf5979406a4f77f200a6f41",
        )
    )
    root_pin = json.loads((V / "v71/lock.json").read_text())["entries"]["roots.json"]
    roots = json.loads(locked(outputs / "provenance-v71/dataset/roots.json", root_pin))
    check(len(roots) == len(bundles) == 1000 and len(stores) == 100, "sources")
    units = {}
    names = set()
    revisions = set()
    all_files = set()
    contents = set()
    direct = Counter()
    checks = Counter()
    for group, pin in PINS.items():
        folder = prev / "paired" / group
        rows = json.loads(locked(folder / "index.json", pin))
        for i, r in enumerate(rows):
            k = r["bundle"]
            if group == "siblings":
                repo = roots[k]["repo"]
                rev = roots[k]["commit"]
                files = {Path(p).name: h for p, h in bundles[k].items()}
                check(len(files) == len(bundles[k]), "ambiguous basename")
            else:
                s = stores[int(k)]
                repo, rev, files = s["repository"], s["commit"], s["workflow_sha256"]
            repo = repo.lower()
            names.add(repo)
            revisions.add((repo, rev))
            base = folder / str(i)
            paths = {p.name: p for p in base.iterdir() if p.suffix in (".yaml", ".yml")}
            check(paths.keys() == files.keys(), "sibling inventory")
            for name, path in paths.items():
                check(path.is_file() and not path.is_symlink(), "regular file")
                locked(path, files[name])
                all_files.add((repo, rev, name))
                contents.add(files[name])
            ordered = []
            for h in (r["source"], r["reader"]):
                [filename] = [n for n, digest in files.items() if h == digest]
                ordered.append(filename)
            check(ordered[0] != ordered[1], "two inputs")
            # Root files and auxiliary files share the same revision. No permission or
            # workflow-present assumption can be inferred from this input fingerprint.
            unit = {
                "repository": repo,
                "revision": rev,
                "ordered": ordered,
                "files": files,
            }
            uid = stable(unit)
            check(uid not in units, "duplicate unit")
            units[uid] = {**unit, "group": group, "index": i}
            checks[group] += 1
            if r["pull_request"] and (r["artifact"] or r["cache"]):
                direct[group] += 1
    check(len(units) == 23 and sum(direct.values()) == 3, "denominator")
    dest.mkdir()
    rows = {
        f"U{i:02d}": {"unit_hash": u, **units[u]}
        for i, u in enumerate(sorted(units), 1)
    }
    record(dest / "private-index.json", rows)
    # Include only plain text copies, no scanner or model outputs. Keep all source files local.
    for item, row in rows.items():
        source = prev / "paired" / row["group"] / str(row["index"])
        target = dest / "inputs" / item
        target.mkdir(parents=True)
        for name, h in row["files"].items():
            check(Path(name).name == name and name.endswith((".yml", ".yaml")), "name")
            with (target / (name + ".txt")).open("xb") as out:
                out.write(locked(source / name, h))
        record(
            target / "order.json",
            {"ordered": row["ordered"], "unit_hash": row["unit_hash"]},
        )
    # Templates do not contain model outcomes or case identities.
    for reviewer in ("A", "B"):
        with (dest / f"blank-{reviewer}.csv").open("x", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNS)
            w.writeheader()
            for item, r in rows.items():
                w.writerow({"item": item, "unit_hash": r["unit_hash"]})
    out = {
        "units": checks,
        "direct": direct,
        "projects": len(names),
        "revisions": len(revisions),
        "files": len(all_files),
        "contents": len(contents),
        "ordering": stable(sorted(units)),
        "reviewed": 0,
        "workflows_executed": 0,
    }
    record(dest / "packet.json", out)
    print(out)


if __name__ == "__main__":
    freeze(*map(Path, sys.argv[1:]))
