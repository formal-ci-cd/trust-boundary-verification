"""Static candidate paths only. No shell invocation, expansion, globbing or checkout."""

import argparse, collections, re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from roots import read, write, check
from graph import parse
from workspaces import resolve_workspace
from sources import Store, safe_path

TOKENS = re.compile(
    r"""(?:\$\{\{\s*(?:github\.action_path|github\.workspace)\s*\}\}/|\$\{?GITHUB_(?:ACTION_PATH|WORKSPACE)\}?/|\./)?[\w.+-]+(?:/[\w.+-]+)*\.(?:bash|sh|ps1|py|rb|pl|js|cjs|mjs|ts|nu|cmd|bat|gradle|kts)\b""",
    re.I,
)
HASH = re.compile(r"\bhashFiles\s*\(\s*'([^']+)'\s*\)", re.I)
CFG = {
    "node-version-file",
    "go-version-file",
    "java-version-file",
    "python-version-file",
    "global-json-file",
    "cache-dependency-path",
}


def clean(s):
    if s in ("", "."):
        return ""
    while s.startswith("./"):
        s = s[2:]
    return s if safe_path(s) else None


def location(s, wd, node, root):
    m = re.match(
        r"^(?:\$\{\{\s*github\.(action_path|workspace)\s*\}\}|\$\{?GITHUB_(ACTION_PATH|WORKSPACE)\}?)/",
        s,
        re.I,
    )
    owner = root
    where = "workspace-candidate"
    if m:
        wd = ""
        if (m[1] or m[2]).lower() == "action_path":
            if node["kind"] != "action":
                return None
            owner = node
            wd = node["path"].rpartition("/")[0]
            where = "action-path"
        s = s[m.end() :]
    base = clean(wd.strip().rstrip("/") if wd.strip() != "/" else "/")
    tail = clean(s.strip())
    if base is None or not tail:
        return None
    path = "/".join(filter(None, (base, tail)))
    if not safe_path(path):
        return None
    return (owner["repo"], owner["commit"], path), where


def refs(doc, node):
    def folder(n, default):
        d = n.get("defaults")
        r = d.get("run") if isinstance(d, dict) else None
        return r.get("working-directory", default) if isinstance(r, dict) else default

    jobs = doc.get("jobs") if node["kind"] == "workflow" else {"runs": doc.get("runs")}
    if not isinstance(jobs, dict):
        return
    for j, y in jobs.items():
        if not isinstance(y, dict) or not isinstance(y.get("steps"), list):
            continue
        for i, step in enumerate(y["steps"]):
            if not isinstance(step, dict):
                continue
            site = f"{j}.steps[{i}]"
            cmd = step.get("run")
            wd = step.get("working-directory", folder(y, folder(doc, "")))
            if isinstance(cmd, str) and isinstance(wd, str):
                for l, line in enumerate(cmd.splitlines()):
                    if line.strip().startswith("#"):
                        continue
                    for m in TOKENS.finditer(line):
                        if m.start() and line[m.start() - 1] not in " \t;|&('" + chr(
                            34
                        ):
                            continue
                        if m.end() < len(line) and line[
                            m.end()
                        ] not in " \t;|&)'" + chr(34):
                            continue
                        yield site + f"/line-{l + 1}", "script", m[0], wd
            opts = step.get("with")
            if not isinstance(opts, dict):
                continue
            action = step.get("uses", "")
            if not isinstance(action, str):
                continue
            for name, val in opts.items():
                if not isinstance(val, str):
                    continue
                if name in CFG and action.startswith("actions/setup-"):
                    for token in val.splitlines():
                        if token.strip():
                            yield site + "/" + name, "setup-file", token, ""
                if name in ("key", "restore-keys") and action.startswith(
                    "actions/cache"
                ):
                    for p in HASH.findall(val):
                        yield site + "/" + name, "hash-input", p, ""


def collect(store, graph):
    tasks = collections.defaultdict(list)
    results = []
    for k, c in graph.items():
        root = c["nodes"][0]
        for i, n in enumerate(c["nodes"]):
            if n["kind"] != "workflow" and n["engine"] != "composite":
                continue
            obj, _ = parse((store.root / "blobs" / n["sha"]).read_bytes())
            for site, kind, token, wd in refs(obj, n):
                row = dict(root=k, node=i, site=site, kind=kind, status="not-static")
                results.append(row)
                loc = location(token, wd, n, root)
                if not loc:
                    continue
                target, row["context"] = loc
                if n["kind"] == "workflow" and row["context"] == "workspace-candidate":
                    repo, ref, key, mode = resolve_workspace(
                        store,
                        obj,
                        site.split("/")[0],
                        root,
                        (*target, "workspace-candidate"),
                    )
                    how, actual = store.freeze(repo, ref)
                    if not actual:
                        row.update(status=how)
                        continue
                    target = (repo, actual, key)
                    row.update(context=mode, how=how)
                row.update(zip(("repo", "commit", "path"), target))
                tasks[target].append(row)
    print("uses", len(results), "distinct candidates", len(tasks), flush=True)
    with ThreadPoolExecutor(4) as pool:
        for req, obj in zip(
            tasks, pool.map(lambda k: store.file(*k), tasks), strict=True
        ):
            if obj["status"] == "too-large":
                obj = store.file(*req, limit=16 * 1024**2)
            for row in tasks[req]:
                row.update(obj)
    return results


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument("--audit", action="store_true")
    a = p.parse_args()
    f = a.folder / "resolved-support.json"
    rows = collect(Store(a.folder, a.audit), read(a.folder / "resolved.json"))
    if not a.audit:
        write(f, rows)
    check(read(f) == rows, "support")
    print(collections.Counter((r["kind"], r["status"]) for r in rows))
