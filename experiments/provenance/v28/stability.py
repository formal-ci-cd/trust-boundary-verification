"""Compare neutral offline model bytes across compiler builds. Never execute the YAML."""

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v18"))
from cohort import compile_one, digest, read, require, write


def main(a):
    catalog = read(a.prior / "cohort/records.json")
    require(len(catalog) == len({r["key"] for r in catalog}) == 1000, "input set")
    rows = {}
    stats = Counter()
    if not a.audit:
        a.out.mkdir()
    for mode in ("free", "off"):
        folder = a.out / mode
        if not a.audit:
            folder.mkdir()
        options = ["--trace-received-reads"]
        if mode == "off":
            options += ["--no-opaque-reads"]
        for pair in catalog:
            if mode == "off" and not pair.get("media"):
                continue
            prior = pair if mode == "free" else pair["off"]
            key = mode + "/" + prior["key"]
            src = a.prior / "cohort" / key
            dest = a.out / key
            if not a.audit:
                row = compile_one(
                    a.binary.resolve(),
                    folder,
                    src / "input.yml",
                    prior["key"],
                    options,
                    flatten=False,
                )
                write(dest / "build.json", row)
            row = read(dest / "build.json")
            require(
                row["exit"] == prior["exit"]
                and row["input"]
                == prior["input"]
                == digest(src / "input.yml")
                == digest(dest / "input.yml"),
                key,
            )
            if not row["exit"]:
                for name, f in [
                    ("model.smv", "model"),
                    ("model.smv.map.json", "mapping"),
                ]:
                    require(
                        digest(src / name) == prior[f] == digest(dest / name) == row[f],
                        key + " " + f,
                    )
                stats[mode + "_same"] += 1
            else:
                require(not (dest / "model.smv").exists(), key + " unexpected model")
                stats[mode + "_rejected"] += 1
            rows[key] = row
    require(
        len(rows) == 1092 and stats["free_same"] == 934 and stats["off_same"] == 92,
        "coverage",
    )
    summary = {
        "current": digest(a.binary),
        "prior": digest(a.prior / "current"),
        "counts": dict(stats),
    }
    if not a.audit:
        write(a.out / "records.json", rows)
        write(a.out / "summary.json", summary)
    require(
        read(a.out / "records.json") == rows
        and read(a.out / "summary.json") == summary,
        "aggregation",
    )
    print(summary)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ("binary", "prior", "out"):
        p.add_argument(name, type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
