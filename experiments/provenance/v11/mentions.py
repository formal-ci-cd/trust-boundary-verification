"""Count literal, potentially path-shaped words in subsequent run/with fields only."""

import json
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from members import SETS, check, lines, read, sha

# isort: split
from cohort import objects
from cohorts import convert

WORD = re.compile(
    r'(?<![^\s"\'=:])(?:\./)?([a-zA-Z0-9_.-]+(?:/[a-zA-Z0-9_.-]+)+|[a-zA-Z0-9_.-]+)(?=$|[\s"\',;:])'
)


def classify(base, values):
    if not (base == "/workspace" or base.startswith("/workspace/")):
        return "external"
    if values is None:
        return "unmapped"
    n, raw = values
    if not n:
        return "last"
    words = {
        p
        for line in raw
        for p in WORD.findall(re.sub(r"\$\{\{.*?\}\}", "*", line))
        if not p.startswith("-") and not any(z in (".", "..") for z in p.split("/"))
    }
    if base == "/workspace":
        return "workspace-root"
    rel = base[len("/workspace/") :]
    if any(p.startswith(rel + "/") for p in words):
        return "descendant"
    if rel in words:
        return "same"
    return "no-match"


def main(binary, v6, roll, d):
    for text, want in [
        ("cat ./out/sample", "descendant"),
        ("cat other/out/x", "no-match"),
        ("cat out", "same"),
        ("path=out/file", "descendant"),
        ("cat out/*.jar", "no-match"),
        ("cat out/../here", "no-match"),
        ('cat "out/a.dat"', "descendant"),
        ("cat $X/out/x", "no-match"),
    ]:
        check(classify("/workspace/out", (1, [text])) == want, "lexical check")
    subjects = read(d / "index.json")
    examples = []
    for g in ("dev", "confirm"):
        src = roll / "bench" / g
        check(sha(binary) == read(src / "inputs.json")["compiler"], "compiler")
        rows = lines(src / "reports.jsonl")
        folder = Path(SETS[g][1]) if g == "dev" else v6 / SETS[g][1]
        for r in subjects:
            if g != r["group"] or not r["objects"]:
                continue
            i = r["id"]
            f = folder / (rows[i]["input"] + ".yml")
            check(sha(f) == f.stem, "source")
            examples.append((r, f, src / "object" / f"{i}.smv"))
    check(len(examples) == 92, "sample")
    data = "".join(json.dumps({"path": str(f)}) + "\n" for _, f, _ in examples)
    nodes = subprocess.run(
        ["ruby", Path(__file__).with_suffix(".rb")],
        input=data,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    totals = {}
    for (r, f, smv), n in zip(examples, nodes, strict=True):
        steps = json.loads(n)
        with tempfile.TemporaryDirectory() as p:
            wd = Path(p)
            shutil.copyfile(f, wd / "input.yml")
            _, m = convert(binary, wd, ["./input.yml"], True)
            check(
                objects.questions(m, (wd / "observed.smv").read_text())[0] == smv.read_text(),
                "base",
            )
        src = {o["id"]: o for o in m["objects"]}
        paths = set()
        media = set()
        for t in m["object_receipts"]:
            site = m["ir"]["jobs"][t["job"]]["steps"][t["step"]]["source"].split(":", 1)[-1]
            paths.add((site, t["destination"]))
            media.add("C" if src[t["object"]]["cache"] else "A")
        members = [
            a for a in m["members"] if a["object"] in {t["object"] for t in m["object_receipts"]}
        ]
        evidence = (
            "named"
            if any(a["relative_path"] for a in members)
            else "file"
            if any(a["source_file"] for a in members)
            else "region"
            if members
            else "none"
        )
        labels = {classify(dest, steps.get(site)) for site, dest in paths}
        primary = next(
            k
            for k in [
                "descendant",
                "same",
                "unmapped",
                "workspace-root",
                "external",
                "no-match",
                "last",
            ]
            if k in labels
        )
        key = r["group"] + ("-observed" if r["count"] else "-unexpressed")
        entry = totals.setdefault(
            key, {x: Counter() for x in ["primary", "multi", "material", "media"]}
        )
        entry["primary"][primary] += 1
        entry["multi"].update(labels)
        entry["material"][evidence] += 1
        entry["media"]["".join(sorted(media))] += 1
    (d / "mentions.json").write_text(json.dumps(totals, sort_keys=True, indent=2) + "\n")
    print(totals)


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), *map(Path, sys.argv[2:]))
