"""Portable synthetic dataset. Generate inputs separately from author predictions."""

import csv
import json
import sys
from collections import Counter
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / f"v{x}") for x in (156, 157, 161, 162)]
import cases
import design
import fixtures156
import orders
from fixtures156 import digest, dump, need


def samples():
    for key, f, label in fixtures156.artifacts():
        yield (
            "sequential",
            key,
            f,
            {"p2": label["stages"][2] == "1", "write": label["stages"][3] == "1"},
            False,
        )
    for key, f, label in fixtures156.caches():
        yield (
            "cache",
            key,
            f,
            {"save": label["save"], "transfer": label["transfer"]},
            False,
        )
    for k, r in orders.freeze().items():
        yield "two_writers", k, orders.material(r["v"]), r["expected"], False
    for k, f, label in cases.cases():
        yield (
            "two_readers",
            k,
            f,
            {
                "p2": label["any"],
                "write": label["write"],
                "report": label["report"],
                "review": label["review"],
            },
            k.endswith("b"),
        )
    for k, row in design.plan().items():
        paths = row["expected"]
        yield (
            "three_writers",
            k,
            design.material(list(map(int, k))),
            {
                "p2": bool(paths),
                "write": any(x.startswith("review_") for x in paths),
                "routes": paths,
            },
            False,
        )


def key(obj):
    return digest(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode())


def summarize(items):
    return {
        "settings": len(items),
        "source_files": len({r["source"] for r in items}),
        "reader_files": len({r["reader"] for r in items}),
        "yaml_pairs": len({(r["source"], r["reader"]) for r in items}),
        "families": dict(Counter(r["family"] for r in items)),
    }


def components(records):
    # Keep all instances that share either side or are order controls together.
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for uid, r in sorted(records.items()):
        for token in (
            "file:" + r["source"],
            "file:" + r["reader"],
            "control:" + r["group"],
        ):
            parent[find(token)] = find(uid)
    for uid, r in records.items():
        r["component"] = find(uid)
    for field in ("source", "reader", "group"):
        lookup = {}
        for r in records.values():
            need(lookup.setdefault(r[field], r["component"]) == r["component"], field)


def pack(dest, audit):
    records = {}
    author = {}
    by_pair = {}
    store = dest / "inputs"
    if not audit:
        store.mkdir(parents=True)
    for family, original, files, label, control in samples():
        need(set(files) == {"source.yml", "reader.yml", "settings.json"}, "file set")
        source, reader, scenario = (
            digest(files[k]) for k in ["source.yml", "reader.yml", "settings.json"]
        )
        cancel = family in ["two_writers", "three_writers"]
        obs = "medium" if family == "cache" else "external_pr"
        uid = key([source, reader, scenario, cancel, obs])
        need(uid not in records, "duplicate condition")
        unit = store / uid
        if not audit:
            unit.mkdir()
        for name, blob in files.items():
            p = unit / name
            if not audit:
                p.write_bytes(blob)
            need(p.read_bytes() == blob, uid)
        need(set(files) == {p.name for p in unit.iterdir()}, uid)
        group = key([family, original[:-1] if family == "two_readers" else original])
        records[uid] = {
            "source": source,
            "reader": reader,
            "scenario": scenario,
            "family": family,
            "no_cancel": cancel,
            "question": obs,
            "control": control,
            "group": group,
        }
        author[uid] = {"original": original, "label": label}
        by_pair.setdefault((source, reader), set()).add(group)
    need(set(records) == {p.name for p in store.iterdir()}, "population")
    main = [r for r in records.values() if not r["control"]]
    need(
        len(main) == len({r["group"] for r in records.values()}) == 872
        and len(records) == 1000,
        "grouping",
    )
    components(records)
    target = [
        author[uid]["label"]
        for uid, r in records.items()
        if not r["control"] and r["question"] == "external_pr"
    ]
    counts = {
        "author_p2": sum(r["p2"] for r in target),
        "author_write": sum(r["write"] for r in target),
        "primary_component_sizes": sorted(
            Counter(r["component"] for r in main).values(), reverse=True
        ),
        "all_inputs": summarize(list(records.values())),
        "primary": summarize(main),
        "artifact": summarize([r for r in main if r["family"] != "cache"]),
        "paired_controls": len(records) - len(main),
        "duplicate_pair_groups": sum(len(groups) > 1 for groups in by_pair.values()),
        "index": key(records),
        "expectations": key(author),
    }
    for filename, value in [
        ("index.json", records),
        ("author.json", author),
        ("summary.json", counts),
    ]:
        p = dest / filename
        if not audit:
            dump(p, value)
        need(json.loads(p.read_bytes()) == value, filename)
    if not audit:
        with (dest / "blank.csv").open("x", newline="") as f:
            w = csv.writer(f)
            w.writerow(
                [
                    "id",
                    "question",
                    "cancel_disabled",
                    "p2_or_transfer",
                    "write",
                    "permitted",
                    "evidence",
                ]
            )
            for uid, r in sorted(records.items()):
                w.writerow([uid, r["question"], int(r["no_cancel"]), "", "", "", ""])
    with (dest / "blank.csv").open(newline="") as f:
        rows = list(csv.reader(f))
        need(
            rows[0]
            == [
                "id",
                "question",
                "cancel_disabled",
                "p2_or_transfer",
                "write",
                "permitted",
                "evidence",
            ],
            "columns",
        )
        need(
            rows[1:]
            == [
                [uid, r["question"], str(int(r["no_cancel"])), "", "", "", ""]
                for uid, r in sorted(records.items())
            ],
            "blank ballot",
        )
    print(counts)


if __name__ == "__main__":
    pack(Path(sys.argv[1]), "--audit" in sys.argv)
