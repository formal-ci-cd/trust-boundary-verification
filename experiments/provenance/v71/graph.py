"""Build a per-root graph, deduplicating reads while retaining each literal call site."""

import argparse, yaml, collections
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from workspaces import resolve_workspace
from roots import check, read, write, digest, hashdata
from sources import Store, split_target, safe_path, REV

DIRECT = {
    "actions/upload-artifact",
    "actions/download-artifact",
    "actions/upload-artifact/merge",
    "actions/cache",
    "actions/cache/save",
    "actions/cache/restore",
}


def parse(raw):
    try:
        doc = yaml.load(raw, Loader=yaml.CBaseLoader)
    except (yaml.YAMLError, ValueError, RecursionError):
        return {}, "parse-error"
    if not isinstance(doc, dict):
        return {}, "not-mapping"
    return doc, "ok"


def steps(doc, kind):
    if kind == "workflow":
        jobs = doc.get("jobs")
        if not isinstance(jobs, dict):
            return
        for name, j in jobs.items():
            if not isinstance(j, dict):
                continue
            loc = "jobs." + str(name)
            if "uses" in j:
                yield loc, "workflow", j["uses"]
            sub = j.get("steps")
            if not isinstance(sub, list):
                continue
            for i, s in enumerate(sub):
                if not isinstance(s, dict):
                    continue
                if "uses" in s:
                    yield f"{loc}.steps[{i}]", "action", s["uses"]
    elif kind == "action":
        runs = doc.get("runs")
        if (
            not isinstance(runs, dict)
            or runs.get("using") != "composite"
            or not isinstance(runs.get("steps"), list)
        ):
            return
        for i, s in enumerate(runs["steps"]):
            if isinstance(s, dict) and "uses" in s:
                yield f"runs.steps[{i}]", "action", s["uses"]


def resolve(store, req):
    repo, ref, path, kind = req
    strategy, rev = store.freeze(repo, ref)
    data = dict(repo=repo, ref=ref, how=strategy, commit=rev)
    if not rev:
        return dict(**data, status=strategy)
    files = (
        [path]
        if kind != "action"
        else [f"{path}/action.{x}".lstrip("/") for x in ("yml", "yaml")]
    )
    for p in files:
        out = store.file(repo, rev, p)
        if out["status"] != "http-404":
            break
    if kind == "action" and out["status"] == "http-404":
        docker = f"{path}/Dockerfile".lstrip("/")
        alternate = store.file(repo, rev, docker)
        if alternate["status"] == "ok":
            return dict(
                **data, path=docker, status="dockerfile-only", sha=alternate["sha"]
            )
    return dict(**data, path=p, **out)


def root_node(store, baseline, k, r):
    raw = (baseline / "base" / k / "input.yml").read_bytes()
    check(
        hashdata(raw) == r["sha"]
        and REV.fullmatch(r["commit"])
        and safe_path(r["path"]),
        "primary",
    )
    p = store.root / "blobs" / r["sha"]
    if not store.offline and not p.exists():
        p.write_bytes(raw)
    check(digest(p) == r["sha"], "primary content")
    return dict(
        kind="workflow",
        repo=r["repo"],
        commit=r["commit"],
        path=r["path"],
        sha=r["sha"],
        depth=0,
    )


def id_of(n):
    return (n["repo"], n["commit"], n["path"], n["kind"])


def collect(store, roots, baseline, full, workers):
    cases = {
        k: dict(nodes=[root_node(store, baseline, k, r)], edges=[])
        for k, r in roots.items()
    }
    known = {k: {id_of(x["nodes"][0]): 0} for k, x in cases.items()}
    layers = [(k, 0) for k in cases]
    with ThreadPoolExecutor(workers) as pool:
        while layers:
            tasks = collections.defaultdict(list)
            for k, i in layers:
                c = cases[k]
                n = c["nodes"][i]
                root = c["nodes"][0]
                doc, n["parse"] = parse((store.root / "blobs" / n["sha"]).read_bytes())
                if n["kind"] == "action":
                    runs = doc.get("runs")
                    n["engine"] = (
                        str(
                            runs.get(
                                "using", "plugin" if "plugin" in runs else "unknown"
                            )
                        )
                        if isinstance(runs, dict)
                        else "unknown"
                    )
                for loc, kind, use in steps(doc, n["kind"]):
                    if kind == "action" and not full:
                        continue
                    link = dict(
                        src=i,
                        site=loc,
                        kind=kind,
                        ref=use if isinstance(use, str) else "",
                        status="unsupported",
                    )
                    c["edges"].append(link)
                    if link["ref"].startswith("docker://"):
                        link["status"] = "container"
                        continue
                    target = split_target(
                        kind,
                        use,
                        (n["repo"], n["commit"]),
                        (root["repo"], root["commit"]),
                    )
                    if not target:
                        continue
                    if target[3] == "workspace-candidate" and n["kind"] == "workflow":
                        target = resolve_workspace(store, doc, loc, root, target)
                    repo, ref, path, mode = target
                    link["mode"] = mode
                    if n["depth"] >= 16:
                        link["status"] = "depth-limit"
                        continue
                    tasks[repo, ref, path, kind].append((k, link))
            requests = sorted(tasks, key=lambda t: (t[-1] != "workflow", t))
            print("layer", len(layers), "distinct requests", len(requests), flush=True)
            layers = []
            for req, result in zip(
                requests, pool.map(lambda q: resolve(store, q), requests), strict=True
            ):
                for k, e in tasks[req]:
                    e.update(status=result["status"], how=result["how"])
                    if result["status"] == "dockerfile-only":
                        e["auxiliary"] = {
                            field: result[field]
                            for field in ["path", "repo", "commit", "sha"]
                        }
                    if result["status"] != "ok":
                        continue
                    c = cases[k]
                    node = {k: result[k] for k in ("path", "repo", "commit", "sha")}
                    node.update(kind=e["kind"], depth=c["nodes"][e["src"]]["depth"] + 1)
                    key = id_of(node)
                    if key not in known[k]:
                        idx = len(c["nodes"])
                        if idx >= 512:
                            e["status"] = "node-limit"
                            continue
                        known[k][key] = idx
                        c["nodes"].append(node)
                        layers.append((k, idx))
                    e["dst"] = known[k][key]
    return cases


def stats(data):
    return {
        kind: dict(
            collections.Counter(
                e["status"]
                for c in data.values()
                for e in c["edges"]
                if e["kind"] == kind
            )
        )
        for kind in ("workflow", "action")
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("folder", "baseline", "output"):
        p.add_argument(k, type=Path)
    p.add_argument("--full", action="store_true")
    p.add_argument("--audit", action="store_true")
    p.add_argument("--workers", type=int, default=5)
    a = p.parse_args()
    result = collect(
        Store(a.folder, a.audit),
        read(a.folder / "roots.json"),
        a.baseline,
        a.full,
        a.workers,
    )
    if not a.audit:
        write(a.output, result)
    check(result == read(a.output), "replay")
    print(stats(result), flush=True)
