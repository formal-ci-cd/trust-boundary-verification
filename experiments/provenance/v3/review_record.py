"""Record independent votes separately from a later human adjudication.
Only local files are used. No reference label is generated from votes or solver output.
"""

from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import sys

from adjudication import COLUMNS, FIELDS, HERE, check, digest, validate


def materials(root):
    index = root / "private-index.json"
    keys = json.loads(index.read_text())
    with (HERE / "annotation.csv").open() as f:
        expected = {(r["case"], r["version"]) for r in csv.DictReader(f)}
    check(
        len(keys) == len(expected) == 20
        and {(m["case"], m["version"]) for m in keys.values()} == expected,
        "different sample",
    )
    check(sum(len(m["files"]) for m in keys.values()) == 71, "missing files")
    for ident, m in keys.items():
        files = m["files"]
        label = hashlib.sha256("\n".join(sorted(files.values())).encode()).hexdigest()[:16]
        check(files and ident == "item-" + label, "identity mismatch")
        for reviewer in ("A", "B"):
            folder = root / reviewer / ident
            check(
                not folder.is_symlink() and {x.name for x in folder.iterdir()} == set(files),
                "wrong files",
            )
            for name, h in files.items():
                path = folder / name
                check(
                    path.is_file() and not path.is_symlink() and digest(path) == h, "changed source"
                )
    for reviewer in ("A", "B"):
        check(
            digest(root / reviewer / "protocol.md") == digest(HERE / "protocol.md"),
            "different protocol",
        )
        check({p.name for p in (root / reviewer).glob("item-*")} == set(keys), "unexpected input")
    return keys


def read(path, role, keys):
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        check(reader.fieldnames == COLUMNS, "different columns")
        return validate(list(reader), role, keys)


def detail(a, b):
    rows = []
    for k in sorted(set(a) | set(b)):
        if k not in a or k not in b:
            status = "unmatched"
            changed = ["missing_A" if k not in a else "missing_B"]
        else:
            changed = [
                x for x in ["policy", "assumptions", *FIELDS, "change"] if a[k][x] != b[k][x]
            ]
            if any(x in changed for x in ["policy", "assumptions"]):
                status = "unmatched"
            elif a[k]["joint"] not in ("yes", "no") or b[k]["joint"] not in ("yes", "no"):
                status = "undetermined"
            elif any(x in changed for x in FIELDS):
                status = "disagree"
            else:
                status = "agree"
        rows.append(dict(input=k[0], path=k[1], status=status, differences=changed))
    return rows


def record(root):
    keys = materials(root)
    paths = [root / role / "review.csv" for role in ("A", "B")]
    paths += [root / "private-index.json", HERE / "protocol.md"]
    hashes = [digest(p) for p in paths]
    a, b = [read(root / role / "review.csv", role, keys) for role in ("A", "B")]
    rows = detail(a, b)
    check(hashes == [digest(p) for p in paths], "changed while reading")
    return dict(
        inputs=len(keys),
        paths=len(rows),
        hashes=dict(zip(["A", "B", "index", "protocol"], hashes)),
        counts=dict(Counter(x["status"] for x in rows)),
        pairs=rows,
    )


def freeze(root, prior, decision):
    review = record(root)
    check(review == json.loads(prior.read_text()), "votes or materials changed since discussion")
    h = digest(decision)
    final = read(decision, "consensus", materials(root))
    check(digest(decision) == h, "changed during reading")
    check(
        set(final) == {(r["input"], r["path"]) for r in review["pairs"]}, "unresolved path mapping"
    )
    for r in review["pairs"]:
        row = final[r["input"], r["path"]]
        if r["status"] != "agree" or r["differences"]:
            check(row["notes"].strip(), "missing explanation of reconciliation")
    return dict(
        votes=review["hashes"],
        comparison=digest(prior),
        consensus=h,
        inputs=review["inputs"],
        paths=len(final),
        joint_by_path=dict(Counter(x["joint"] for x in final.values())),
    )


def write_new(dest, data):
    with dest.open("x") as f:
        json.dump(data, f, indent=2, sort_keys=True, ensure_ascii=False)
        f.write("\n")


if __name__ == "__main__":
    mode = sys.argv[1]
    root = Path(sys.argv[2])
    if mode == "check":
        print("input versions", len(materials(root)), "votes not read")
    elif mode == "record":
        data = record(root)
        write_new(Path(sys.argv[3]), data)
        print(data["counts"])
    elif mode == "freeze":
        data = freeze(root, Path(sys.argv[3]), Path(sys.argv[4]))
        write_new(Path(sys.argv[5]), data)
        print(data["joint_by_path"])
    else:
        raise ValueError("check, record or freeze")
