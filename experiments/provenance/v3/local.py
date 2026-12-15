"""Resolve missing local calls only at the original public archive commit."""

import csv
import gzip
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sample import META, digest, rank
from structure import SELECTION
from structure_v2 import plans

NAME = r"[A-Za-z0-9_][A-Za-z0-9_.-]*\.ya?ml"
LOCAL = re.compile(
    r"""^\s*uses:\s*['"]?\./\.github/workflows/(""" + NAME + r""")['"]?\s*(?:#.*)?$""", re.M
)


def select(meta, old, dest, partial=False):
    table = old / "structure/rows.jsonl"
    selected = {
        x["id"]
        for x in map(json.loads, table.read_text().splitlines())
        if x["extended"].get("reason") == "local-reference"
    }
    data = plans(old)
    if partial:
        selected = {
            r["id"]
            for r in map(json.loads, table.read_text().splitlines())
            if r["extended"].get("reason") == "external-workflow"
            and LOCAL.search(
                (
                    old / "files" / (data[r["id"]]["files"][data[r["id"]]["primary"]] + ".yml")
                ).read_text()
            )
        }
        if selected != {388}:
            raise ValueError("unexpected follow-up cohort")
    if (
        (not partial and len(selected) != 8)
        or digest(meta / "selection.json") != SELECTION
        or digest(meta / "workflows.csv.gz", "md5") != META
    ):
        raise ValueError("wrong cohort")
    records = json.loads((meta / "selection.json").read_text())["sample"]
    names = {records[i]["rank"]: i for i in selected}
    hits = {}
    repo = None
    with gzip.open(meta / "workflows.csv.gz", "rt", newline="") as f:
        for row in csv.DictReader(f):
            if row["repository"] != repo:
                repo = row["repository"]
                i = names.get(rank(repo))
            if i is None or row["git_change_type"] == "D":
                continue
            if row["file_path"] != data[i]["primary"] or row["file_hash"] != records[i]["sha256"]:
                continue
            sha = row["commit_hash"]
            if not re.fullmatch("[a-f0-9]{40}", sha) or not re.fullmatch(
                "[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+", repo
            ):
                raise ValueError("invalid metadata")
            if any(v in (".", "..") for v in repo.split("/")):
                raise ValueError("invalid path")
            hits[i] = max(hits.get(i, ()), (int(row["committed_date"]), sha, repo))
    if set(hits) != selected:
        raise ValueError("incomplete")
    with dest.open("x") as out:
        json.dump(hits, out, sort_keys=True)


def fetch(index, old, dest):
    pinned = {
        "20d753012a184df8d6805d477fd167d87a390b1bd8282e1de9c8b9afd3fa7b65": "60fe702a48629100af96b110bd27dedba2a03ce3fd8dfed4d39f9ef8bad4f7d8",
        "96edaa11ea3aa4296b2c2ccd4f278fda7ea8b76fabc89233d95ea48099b43a08": "8e2b5cd187cd10d80e59df63fc975990b4c9482cd161170a1f1335e6a4365325",
    }
    expected = pinned.get(digest(index))
    if not expected:
        raise ValueError("unregistered input metadata")
    dest.mkdir()
    history = plans(old)
    results = []
    for idx, (_, commit, repo) in json.loads(index.read_text()).items():
        entry = history[int(idx)]
        folder = dest / idx
        folder.mkdir()
        known = {Path(k).name for k in entry["files"]}
        pending = {Path(entry["primary"]).name}
        from shutil import copyfile

        for n, key in entry["files"].items():
            source = old / "files" / (key + ".yml")
            if digest(source) != key:
                raise ValueError("local content mismatch")
            copyfile(source, folder / Path(n).name)
        visited = set()
        count = 0
        while pending:
            name = min(pending)
            pending.remove(name)
            if name in visited:
                continue
            visited.add(name)
            if name not in known:
                if not re.fullmatch(NAME, name) or len(visited) > 32:
                    raise ValueError("unexpected target")
                url = f"https://raw.githubusercontent.com/{repo}/{commit}/.github/workflows/{quote(name)}"
                p = subprocess.run(
                    [
                        "curl",
                        "-q",
                        "--proto",
                        "=https",
                        "-sS",
                        "-f",
                        "--connect-timeout",
                        "8",
                        "--max-time",
                        "30",
                        "--max-filesize",
                        "4194304",
                        "--retry",
                        "1",
                        url,
                    ],
                    capture_output=True,
                )
                if p.returncode or not p.stdout or p.stdout.lstrip().startswith(b"<"):
                    results.append(dict(id=int(idx), curl=p.returncode, status="missing"))
                    continue
                target = folder / name
                with target.open("xb") as f:
                    f.write(p.stdout)
                results.append(dict(id=int(idx), status="received", sha256=digest(target)))
                count += 1
            pending.update(LOCAL.findall((folder / name).read_text()))
        print(idx, count, flush=True)
    (dest / "sources.json").write_text(json.dumps(results, indent=2))
    if digest(dest / "sources.json") != expected:
        raise ValueError("missing or changed remote content")


if __name__ == "__main__":
    if sys.argv[1] == "partial":
        select(*map(Path, sys.argv[2:]), partial=True)
    else:
        dict(select=select, fetch=fetch)[sys.argv[1]](*map(Path, sys.argv[2:]))
