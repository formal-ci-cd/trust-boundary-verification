"""Immutable public GitHub metadata and data files. No checkout or command evaluation."""

import json, os, re, subprocess, time, threading
from datetime import datetime, timezone
from urllib.parse import quote
import requests
from roots import check, read, write, hashdata, digest

LIMIT = 4 * 1024 * 1024
REV = re.compile("[a-fA-F0-9]{40}")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def safe_path(p):
    return (
        isinstance(p, str)
        and 0 < len(p) <= 512
        and all(
            x not in ("", ".", "..")
            and re.fullmatch(r"[a-zA-Z0-9_.+-][a-zA-Z0-9_.+ -]*", x)
            and x.casefold() != ".git"
            for x in p.split("/")
        )
    )


def repository(repo):
    return bool(re.fullmatch("[a-z0-9][a-z0-9-]*/[a-z0-9_.-]+", repo)) and safe_path(
        repo
    )


def ref_target(ref, refs):
    if REV.fullmatch(ref):
        return "commit", ref.lower()
    for label, k in [("tag", "refs/tags/"), ("branch", "refs/heads/")]:
        name = k + ref
        if name in refs:
            return label, refs.get(name + "^{}", refs[name])
    return "no-ref", None


def split_target(kind, use, origin, root):
    if not isinstance(use, str) or not use or "${{" in use:
        return None
    if use.startswith("$/"):
        repo, commit = origin
        path = use[2:].rstrip("/") if kind == "action" else use[2:]
        if not path:
            return None
        ref = commit
        mode = "self"
    elif use.startswith("./"):
        repo, commit = origin if kind == "workflow" else root
        path = use[2:].rstrip("/") if kind == "action" else use[2:]
        ref = commit
        mode = "local" if kind == "workflow" else "workspace-candidate"
    elif use.count("@") == 1:
        loc, ref = use.split("@")
        bits = loc.split("/")
        if len(bits) < 2 or not safe_path(ref):
            return None
        repo = "/".join(bits[:2]).lower()
        path = "/".join(bits[2:])
        mode = "external"
    else:
        return None
    if not repository(repo) or (path and not safe_path(path)):
        return None
    if kind == "workflow" and not re.fullmatch(
        r"\.github/workflows/[^/]+\.ya?ml", path
    ):
        return None
    return repo, ref, path, mode


class Store:
    def __init__(self, folder, offline=False):
        self.root = folder
        self.offline = offline
        self.thread = threading.local()
        self.locks = [threading.Lock() for _ in range(1531)]
        for name in ("refs", "blobs", "requests"):
            if not offline:
                (folder / name).mkdir(parents=True, exist_ok=True)

    def _cached(self, area, identifier, fetch):
        token = hashdata(json.dumps(identifier).encode())
        p = self.root / area / (token + ".json")
        with self.locks[int(token[:8], 16) % len(self.locks)]:
            if p.exists():
                rec = read(p)
                check(rec["identifier"] == identifier, "cache key")
                return rec["value"]
            if self.offline:
                raise ValueError("missing lock " + token)
            value = fetch()
            write(p, dict(identifier=identifier, value=value, fetched=now()))
            return value

    def freeze(self, repo, ref):
        check(repository(repo) and safe_path(ref), "invalid ref")
        if REV.fullmatch(ref):
            return "commit", ref.lower()

        def fetch():
            env = dict(
                PATH="/usr/bin:/bin",
                HOME="/nonexistent",
                GIT_CONFIG_GLOBAL="/dev/null",
                GIT_CONFIG_NOSYSTEM="1",
                GIT_TERMINAL_PROMPT="0",
                LANG="C",
            )
            for i in range(3):
                try:
                    r = subprocess.run(
                        [
                            "git",
                            "-c",
                            "credential.helper=",
                            "-c",
                            "http.followRedirects=false",
                            "ls-remote",
                            "--heads",
                            "--tags",
                            "https://github.com/" + repo + ".git",
                        ],
                        env=env,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,
                        timeout=35,
                    )
                    if r.returncode == 0:
                        return {
                            "status": "ok",
                            "refs": {
                                v: k
                                for k, v in (
                                    s.split("\t", 1)
                                    for s in r.stdout.decode(
                                        errors="replace"
                                    ).splitlines()
                                    if "\t" in s
                                )
                                if REV.fullmatch(k)
                            },
                        }
                except subprocess.TimeoutExpired:
                    pass
                time.sleep(2**i)
            return {"status": "unavailable"}

        data = self._cached("refs", repo, fetch)
        if data["status"] != "ok":
            return "repo-unavailable", None
        return ref_target(ref, data["refs"])

    def file(self, repo, commit, path, limit=LIMIT):
        check(
            repository(repo) and REV.fullmatch(commit) and safe_path(path),
            "invalid coordinate",
        )
        url = (
            "https://raw.githubusercontent.com/"
            + repo
            + "/"
            + commit
            + "/"
            + quote(path, safe="/")
        )

        def fetch():
            if not hasattr(self.thread, "session"):
                s = requests.Session()
                s.trust_env = False
                s.headers.update({"User-Agent": "workflow-yaml-structure-research/1"})
                self.thread.session = s
            cause = "transport"
            for i in range(3):
                try:
                    with self.thread.session.get(
                        url, timeout=(7, 25), stream=True, allow_redirects=False
                    ) as r:
                        if r.status_code == 200:
                            buf = bytearray()
                            for part in r.iter_content(65536):
                                buf.extend(part)
                                if len(buf) > limit:
                                    return dict(status="too-large")
                            if b"\x00" in buf:
                                return dict(status="nontext")
                            h = hashdata(buf)
                            blob = self.root / "blobs" / h
                            # Atomic publication also for identical bodies at different URLs.
                            tmp = blob.with_suffix(
                                "." + str(threading.get_ident()) + ".part"
                            )
                            tmp.write_bytes(buf)
                            os.replace(tmp, blob)
                            return dict(status="ok", sha=h, size=len(buf))
                        cause = "http-" + str(r.status_code)
                        if r.status_code < 500 and r.status_code != 429:
                            return dict(status=cause)
                        if r.status_code == 429:
                            return dict(status=cause)
                except requests.RequestException:
                    pass
                time.sleep(2**i)
            return dict(status=cause)

        data = self._cached(
            "requests",
            [repo, commit, path] + ([limit] if limit != LIMIT else []),
            fetch,
        )
        if data["status"] == "ok":
            check(digest(self.root / "blobs" / data["sha"]) == data["sha"], "blob")
        return data
