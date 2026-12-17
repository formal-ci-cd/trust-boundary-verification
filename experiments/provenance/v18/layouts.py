"""Compare workspace representation before/after opt-in tracking. No trust classification."""

import argparse
from collections import Counter
from pathlib import Path

from cohort import compile_one, digest, read, require, write
from downstream import identities, profile


def coverage(m):
    study = m["received_reads"]
    names = {(r["job"], r["destination"]) for r in m["member_receipts"]}
    variables = m["variables"]
    files = {(j, p) for j, p in names if f"file_j{j}_v" + p.encode().hex() in variables}
    require(names - files == {tuple(r) for r in study["missing"]}, "missing")
    pathset = {f"file_j{j}_v" + p.encode().hex() for j, p in names}
    matches = Counter()
    sites = {(s["job"], s["step"], s["kind"]) for s in m.get("use_sites", [])}
    for kind in ["opaque-may-read", "file-read"]:
        matches[kind] = int(
            any(
                j == r["job"] and step > r["step"] and k == kind
                for j, step, k in sites
                for r in m["member_receipts"]
            )
        )
    return dict(
        profile(m),
        contents=len({x for x in pathset if x + "_content" in variables}),
        opaque_after=matches["opaque-may-read"],
        explicit_after=matches["file-read"],
        complete=int(names == files),
        added=len(study["added"]),
    )


def main(a):
    rows = read(a.cohort / "records.json")
    original = [r["key"] for r in rows if r.get("named")]
    typed = [k for k, v in read(a.types / "verified.json").items() if v == "projected"]
    require(
        len(original) == 6 and len(typed) == 28 and len(set(original + typed)) == 34,
        "sample",
    )
    a.output.mkdir()
    all_rows = {}
    totals = {}
    for group, keys in [("original", original), ("typed", typed)]:
        for mode in ("observe", "expand"):
            folder = a.output / (group + "-" + mode)
            folder.mkdir()
            values = {}
            for key in keys:
                path = a.cohort / "free" / key / "input.yml"
                options = [
                    "--track-received-paths"
                    if mode == "expand"
                    else "--trace-received-reads"
                ]
                if group == "typed":
                    require(
                        digest(path) == digest(a.types / key / "input.yml"), "input"
                    )
                    options.extend(
                        ["--scenario", (a.types / key / "types.json").resolve()]
                    )
                row = compile_one(a.binary.resolve(), folder, path, key, options)
                require(row.get("flat"), key)
                m = read(folder / key / "model.smv.map.json")
                if mode == "expand":
                    old = read(
                        a.output / (group + "-observe") / key / "model.smv.map.json"
                    )
                    require(
                        identities(m) == identities(old)
                        and not m["received_reads"]["missing"],
                        key,
                    )
                    require(
                        m["received_reads"]["added"]
                        == old["received_reads"]["missing"],
                        "over-expansion",
                    )
                values[key] = coverage(m)
                all_rows[folder.name + "/" + key] = {
                    "key": key,
                    "model": row["model"],
                    "mapping": row["mapping"],
                    "source": digest(path),
                    "bits": values[key],
                    "types": digest(a.types / key / "types.json")
                    if group == "typed"
                    else None,
                }
            totals[folder.name] = dict(
                n=len(keys),
                **{
                    k: sum(r[k] for r in values.values())
                    for k in next(iter(values.values()))
                },
            )
            print(folder.name, totals[folder.name], flush=True)
    write(a.output / "records.json", all_rows)
    write(a.output / "summary.json", totals)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for field in ["binary", "cohort", "types", "output"]:
        p.add_argument(field, type=Path)
    main(p.parse_args())
