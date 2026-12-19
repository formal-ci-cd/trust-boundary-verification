"""Offline three-job regression. Run from the project root. No workflow runs."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path("experiments/provenance/v35").resolve()))
from measure import assess, digest, named, read, recipes, require, write

SOURCE = """on: push
jobs:
  produce:
    runs-on: ubuntu-latest
    steps:
      - run: make
      - uses: actions/upload-artifact@v4
        with: {name: first, path: out/pkg}
  relay:
    needs: produce
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v4
        with: {name: first, path: dest}
      - uses: actions/upload-artifact@v4
        with: {name: second, path: dest/}
  third:
    needs: relay
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v4
        with: {name: second, path: final}
"""

ROOT = {"upload_file_roots": [{"job": 0, "step": 1, "path": "/workspace/out/pkg"}]}


def case(a, mode, expand, supply):
    label = f"{mode}-{int(expand)}-{int(supply)}"
    d = a.out / label
    model = d / "model.smv"
    flags = ["--trace-member-receipts", "--trace-object-receipts"]
    if expand:
        flags.append("--track-received-paths")
    if supply:
        flags.append("--assume-upload-input")
    if mode == "branch":
        flags.append("--branch-upload-kind")
    if mode == "file":
        flags.extend(["--scenario", "types.json"])
    cmd = ["compile", "input.yml", "--output", model.name, *flags]
    if not a.audit:
        d.mkdir()
        (d / "input.yml").write_text(SOURCE)
        write(d / "types.json", ROOT)
        write(d / "args.json", cmd)
        proc = named.run_process([a.binary.resolve(), *cmd], d, d / "build.log", None, 60)
        require(proc["exit"] == 0, label)
    require((d / "input.yml").read_text() == SOURCE, "fixture")
    require(read(d / "types.json") == ROOT and read(d / "args.json") == cmd, "args")
    mp = d / "model.smv.map.json"
    m = read(mp)
    objects = m["object_receipts"]
    require(len(objects) == 2, "object sites")
    queries = {"initial": "TRUE", "done": "pc_j2 = done"}
    for i, dest in enumerate(["dest", "final"]):
        [r] = [r for r in objects if r["object"] == f"object_{i}"]
        require(
            r["destination"] == f"/workspace/{dest}" and r["job"] == i+1 and r["step"] == 0,
            "site",
        )
        queries[f"receipt{i}"] = r["received"]
        queries[f"saved{i}"] = r["object"]
        for member in m.get("member_receipts", []):
            if member["object"] != r["object"]:
                continue
            require(
                member["destination"] == f"/workspace/{dest}/pkg"
                and member["relative_path"] == "pkg" and member["job"] == i+1 and member["step"] == 0,
                "member site",
            )
            require(f"member{i}" not in queries, "unique member")
            queries[f"member{i}"] = member["received"]
    choices = m.get("upload_kind_conditions", {})
    if choices:
        name = choices["object_0"]
        queries["regular"] = f"({name} & {queries['receipt0']})"
        queries["other"] = f"(!{name} & {queries['receipt0']})"
        queries["relay_regular"] = f"({name} & {queries['receipt1']})"
        for i in range(2):
            if f"member{i}" in queries:
                queries[f"unexpected{i}"] = f"(!{name} & {queries[f'member{i}']})"
    answers = {}
    for method in ("sat", "backward"):
        t = d / method
        if not a.audit:
            t.mkdir()
            write(t / "row.json", named.check(t, model, queries, method, 24, 90, True))
        recipes.parse((t / "commands").read_text(), queries.keys(), 24 if method == "sat" else 0, True)
        answers[method] = assess.verify_direct(t, model, queries, True)
    v = answers["sat"]
    require(v == answers["backward"] and "unknown" not in v.values(), "undecided")
    require(v["initial"] == v["receipt0"] == "reach", "first receipt")
    for i in range(2):
        v.setdefault(f"member{i}", "unexpressed")
    if mode == "file":
        require(v["member0"] == v["member1"] == "reach", "explicit control")
    if choices:
        require(v["regular"] == v["other"] == "reach", "both alternatives")
        require(all(val == "unreachable" for k,val in v.items() if k.startswith("unexpected")), "leak")
    print(label, v["saved1"], v["receipt1"], v["member1"], flush=True)
    return label, {"model": digest(model), "mapping": digest(mp), "answers": v}


def main(a):
    if not a.audit:
        a.out.mkdir()
    table = dict(
        case(a, mode, expand, supply)
        for supply in (False, True)
        for mode in ("default", "file", "branch")
        for expand in (False, True)
    )
    require(len(table) == 12, "cells")
    if not a.audit:
        write(a.out / "summary.json", table)
    require(table == read(a.out / "summary.json"), "summary")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
