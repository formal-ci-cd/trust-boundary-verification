"""Reconstruct an immutable teaching corpus. No user YAML or paths are accepted."""

from pathlib import Path
import sys, re, json
from collections import Counter

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v101"))
from stages import read, digest, require, emit, unpack, sha, NAMES

SECTIONS = ("base", "revision", "jobs")
BUILD = "cd8538269eb299ba6f36e4cc26bf6f30ce420c96a9294fd21514ec647bf01119"
ORIGINAL = "0a8eb7054b8a74fdc8a4920da38d843f081b19f8f3c769c3e04523d36a5e0e45"
PRESENT = "make -f /dev/null --eval='example:;mkdir -p container; echo amber > container/sample.txt' example"
ABSENT = "make -f /dev/null --eval='example:;echo ready' example"


def modify(files, mode):
    require(
        mode in ("original", "prepared", "present", "absent", "literal", "no_literal"),
        "mode",
    )
    if mode == "original":
        return files.copy()
    result = files.copy()
    for n in ("source.yml", "reader.yml"):
        t = files[n].decode()
        if mode in ("literal", "no_literal"):
            t = t.replace(
                "run: make example",
                "run: "
                + (
                    "echo amber > container/sample.txt"
                    if mode == "literal"
                    else "echo ready"
                ),
            )
        if mode in ("present", "absent"):
            t = t.replace(
                "run: make example",
                "run: " + (PRESENT if mode == "present" else ABSENT),
            )
        t = re.sub(
            r"run: echo (amber|blue|green|local) > ((container|inbox)/\w+\.txt)\n",
            r"run: mkdir -p \3 && echo '\1' > \2\n",
            t,
        )
        t = t.replace("run: rm ", "run: rm -f ")
        result[n] = t.encode()
    return result


def original():
    ref = read(V / "v101/summary.json")
    require(ref["plan"] == ORIGINAL, "pin")
    plan = {}
    rows = {}
    for sec in SECTIONS:
        data, spec = unpack(sec)
        plan[sec] = spec
        for k, (files, opts) in data.items():
            require(
                k not in rows
                and {n: sha(v) for n, v in files.items()} == spec[k]["files"],
                "files",
            )
            rows[k] = (sec, files, opts, spec[k]["expected"])
    require(
        len(rows) == 7200 and sum(r[-1][2] == "reach" for r in rows.values()) == 240,
        "series",
    )
    text = json.dumps(plan, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    require(sha(text.encode()) == ORIGINAL, "plan")
    return rows


def cases(mode):
    for k, (section, f, args, e) in original().items():
        opaque = b"run: make example" in f["source.yml"]
        if mode in ("absent", "literal", "no_literal") and not opaque:
            continue
        data = modify(f, mode)
        yield (
            k,
            data,
            dict(
                section=section,
                opaque=opaque,
                opts=args,
                files={n: sha(v) for n, v in data.items()},
                expected=e,
            ),
        )


if __name__ == "__main__":
    for m in ["original", "prepared", "present", "absent", "literal", "no_literal"]:
        rows = list(cases(m))
        print(
            m,
            len(rows),
            len(set(tuple(sorted(r["files"].items())) for _, _, r in rows)),
        )
