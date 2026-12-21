"""Measure assembly and translation coverage only, never query third-party models."""

import hashlib
import json
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def read(p):
    return json.loads(p.read_bytes())


def syntax(files):
    return json.loads(
        subprocess.run(
            ["ruby", HERE / "syntax.rb"],
            check=True,
            input=json.dumps(files, default=str).encode(),
            stdout=subprocess.PIPE,
        ).stdout
    )


def snapshot(root):
    path = root / "snapshots.jsonl"
    check(
        sha(path) == "a3a1aed333d624d9988dabcb9f7f42ca1917ab8a287619715dc6f8634bad02cb",
        "manifest",
    )
    rows = list(map(json.loads, path.read_text().splitlines()))
    check(len({r["repository"].lower() for r in rows}) == len(rows) == 100, "sample")
    for i, r in enumerate(rows):
        base = root / "yaml" / r["repository"] / r["commit"]
        yield str(i), {n: (base / n, h) for n, h in r["workflow_sha256"].items()}


def siblings(d, roots):
    source = read(roots)
    bundles = read(d / "bundles.json")
    check(len(bundles) == 1000 and source.keys() == bundles.keys(), "coverage")
    for key, bundle in bundles.items():
        check(bundle[source[key]["path"]] == source[key]["sha"], "root")
        yield key, {n: (d / "files" / (h + ".yml"), h) for n, h in bundle.items()}


def pairs(doc, counts):
    index = defaultdict(list)
    for key, s in doc.items():
        if s and isinstance(s["name"], str) and s["name"].strip():
            index[s["name"]].append(key)
    for reader, r in doc.items():
        if not r or "workflow_run" not in r["events"]:
            continue
        counts["receivers"] += 1
        if not r["workflows"]:
            counts["unrestricted_or_missing"] += 1
        for name in r["workflows"]:
            counts["references"] += 1
            options = index[name]
            if not options:
                counts["not_in_bundle"] += 1
            elif len(options) > 1:
                counts["ambiguous"] += 1
            elif options[0] == reader:
                counts["self"] += 1
            else:
                source = options[0]
                s = doc[source]
                flags = {
                    "pull_request": "pull_request" in s["events"],
                    "artifact": "actions/upload-artifact" in s["actions"]
                    and "actions/download-artifact" in r["actions"],
                    "cache": bool(
                        {"actions/cache", "actions/cache/save"} & set(s["actions"])
                    )
                    and bool(
                        {"actions/cache", "actions/cache/restore"} & set(r["actions"])
                    ),
                }
                yield source, reader, flags


FLAGS = [
    "--share-cache-save-guards",
    "--constrain-cache-priority",
    "--trace-object-receipts",
    "--trace-member-receipts",
    "--abstract-cache-dirs",
    "--path-model",
    "external",
    "--assume-upload-input",
]


def compile_pair(b, dest, paths, support, flags=()):
    dest.mkdir()
    for name, (p, h) in support.items():
        key = Path(name).name
        check(key.endswith((".yml", ".yaml")) and key not in (".", ".."), "extension")
        with (dest / key).open("xb") as f:
            f.write(p.read_bytes())
        check(sha(dest / key) == h, "sibling")
    names = ["./" + Path(n).name for n in paths]
    proc = subprocess.run(
        [b, "compile", *names, "--no-job-limit", *flags, "--output", "model.smv"],
        cwd=dest,
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
    )
    (dest / "compile.log").write_bytes(proc.stdout)
    if proc.returncode:
        reason = (
            "missing"
            if b"No such file" in proc.stdout
            else "matrix"
            if b"matrix" in proc.stdout
            else "other"
        )
        return {
            "status": "rejected" if proc.returncode == 1 else "abnormal",
            "reason": reason,
        }
    try:
        p = subprocess.run(
            ["NuSMV", "-int"],
            cwd=dest,
            check=False,
            timeout=120,
            input=b"read_model -i model.smv\nflatten_hierarchy\nshow_vars -s\necho OK153\nquit\n",
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
    except subprocess.TimeoutExpired:
        return {"status": "timeout"}
    (dest / "load.log").write_bytes(p.stdout)
    ok = (
        p.returncode == 0
        and b"NuSMV > OK153" in p.stdout
        and b"Number of bits:" in p.stdout
        and not any(
            s in p.stdout.upper() for s in [b"ERROR", b"UNDEFINED", b"ABORTING"]
        )
    )
    model = read(dest / "model.smv.map.json")
    return {
        "status": "flat" if ok else "load_failed",
        "model": sha(dest / "model.smv"),
        "runs": len({j["run"] for j in model["ir"]["jobs"]}),
        "members": len(model["members"]),
    }


def measure(binary, bundles, d):
    d.mkdir()
    counts = Counter()
    detail = []
    bodies = set()
    inputs = list(bundles)
    meta = syntax(
        {h: p for _, bundle in inputs if len(bundle) > 1 for p, h in bundle.values()}
    )
    for key, bundle in inputs:
        for p, h in bundle.values():
            check(sha(p) == h, "contents")
            bodies.add(h)
        counts["bundles"] += 1
        counts["files"] += len(bundle)
        counts["multiple"] += len(bundle) > 1
        if len(bundle) < 2:
            continue
        doc = {n: meta[h] for n, (_, h) in bundle.items()}
        counts["parsed"] += sum(bool(x) for x in doc.values())
        counts["unparsed"] += sum(not x for x in doc.values())
        matched = list(pairs(doc, counts))
        counts["paired_bundles"] += bool(matched)
        for s, r, flags in matched:
            counts["pairs"] += 1
            for name, value in flags.items():
                counts[name] += value
            counts["pr_with_official_pair"] += flags["pull_request"] and (
                flags["artifact"] or flags["cache"]
            )
            bare = compile_pair(
                binary,
                d / ("bare-" + str(len(detail))),
                [s, r],
                {s: bundle[s], r: bundle[r]},
            )
            trial = compile_pair(binary, d / str(len(detail)), [s, r], bundle)
            external = compile_pair(
                binary, d / ("external-" + str(len(detail))), [s, r], bundle, FLAGS
            )
            counts["external_" + external["status"]] += 1
            if (
                external["status"] == "flat"
                and flags["pull_request"]
                and (flags["artifact"] or flags["cache"])
            ):
                counts["external_direct_flat"] += 1
                counts["external_direct_with_members"] += external["members"] > 0
            for tag, a in [("bare_", bare), ("", trial)]:
                if "reason" in a:
                    counts[tag + "reason_" + a["reason"]] += 1
            counts["bare_" + bare["status"]] += 1
            if trial["status"] == "flat":
                counts["two_runs"] += trial["runs"] == 2
                if flags["pull_request"] and (flags["artifact"] or flags["cache"]):
                    counts["direct_flat"] += 1
                    counts["direct_with_members"] += trial["members"] > 0
            counts[trial["status"]] += 1
            detail.append(
                dict(
                    bundle=key,
                    source=bundle[s][1],
                    reader=bundle[r][1],
                    bare=bare["status"],
                    external=external,
                    **trial,
                    **flags,
                )
            )
    counts["distinct_contents"] = len(bodies)
    counts["distinct_pairs"] = len({(r["source"], r["reader"]) for r in detail})
    check(
        counts["references"]
        == sum(counts[k] for k in ["pairs", "ambiguous", "self", "not_in_bundle"]),
        "partition",
    )
    (d / "index.json").write_text(json.dumps(detail, indent=2))
    print(d.name, counts)
    return counts


if __name__ == "__main__":
    b, out, dest = map(Path, sys.argv[1:])
    result = {}
    work = dest / "paired"
    work.mkdir()
    for name, cohort in [
        ("snapshot", snapshot(out / "public-policy-2026-12-03/sample-dataset")),
        (
            "siblings",
            siblings(dest / "bundles", out / "provenance-v71/dataset/roots.json"),
        ),
    ]:
        result[name] = measure(b.resolve(), cohort, work / name)
    (work / "pairs.json").write_text(
        json.dumps(result, sort_keys=True, indent=2) + "\n"
    )
