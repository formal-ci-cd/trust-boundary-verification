"""Read only the 95 fixed sites. Preserve a position-level table outside Git."""

from collections import Counter, defaultdict
from pathlib import Path
import argparse, csv, re
import yaml
from measure import V, read, write, check, digest


def classify(j, step, path):
    exprs = re.findall(r"\$\{\{\s*([^}]+?)\s*\}\}", path)
    if not exprs:
        if re.match(r"^[A-Za-z]:[\\/]", path):
            return "drive"
        if any(".." in q.split("/") for q in path.splitlines()):
            return "parent"
        return "no-expression"
    output = re.fullmatch(
        r"\s*\$\{\{\s*steps\.([\w-]+)\.outputs\.([\w-]+)\s*\}\}\s*", path
    )
    env = re.fullmatch(r"\s*\$\{\{\s*env\.([\w-]+)\s*\}\}\s*", path)
    if output or env:
        for prior in j["steps"][:step]:
            if output and prior.get("id") != output[1]:
                continue
            slot = output[2] if output else env[1]
            match = re.fullmatch(
                r'echo\s+"'
                + re.escape(slot)
                + r'=\$\((yarn cache dir|yarn config get cacheFolder|npm config get cache|composer config cache-files-dir|pnpm store path(?: --silent)?)\)"\s*>>\s*["$}{]*(GITHUB_OUTPUT|GITHUB_ENV)[}"]*',
                prior.get("run", "").strip(),
            )
            if match and match[2] == ("GITHUB_OUTPUT" if output else "GITHUB_ENV"):
                return "directory-" + match[1].split()[0]
    for kind in ["join", "steps", "needs", "env", "inputs", "github", "matrix"]:
        if any(e.startswith((kind + ".", kind + "(")) for e in exprs):
            return kind
    return "other"


def main(dataset, work):
    graph = read(dataset / "resolved.json")
    check(
        digest(dataset / "resolved.json")
        == read(V / "v71/lock.json")["entries"]["resolved.json"],
        "graph",
    )
    rows = read(work / "focus.json")
    check(len({(r["key"], r["edge"]) for r in rows}) == len(rows) == 95, "positions")
    counts = defaultdict(Counter)
    groups = defaultdict(Counter)
    by_source = defaultdict(Counter)
    distinct = defaultdict(set)
    lines = []
    for r in rows:
        c = graph[r["key"]]
        e = c["edges"][r["edge"]]
        source = c["nodes"][e["src"]]["sha"]
        p = dataset / "blobs" / source
        check(digest(p) == source, "blob")
        doc = yaml.load(p.read_bytes(), Loader=yaml.CBaseLoader)
        job, ix = re.fullmatch(r"jobs\.(.+)\.steps\[(\d+)\]", e["site"]).groups()
        job = doc["jobs"][job]
        step = job["steps"][int(ix)]
        check(step["uses"] == e["ref"], "step origin")
        kind = classify(job, int(ix), step["with"]["path"])
        tag = kind.split("-")[0] if kind.startswith("directory-") else kind
        counts[kind]["total"] += 1
        origin = (
            "static"
            if r["grade"]["static"] == "all"
            else "query"
            if r["grade"]["query"] == "all"
            else "remaining"
        )
        by_source[origin][r["action"]] += 1
        distinct[origin].add(r["key"])
        if origin == "query":
            check(
                "cache-directory-query" in r["diagnostics"]["query"],
                "missing assumption label",
            )
        for mode, value in r["grade"].items():
            counts[kind][mode + "/" + value] += 1
            groups[tag][mode + "/" + value] += 1
        lines.append(
            dict(
                key=r["key"],
                edge=r["edge"],
                layer=r["layer"],
                action=r["action"],
                category=kind,
                **r["grade"],
                query_diagnosis="cache-directory-query" in r["diagnostics"]["query"],
            )
        )
    out = work / "positions.csv"
    if not out.exists():
        with out.open("x") as f:
            writer = csv.DictWriter(f, fieldnames=list(lines[0]))
            writer.writeheader()
            writer.writerows(lines)
    with out.open() as f:
        check(
            list(csv.DictReader(f))
            == [{k: str(v) for k, v in r.items()} for r in lines],
            "table",
        )
    obj = dict(
        by_origin=by_source,
        inputs={n: len(v) for n, v in distinct.items()},
        categories=counts,
        groups=groups,
        table=digest(out),
        focus=digest(work / "focus.json"),
    )
    if not (work / "classification.json").exists():
        write(work / "classification.json", obj)
    check(read(work / "classification.json") == obj, "classification")
    for k, v in counts.items():
        print(k, v["total"], v["static/all"], v["query/all"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ["dataset", "work"]:
        p.add_argument(name, type=Path)
    a = p.parse_args()
    main(a.dataset, a.work)
