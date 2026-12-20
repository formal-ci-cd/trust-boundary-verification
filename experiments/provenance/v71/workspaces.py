"""Candidate checkout locations, not evidence of any checkout actually running."""

import re, configparser, requests
from urllib.parse import quote
from sources import safe_path, repository, REV


def submodule(store, repo, commit, path):
    if not safe_path(path) or not repository(repo) or not REV.fullmatch(commit):
        return None
    meta = store.file(repo, commit, ".gitmodules")
    if meta["status"] != "ok":
        return None
    conf = configparser.RawConfigParser(strict=False)
    try:
        conf.read_string((store.root / "blobs" / meta["sha"]).read_text())
    except (UnicodeError, configparser.Error):
        return None
    prefixes = [
        conf.get(n, "path", fallback="").strip('"').strip("/") for n in conf.sections()
    ]
    for prefix in prefixes:
        if not safe_path(prefix) or not (
            path == prefix or path.startswith(prefix + "/")
        ):
            continue

        def fetch():
            s = requests.Session()
            s.trust_env = False
            try:
                with s.get(
                    f"https://api.github.com/repos/{repo}/contents/{quote(prefix)}",
                    params={"ref": commit},
                    allow_redirects=False,
                    timeout=12,
                ) as r:
                    if r.status_code != 200:
                        return dict(status="http-" + str(r.status_code))
                    v = r.json()
                    if isinstance(v, dict) and v.get("type") == "submodule":
                        match = re.fullmatch(
                            r"(?:https://github\.com/|git@github\.com:)([^/]+/[^/]+?)(?:\.git)?",
                            v.get("submodule_git_url") or "",
                        )
                        sha = v.get("sha", "")
                        if (
                            match
                            and repository(match[1].lower())
                            and REV.fullmatch(sha)
                        ):
                            return dict(status="ok", repo=match[1].lower(), commit=sha)
            except (requests.RequestException, ValueError):
                return dict(status="transport")
            return dict(status="unknown")

        v = store._cached("requests", ["submodule", repo, commit, prefix], fetch)
        if v["status"] == "ok":
            return (
                v["repo"],
                v["commit"],
                path[len(prefix) :].lstrip("/"),
                "submodule-candidate",
            )
    return None


def resolve_workspace(store, doc, loc, root, target):
    match = re.fullmatch(r"jobs\.(.+)\.steps\[(\d+)\]", loc)
    if not match:
        return target
    original = target[2]
    for step in reversed(doc["jobs"][match[1]]["steps"][: int(match[2])]):
        if not isinstance(step, dict) or not str(
            step.get("uses", "")
        ).lower().startswith("actions/checkout@"):
            continue
        opts = step.get("with") or {}
        if not isinstance(opts, dict):
            continue
        prefix = str(opts.get("path", "")).removeprefix("./").rstrip("/")
        if prefix and not safe_path(prefix):
            continue
        if prefix and not (original == prefix or original.startswith(prefix + "/")):
            continue
        path = original[len(prefix) :].lstrip("/")
        name = str(opts.get("repository", root["repo"])).lower()
        if name == "${{ github.repository }}":
            name = root["repo"]
        if not repository(name):
            return target
        ref = opts.get("ref")
        if not ref:
            if name != root["repo"]:
                return target
            ref = root["commit"]
        if not isinstance(ref, str) or not safe_path(ref):
            return target
        if str(opts.get("submodules", "")).lower() in (
            "true",
            "recursive",
        ) and REV.fullmatch(ref):
            sub = submodule(store, name, ref, path)
            if sub:
                return sub
        return (
            name,
            ref,
            path,
            "checkout-candidate"
            if prefix or name != root["repo"] or ref != root["commit"]
            else target[3],
        )
    return target
