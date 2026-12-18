"""Build a results-free packet from pinned inputs. Never synthesize reviewers or consensus."""

import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
REG = HERE.parents[1] / "public-cases/registry"
FIELDS = (
    "source",
    "save",
    "restore",
    "retained",
    "read",
    "write",
    "joint_l2",
    "effect_l3",
    "change",
)
ID = ("item", "input_sha256", "path_id", "policy", "assumptions")
HEADER = (*ID, "reviewer", "prior_knowledge", *FIELDS, "evidence", "notes")
OPTIONS = {"yes", "no", "unknown", "na"}


def require(condition, why):
    if not condition:
        raise ValueError(why)


def load(path):
    return json.loads(path.read_bytes())


def inventory():
    reports = {r["id"]: r for r in load(REG / "cases.json")["cases"]}
    inputs = load(HERE / "source-pins.json")
    require(len(inputs) == 22, "version count")
    for item, files in inputs.items():
        if item in ["pre-incident", "mitigation"]:
            original = load(HERE.parents[1] / "stage4/composite/comparison.json")[
                "current"
            ][item]["files"]
            require(files == original, "reference inputs")
        elif item.endswith("-frozen"):
            [ref] = [
                r
                for r in load(REG / "pilot.json")["pilot"]
                if item == r["id"] + "-frozen"
            ]
            require(len(files) == ref["files"], "control inputs")
        else:
            key, side = item.rsplit("-", 1)
            expected = {Path(r["path"]).name: r[side] for r in reports[key]["files"]}
            require(files == expected, "public inputs")
    return {
        k: hashlib.sha256(json.dumps(v, sort_keys=True).encode()).hexdigest()
        for k, v in inputs.items()
    }


def emit(path):
    with path.open("x", newline="", encoding="utf-8-sig") as f:
        rows = csv.DictWriter(f, fieldnames=HEADER, lineterminator="\n")
        rows.writeheader()
        for key, pin in inventory().items():
            rows.writerow({"item": key, "input_sha256": pin})


def parse(path):
    labels = {}
    authors = set()
    pins = inventory()
    with path.open(encoding="utf-8-sig", newline="") as f:
        csvrows = csv.DictReader(f)
        require(csvrows.fieldnames == list(HEADER), "schema")
        for i, row in enumerate(csvrows, 2):
            where = f"{path.name} row {i}"
            require(
                None not in row and all(isinstance(v, str) for v in row.values()), where
            )
            r = {k: x.strip() for k, x in row.items()}
            require(all(r[k] for k in HEADER if k != "notes"), where + " incomplete")
            require(pins.get(r["item"]) == r["input_sha256"], where + " input")
            require(all(r[k] in OPTIONS for k in FIELDS), where + " label")
            require(
                r["prior_knowledge"] in ("known", "not_seen", "unknown"),
                where + " prior",
            )
            key = tuple(r[k] for k in ID)
            require(key not in labels, where + " duplicate")
            if r["joint_l2"] == "yes":
                require(
                    all(r[k] == "yes" for k in FIELDS[:6]), where + " missing premise"
                )
            if r["effect_l3"] == "yes":
                require(r["joint_l2"] == "yes", where + " no L2")
            if r["joint_l2"] == "no":
                require(
                    "no" in [r[k] for k in FIELDS[:6]] or bool(r["notes"]),
                    where + " missing block reason",
                )
            if r["item"].endswith("-frozen"):
                require(r["change"] == "na", where + " no pair")
            labels[key] = r
            authors.add(r["reviewer"])
    require(
        len(authors) == 1 and {k[0] for k in labels} == set(pins), "author or census"
    )
    return authors.pop(), labels


def compare(first, second):
    name, a = parse(first)
    other, b = parse(second)
    require(name.casefold() != other.casefold(), "reviewer reuse")
    require(a.keys() == b.keys(), "different path / assumptions / policy")
    result = {
        "versions": len(inventory()),
        "paths": len(a),
        "fields": {},
        "adjudicated": False,
    }
    for field in FIELDS:
        matrix = Counter((a[k][field], b[k][field]) for k in a)
        total = sum(matrix.values())
        determinate = sum(n for pair, n in matrix.items() if set(pair) <= {"yes", "no"})
        result["fields"][field] = {
            "total": total,
            "both_determinate": determinate,
            "both_determinate_equal": sum(matrix[x, x] for x in ["yes", "no"]),
            "pairs": {"/".join(k): v for k, v in sorted(matrix.items())},
            "disagreements": [list(k)[:3] for k in a if a[k][field] != b[k][field]],
        }
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("output", type=Path)
    p.add_argument("--compare", nargs=2, type=Path)
    a = p.parse_args()
    if a.compare:
        result = compare(*a.compare)
        with a.output.open("x") as f:
            print(json.dumps(result, indent=2, ensure_ascii=False), file=f)
    else:
        emit(a.output)
