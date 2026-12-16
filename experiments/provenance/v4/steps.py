"""Describe run-step operations and setup switches without inferring runtime effects."""

import json
import sys
import tempfile
from pathlib import Path

from cohort import digest, lines, load, reconstruct, require, translate


def facets(ops):
    kinds = {op["kind"] for op in ops}

    def walk(block):
        for instruction in block:
            if isinstance(instruction, str):
                kinds.add(instruction)
                continue
            for k, v in instruction.items():
                kinds.add(k)
                if k == "Branch":
                    for side in ("yes", "no"):
                        walk(v[side])

    for op in ops:
        if op["kind"] == "Program":
            walk(op["program"]["instructions"])
    flags = set()
    for tag, keys in {
        "generate": ["Write", "WriteIfAbsent"],
        "copy": ["Copy"],
        "remove": ["Remove"],
        "read": ["Read", "Digest", "Observe", "ObserveExisting", "AssertFile", "AssertRegex"],
        "branch": ["Branch"],
        "emit": ["Output", "Environment", "Display"],
        "opaque": ["Opaque", "Unsupported"],
    }.items():
        if kinds.intersection(keys):
            flags.add(tag)
    return flags


def setup(x, extra, meta):
    if x["ref"] not in meta:
        return "unresolved"
    c = meta[x["ref"]]["cache"]
    if "cache" not in c:
        return "no-cache-input"
    if x["mode"] != "default":
        return x["mode"]
    if c["cache"] == "true":
        return "default-true"
    if c.get("package-manager-cache") == "true" and not extra["auto"]:
        return "auto-switch"
    return "default-off-or-empty"


def main(binary, root, aux, metadata, target):
    v = Path("outputs/provenance-v3")
    prev = lines(v / "accepted/rows.jsonl")
    rows = lines(root / "rows.jsonl")
    marks = lines(aux)
    meta = load(metadata)
    require(
        len(rows) == len(marks) == 500 and digest(binary) == load(root / "pins.json")["new"],
        "cohort",
    )
    with target.open("x") as db:
        for i, files, name, _ in reconstruct(Path("outputs/provenance-v2"), v):
            require(i == rows[i]["id"] == marks[i]["id"], "source order")
            row = rows[i]["after"]
            direct = marks[i]["runs"]
            paths = marks[i]["paths"]
            sites = []
            for x in row["sites"]:
                extra = paths[x["src"]]
                if x["action"].startswith("setup-"):
                    extra["surface"] = setup(x, extra, meta)
                sites.append(dict(x, **extra))
            steps = {}
            if direct and row["status"] == "converted":
                with tempfile.TemporaryDirectory() as td:
                    d = Path(td)
                    for n, f in files.items():
                        (d / n).write_bytes(f.read_bytes())
                    m, raw = translate(binary, d, name, prev[i])
                    require(digest_text(raw) == row["sha"], "changed compiler output")
                    for j in m["ir"]["jobs"]:
                        for step in j["steps"]:
                            src = step["source"].removeprefix("./")
                            if src.startswith(name + ":"):
                                key = src[len(name) + 1 :]
                                if key in direct:
                                    steps.setdefault(key, []).append(facets(step["operations"]))
            for key, entry in direct.items():
                copies = steps.get(key, [])
                entry.update(
                    n=len(copies),
                    any=sorted(set().union(*copies)),
                    all=sorted(set.intersection(*copies)) if copies else [],
                    status="linked"
                    if copies
                    else "unlinked"
                    if row["status"] == "converted"
                    else "rejected",
                )
            print(json.dumps({"id": i, "runs": direct, "sites": sites}), file=db, flush=True)


def digest_text(text):
    import hashlib

    return hashlib.sha256(text.encode()).hexdigest()


if __name__ == "__main__":
    main(*(Path(x).resolve() for x in sys.argv[1:]))
