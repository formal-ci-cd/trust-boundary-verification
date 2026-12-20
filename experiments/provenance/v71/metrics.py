"""Count primary inputs once, structural evidence separately from model acceptance."""

import argparse, re, sys, yaml
from collections import Counter, defaultdict
from pathlib import Path

from graph import DIRECT
from roots import check, read, write, digest, OLD

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v40"))
from audit import check_position


def is_target(e):
    return (
        e["kind"] == "action"
        and "@" in e["ref"]
        and e["ref"].split("@")[0].lower() in DIRECT
    )


def group(grades):
    tags = set(grades)
    if not tags:
        return "absent"
    if tags == {"rejected"}:
        return "rejected"
    if tags == {"all"}:
        return "complete"
    return "mixed" if tags & {"all", "partial"} else "missing"


def sites(root):
    return [
        (e["site"], e["ref"]) for e in root["edges"] if e["src"] == 0 and is_target(e)
    ]


def coverage(path):
    if not path.exists():
        return None
    return read(path)


def available(case, pinned):
    ids = {0}
    pending = [0]
    while pending:
        idx = pending.pop()
        for e in case["edges"]:
            if (
                e["src"] != idx
                or e["status"] != "ok"
                or (pinned and e["how"] != "commit")
            ):
                continue
            if e["dst"] not in ids:
                ids.add(e["dst"])
                pending.append(e["dst"])
    return ids


def analyze(store, base, paired):
    cases = read(paired / "cases.json")
    data = read(store / "resolved.json")
    old = {r["key"]: r for r in read(base / "table/local.json")}
    roots = read(store / "roots.json")
    summary = read(paired / "summary.json")
    check(digest(base / "base/records.json") == summary["before"] == OLD, "baseline")
    check(
        len(data) == 1000 and data.keys() == cases.keys() == old.keys() == roots.keys(),
        "denominator",
    )
    diff = Counter()
    syntax = Counter()
    models = defaultdict(Counter)
    reached = defaultdict(Counter)
    failure = Counter()
    missing = Counter()
    structures = defaultdict(Counter)
    extra = Counter()
    allnodes = Counter()
    engines = Counter()
    requests = Counter()
    seen = defaultdict(set)
    contents = defaultdict(set)
    for k, c in data.items():
        source = c["nodes"][0]
        prior = old[k]
        check(
            all(source[q] == roots[k][q] for q in ("path", "repo", "commit", "sha"))
            and source["sha"] == prior["sha"],
            "keys",
        )
        lexical = sites(c)
        oldsites = [
            (s["src"], s["ref"])
            for s in prior["sites"]
            if not s["action"].startswith("setup-")
        ]
        if sorted(lexical) != sorted(oldsites):
            data0 = (store / "blobs" / source["sha"]).read_bytes()
            check(
                data0.startswith(b"\xef\xbb\xbf") and not oldsites,
                "unexplained mismatch",
            )
            obj = yaml.load(data0.decode("utf-8-sig"), Loader=yaml.BaseLoader)
            independent = [
                (f"jobs.{j}.steps[{i}]", s["uses"])
                for j, job in obj["jobs"].items()
                for i, s in enumerate(job.get("steps", []))
                if isinstance(s, dict)
                and re.fullmatch(
                    r"actions/(?:upload-artifact(?:/merge)?|download-artifact|cache(?:/save|/restore)?)@.+",
                    s.get("uses", ""),
                    re.I,
                )
            ]
            check(sorted(lexical) == sorted(independent), "UTF-8 BOM")
            diff["inputs"] += 1
            diff["positions"] += len(lexical)
        diff["original_direct"] += bool(oldsites)
        diff["new_direct"] += bool(lexical)
        diff["original_positions"] += len(oldsites)
        diff["new_positions"] += len(lexical)
        if prior["error"]:
            failure[
                prior["error"]
                + " -> "
                + (
                    "flat"
                    if cases[k]["snapshot"]["status"] == "flat"
                    else cases[k]["snapshot"]["error"]
                )
            ] += 1
        for i, n in enumerate(c["nodes"]):
            kind = "primary" if i == 0 else n["kind"]
            allnodes[kind] += 1
            seen[kind].add((n["repo"], n["commit"], n["path"]))
            contents[kind].add(n["sha"])
            if kind == "action":
                engines[n["engine"]] += 1
            if n["parse"] != "ok":
                syntax[kind + "/" + n["parse"]] += 1
        direct_sources = {e["src"] for e in c["edges"] if is_target(e)}
        for scope in ("pinned", "snapshot"):
            ids = available(c, scope == "pinned")
            has = direct_sources & ids
            layers = set("root" if not i else c["nodes"][i]["kind"] for i in has)
            label = (
                "root"
                if "root" in layers
                else "workflow"
                if "workflow" in layers
                else "composite"
                if "action" in layers
                else "not_observed"
            )
            structures[scope][label] += 1
            if has:
                reached[scope][label + "/" + cases[k][scope]["status"]] += 1
            if label == "composite":
                check(
                    all(c["nodes"][i].get("engine") == "composite" for i in has),
                    "composite",
                )
        for kind in ("workflow", "action"):
            edges = [e for e in c["edges"] if e["kind"] == kind]
            if edges:
                requests[kind + "/roots"] += 1
                if any(
                    e["status"] not in ("ok", "container", "dockerfile-only")
                    for e in edges
                ):
                    requests[kind + "/roots_with_gap"] += 1
            for e in edges:
                origin = "primary" if not e["src"] else "nested"
                requests[
                    "/".join(
                        (
                            kind,
                            origin,
                            e.get("mode", "other"),
                            e.get("how", "other"),
                            e["status"],
                        )
                    )
                ] += 1
        used = {}
        for arm in ("base", "pinned", "snapshot"):
            r = cases[k][arm]
            owner = r.get("reuse", arm)
            if owner not in used:
                d = paired / k / owner
                check(digest(d / "input.yml") == source["sha"], "source")
                if r["status"] == "flat":
                    check(
                        digest(d / "model.smv") == r["model"]
                        and digest(d / "model.smv.map.json") == r["mapping"],
                        "model",
                    )
                used[owner] = (
                    coverage(d / "model.smv.map.json")
                    if r["status"] == "flat"
                    else None
                )
            m = used[owner]
            grades = []
            for loc, ref in lexical:
                action = ref.split("@")[0].lower().split("/", 1)[1]
                grade = check_position(dict(action=action, src=loc), m)
                grades.append(grade)
                models[arm + "/positions"][grade] += 1
            models[arm + "/inputs"][group(grades)] += 1
            if arm == "base" and oldsites:
                check(group(grades) == prior["group"], "old groups")
            if arm == "snapshot" and r.get("error") == "other":
                message = (paired / k / owner / "compile.log").read_text()
                missing[
                    "input-type" if "inputの型が一致しません" in message else "other"
                ] += 1
    auxiliary = read(store / "resolved-support.json")
    for row in auxiliary:
        extra[row["kind"] + "/" + row["status"]] += 1
        if row["status"] == "ok":
            check(digest(store / "blobs" / row["sha"]) == row["sha"], "support")
            seen["support"].add((row["repo"], row["commit"], row["path"]))
            contents["support"].add(row["sha"])
    return dict(
        roots=len(data),
        counts=allnodes,
        unique_sources={k: len(v) for k, v in seen.items()},
        unique_contents={k: len(v) for k, v in contents.items()},
        syntax=syntax,
        engines=engines,
        edges=requests,
        source_files=extra,
        lexical=diff,
        by_discovery=structures,
        discovery_model_status=reached,
        primary_positions=models,
        first_errors=failure,
        remaining_other=missing,
        paired_summary=digest(paired / "summary.json"),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for key in ("store", "base", "paired", "out"):
        p.add_argument(key, type=Path)
    a = p.parse_args()
    out = analyze(a.store, a.base, a.paired)
    write(a.out, out)
    print(out["lexical"], out["by_discovery"], out["primary_positions"])
