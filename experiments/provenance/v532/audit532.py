"""Offline inventory of fixed ordered pairs. No workflow execution or property checks."""

import argparse
import csv
import json
import runpy
import shutil
import sys
from collections import Counter
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
REG = V.parent / "public-cases/registry"
sys.path[:0] = [str(V / name) for name in ("v167", "v155", "v153", "v72")]
import pairs
from audit import group, scores, target
from compare import best
from packet import locked
from pairs import check, read, sha
from quality import audit as check_packet


def save(path, doc):
    with path.open("x") as f:
        json.dump(doc, f, sort_keys=True, indent=2, ensure_ascii=False)
        f.write("\n")


def coverage(store, work):
    summary = read(work / "summary.json")
    runs = read(work / "results.json")
    frames = read(store / "resolved.json")
    with (store / "index.csv").open() as f:
        inventory = {r["key"]: r for r in csv.DictReader(f)}
    check(
        runs.keys() == frames.keys() == inventory.keys() and len(runs) == 1000,
        "root roster",
    )
    counts, roles, sites, gaps = Counter(), Counter(), Counter(), Counter()
    for key, row in runs.items():
        g = frames[key]
        arm = best(row)
        ok = row[arm]["status"] == "flat"
        folder = (work / key / arm).resolve()
        checks = [
            e
            for e in g["edges"]
            if target(e) and not e["ref"].lower().startswith("actions/cache")
        ]
        if not checks:
            continue
        if ok:
            check(sha(folder / "model.smv.map.json") == row[arm]["mapping"], "mapping")
        grades = scores(g, checks, folder, ok)
        status = group(grades)
        role = "+".join(
            sorted(
                {
                    "receive"
                    if e["ref"].lower().startswith("actions/download-artifact@")
                    else "save"
                    for e in checks
                }
            )
        )
        counts[status] += 1
        roles[f"{role}/{status}"] += 1
        sites.update(grades)
        if any(int(inventory[key][t]) for t in ("workflow_gaps", "action_gaps")):
            gaps[status] += 1
    old = read(V / "v404/totals.json")["details"]
    return {
        "sample": summary["n"],
        "flat": summary["counts"]["flat"],
        "errors": summary["errors"],
        "artifact_roots": counts,
        "roles": roles,
        "sites": sites,
        "with_reference_gap": gaps,
        "same_role_totals_as_v404": dict(roles) == old["after-roles"],
    }


def classify(bundles):
    index = {}
    for files in bundles.values():
        for p, h in files.values():
            check(not p.is_symlink() and p.is_file() and sha(p) == h, "input digest")
            index[h] = p
    parsed = pairs.syntax(index)
    check(parsed.keys() == index.keys(), "syntax roster")
    stats = Counter(bundles=len(bundles), contents=len(index))
    selected = []
    for k, files in bundles.items():
        doc = {n: parsed[h] for n, (_, h) in files.items()}
        stats["files"] += len(doc)
        stats["unparsed"] += sum(x is None for x in doc.values())
        count = Counter()
        for sender, reader, flags in pairs.pairs(doc, count):
            selected.append((k, sender, reader, flags))
        stats.update(count)
        if len(doc) == 1:
            stats["singleton_references"] += count["references"]
    stats["pairs"] = len(selected)
    check(
        stats["references"]
        == len(selected)
        + sum(stats[k] for k in ("ambiguous", "self", "not_in_bundle")),
        "partition",
    )
    return stats, selected


def ordered(outputs, store):
    prev = outputs / "provenance-v153"
    snapshots = outputs / "public-policy-2026-12-03/sample-dataset"
    roots = read(store / "roots.json")
    check_packet_result = check_packet(outputs)
    check(check_packet_result == read(V / "v167/results.json"), "previous packet")
    priv = read(outputs / "provenance-v155/ballots/private-index.json")
    lookup = {(r["group"], r["index"]): uid for uid, r in priv.items()}
    locked(
        prev / "bundles/bundles.json",
        "d9436cf67578d874cc406518f7e3b99733bb308d5cf5979406a4f77f200a6f41",
    )
    ds = {
        "snapshot": dict(pairs.snapshot(snapshots)),
        "siblings": dict(pairs.siblings(prev / "bundles", store / "roots.json")),
    }
    sources = [
        json.loads(line)
        for line in (snapshots / "snapshots.jsonl").read_text().splitlines()
    ]
    coords = {
        "snapshot": {
            str(i): (x["repository"].lower(), x["commit"])
            for i, x in enumerate(sources)
        },
        "siblings": {k: (x["repo"].lower(), x["commit"]) for k, x in roots.items()},
    }
    coords_all = [s for rows in coords.values() for s in rows.values()]
    stats = {
        "revisions": len(set(coords_all)),
        "projects": len({v[0] for v in coords_all}),
    }
    units = {}
    sibling_pairs = set()
    for label, bundles in ds.items():
        stats[label], found = classify(bundles)
        if label == "siblings":
            sibling_pairs = {(k, s, r) for k, s, r, _ in found}
        old = read(prev / "paired" / label / "index.json")
        check(len(found) == len(old), "paired roster")
        for i, (k, s, r, flags) in enumerate(found):
            item = old[i]
            uid = lookup[label, i]
            y = bundles[k]
            check(
                (item["bundle"], item["source"], item["reader"])
                == (k, y[s][1], y[r][1])
                and all(item[l] == f for l, f in flags.items()),
                "ordering",
            )
            q = priv[uid]
            check(
                (q["repository"], q["revision"]) == coords[label][k]
                and q["ordered"] == [Path(n).name for n in (s, r)]
                and q["files"] == {Path(n).name: h for n, (_, h) in y.items()},
                "revision",
            )
            units[uid] = (label, coords[label][k], s, r, y, flags, item["status"])
    check(units.keys() == priv.keys(), "coverage")
    supplemental = {k: v.copy() for k, v in ds["siblings"].items()}
    for k, g in read(store / "resolved.json").items():
        for node in g["nodes"]:
            if (
                node["kind"] == "workflow"
                and (node["repo"].lower(), node["commit"]) == coords["siblings"][k]
            ):
                h = node["sha"]
                check(
                    supplemental[k].setdefault(node["path"], (store / "blobs" / h, h))[
                        1
                    ]
                    == h,
                    "mixed files",
                )
    stats["with_same_revision_support"], extra = classify(supplemental)
    check(
        {(k, s, r) for k, s, r, _ in extra} == sibling_pairs,
        "supplement changed cohort",
    )
    stats["extra_bundles"] = sum(
        len(v) > len(ds["siblings"][k]) for k, v in supplemental.items()
    )
    return stats, units


def reports(outputs):
    lib = runpy.run_path(str(REG / "review.py"))
    text = outputs / "public-registry-28b18ee"
    records = lib["registry"](text)
    sample = outputs / "public-policy-2026-12-03/sample-dataset"
    selection = lib["select"](sample, {r["project"].lower() for r in records})
    check(selection == read(REG / "pilot.json"), "pilot registry")
    with (REG / "annotation.csv").open() as f:
        sheets = list(csv.DictReader(f))
    check(
        [{"case": r["case"], "version": r["version"]} for r in sheets]
        == lib["sheet"](records, selection)
        and all(
            not any(v for k, v in r.items() if k not in ("case", "version"))
            for r in sheets
        ),
        "blank registry",
    )
    locked(
        REG.parent / "tanstack/manifest.json",
        "5ec7703b1755a93fa6e6b3dc20e25a79c0ba1e633136aa7a9120a93bb190f125",
    )
    stats = Counter()
    kinds = Counter()
    units = {}
    for item in records:
        kinds[item["status"]] += 1
        if not item.get("files"):
            continue
        for index, (label, rev) in enumerate([("before", "parent"), ("after", "fix")]):
            files = {
                f["path"]: (
                    text / f"{item['id']}-{index}-{Path(f['path']).name}.txt",
                    f[label],
                )
                for f in item["files"]
            }
            count, matched = classify({label: files})
            stats.update(count)
            for _, s, r, flags in matched:
                key = item["id"] + "-" + label
                check(key not in units, "multiple ordered pairs")
                units[key] = (
                    "registry",
                    (item["project"].lower(), item[rev]),
                    s,
                    r,
                    files,
                    flags,
                    None,
                )
    stats["contents"] = len(
        {
            f[x]
            for item in records
            for f in item.get("files", [])
            for x in ("before", "after")
        }
    )
    stats["pilot_projects_already_in_snapshot"] = len(selection["pilot"])
    stats["paired_cases"] = len({k.rsplit("-", 1)[0] for k in units})
    check(len(units) == 2 * stats["paired_cases"], "before and after")
    return {
        "status": kinds,
        "files_with_versions": stats,
        "worksheet_rows_pending": len(sheets),
    }, units


def scopes(flags):
    return {
        "all": True,
        "pull_request": flags["pull_request"],
        "pr_artifact": flags["pull_request"] and flags["artifact"],
        "pr_cache": flags["pull_request"] and flags["cache"],
    }


def measure(binary, work, units):
    work.mkdir()
    records = {}
    stats = Counter()
    profiles = Counter()
    failures = {}
    for uid, (label, coord, s, r, files, flags, previous) in units.items():
        key = "registry" if label == "registry" else "sample"
        check(
            len(files) == len({Path(n).name for n in files})
            and all(Path(n).name not in (".", "..") for n in files),
            "filename collision",
        )
        record = {
            "pair": [s, r],
            "coordinates": coord,
            "files": {n: h for n, (_, h) in files.items()},
            "flags": flags,
            "prior": previous,
        }
        for arm, support, options in [
            ("bare", {s: files[s], r: files[r]}, ()),
            ("same_revision", files, ()),
            ("external", files, pairs.FLAGS),
        ]:
            d = work / (uid + "-" + arm)
            trial = pairs.compile_pair(binary, d, [s, r], support, options)
            check(trial["status"] in {"flat", "rejected"}, "non-conclusive translation")
            if trial["status"] == "flat":
                check(trial["runs"] == 2, "not a two-run model")
            elif b"unsupported-job-failure-policy" in (d / "compile.log").read_bytes():
                trial["reason"] = "job_failure_policy"
            if trial["status"] == "rejected" and arm == "same_revision":
                failures.setdefault(trial["reason"], set()).add((coord, s))
            trial["evidence"] = {
                p.name: sha(p)
                for p in d.iterdir()
                if p.suffix in (".log", ".smv", ".json")
            }
            record[arm] = trial
            for scope, enabled in scopes(flags).items():
                if not enabled:
                    continue
                bucket = f"{key}/{scope}/{arm}"
                stats[bucket + "/count"] += 1
                stats[bucket + "/" + trial["status"]] += 1
                if trial["status"] == "flat" and trial["members"]:
                    stats[bucket + "/with_members"] += 1
                if previous and arm == "same_revision":
                    stats[bucket + "/changed"] += previous != trial["status"]
        profile = [
            label,
            flags["pull_request"],
            flags["artifact"],
            flags["cache"],
            previous,
        ]
        for arm in ("bare", "same_revision", "external"):
            row = record[arm]
            profile.append(row.get("reason", row["status"]))
        profiles[tuple(profile)] += 1
        records[uid] = record
    save(work / "private-index.json", records)
    return (
        stats,
        [[*p, n] for p, n in sorted(profiles.items())],
        {k: len(v) for k, v in failures.items()},
    )


def identities(units):
    rows = [
        (*coord, Path(s).name, Path(r).name) for _, coord, s, r, *_ in units.values()
    ]
    check(len(set(rows)) == len(rows), "duplicate ordered pair")
    hashes = {(files[s][1], files[r][1]) for _, _, s, r, files, *_ in units.values()}
    a = {(p, c, s) for p, c, s, r in rows}
    b = {(p, c, r) for p, c, s, r in rows}
    bundle_files = {
        (p, c, Path(n).name)
        for _, (p, c), _, _, files, *_ in units.values()
        for n in files
    }
    check(a | b <= bundle_files, "root membership")
    return {
        "ordered_pairs": len(rows),
        "bundle_files": len(bundle_files),
        "support_only": len(bundle_files - (a | b)),
        "distinct_contents": len(hashes),
        "projects": len({r[0] for r in rows}),
        "sender_files": len(a),
        "receiver_files": len(b),
        "main_files": len(a | b),
        "independent_boundary_labels": 0,
    }


def main():
    arg = argparse.ArgumentParser()
    arg.add_argument("work", type=Path)
    arg.add_argument("destination", type=Path)
    args = arg.parse_args()
    out = args.work.resolve()
    store = out.parent / "provenance-v71/dataset"
    binary = out / "workflow-smv"
    summary = read(out / "roots/summary.json")
    solver = Path(shutil.which("NuSMV"))
    check(
        sha(binary) == summary["binary"] and sha(solver) == summary["solver"], "tools"
    )
    for name, h in read(V / "v71/lock.json")["entries"].items():
        locked(store / name, h)
    strata = coverage(store, out / "roots")
    sample, a = ordered(out.parent, store)
    registry, b = reports(out.parent)
    units = {**a, **b}
    check(len(units) == len(a) + len(b), "duplicate IDs")
    counts, profiles, unavailable = measure(binary, args.destination, units)
    doc = {
        "tools": [summary["binary"], summary["solver"]],
        "roots": strata,
        "sample": sample,
        "reports": registry,
        "trials": counts,
        "profiles": profiles,
        "distinct_sender_definitions_per_rejection": unavailable,
        "sample_units": identities(a),
        "report_units": identities(b),
        "pooled_identity_only": identities(units),
    }
    save(args.destination / "summary.json", doc)
    print(
        "verified inputs",
        strata["sample"],
        "pairs",
        len(a),
        len(b),
        "output",
        args.destination,
    )


if __name__ == "__main__":
    main()
