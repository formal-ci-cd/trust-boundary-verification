"""Two different keys from one workspace. No execution of user workflows."""

import json
import shutil
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from single import decode, digest, load, require

GROUPS = {
    "literal": "dist",
    "directory": "dist/",
    "glob": "dist/*.txt",
    "multi": "dist/*.txt\nlogs/*.log",
    "two": "dist/\nlogs/",
    "tmp": "/tmp/build",
    "temp-glob": "/tmp/build/*.txt",
    "home": "~/store",
    "temp-only": "/tmp/build/\n~/store/",
    "impossible": "dist/*.txt\n!dist/*.txt",
    "hidden": "dist/.file",
    "pair": "/tmp/build/*.txt\ndist/*.txt",
}
GENERATORS = {
    "opaque": "run: make all",
    "skipped": "if: false\n        run: make all",
    "checkout": "uses: actions/checkout@v4",
    "closed": "run: echo ready",
    "known": "run: echo fixed > dist/a.txt",
}


def cases():
    for shape, pattern in GROUPS.items():
        for shape2, op in GENERATORS.items():
            for mode in ["explicit", "combined"]:
                cache = "actions/cache/save" if mode == "explicit" else "actions/cache"
                path = pattern.replace("\n", "\n            ")

                def step(key, cache=cache, path=path):
                    return f"""      - uses: {cache}@v4
        with:
          key: {key}
          path: |
            {path}
"""

                generate = "      - " + op + "\n"
                save = step("alpha") + step("bravo")
                body = """on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
""" + (generate + save if mode == "explicit" else save + generate)
                must = shape2 == "known" and shape in [
                    "literal",
                    "directory",
                    "glob",
                    "multi",
                    "two",
                    "pair",
                ]
                can = must or (
                    shape2 in ["opaque", "checkout"]
                    and shape != "impossible"
                    and not (
                        shape2 == "checkout" and shape in ["tmp", "temp-glob", "home", "temp-only"]
                    )
                )
                yield (
                    f"{mode}-{shape}-{shape2}",
                    body,
                    {
                        "both": can,
                        "neither": not must,
                        "first": False,
                        "second": False,
                        "empty_receipt": False,
                        "complete": True,
                    },
                )


def generate(out):
    out.mkdir()
    index = {}
    for label, yaml, expected in cases():
        f = out / (label + ".yml")
        f.write_text(yaml)
        index[label] = {"expect": expected, "sha": digest(f)}
    (out / "index.json").write_text(json.dumps(index, sort_keys=True, indent=2))
    print(len(index), digest(out / "index.json"))


def run_one(binary, src, out, label, case, method, premise):
    wd = out / label
    wd.mkdir()
    shutil.copyfile(src / (label + ".yml"), wd / "main.yml")
    require(digest(wd / "main.yml") == case["sha"], "case")
    (wd / "opts.json").write_text(
        '{"runs":[{"run":"run0","event":"push","default_branch":"main","base_branch":"main"}],"cache_inventory_complete":true,"operation_outcome":true}'
    )
    p = subprocess.run(
        [binary, "compile", "main.yml", "--scenario", "opts.json", "--output", "plain.smv"],
        cwd=wd,
        capture_output=True,
        check=True,
    )
    (wd / "compile.log").write_bytes(p.stdout + p.stderr)
    m = load(wd / "plain.smv.map.json")
    require([o["name"] for o in m["objects"]] == ["alpha", "bravo"], "object drift")
    roots = [x for x in m["members"] if not x["relative_path"] and x["source_file"] is None]
    empty = " | ".join("(" + x["object"] + " & !" + x["presence"] + ")" for x in roots) or "FALSE"
    # Empty aggregate test only applies when there really is such an observation.
    q = {
        "both": "object_0 & object_1",
        "neither": "!object_0 & !object_1",
        "first": "object_0 & !object_1",
        "second": "!object_0 & object_1",
        "complete": "TRUE",
    }
    if roots:
        q["empty_receipt"] = empty
    gate = "pc_j0 = done & " + ("!cancelled_j0 & " if premise == "completed" else "")
    text = (
        (wd / "plain.smv").read_text()
        + "\nDEFINE\n"
        + "".join("  test_" + k + " := " + gate + "(" + v + ");\n" for k, v in q.items())
    )
    (wd / "test.smv").write_text(text)
    engine, inv = (
        ("go", "check_invar")
        if method == "bdd"
        else ("go_bmc", "check_invar_bmc_inc -a zigzag -k 24")
    )
    cmds = [
        "read_model -i test.smv",
        engine,
        "echo BEGINV4",
        *[inv + ' -p "' + x + '"' for x in ["FALSE", *["!test_" + k for k in q]]],
        "echo ENDV4",
        "quit",
        "",
    ]
    req = "\n".join(cmds).encode()
    (wd / "commands").write_bytes(req)
    p = subprocess.run(
        ["NuSMV", "-int"],
        cwd=wd,
        input=req,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=90,
        check=False,
    )
    (wd / "answer.log").write_bytes(p.stdout)
    require(p.returncode == 0, "solver")
    ans = decode(p.stdout, list(q))
    diff = [k for k in q if ans[k] != case["expect"][k]]
    return {
        "model": digest(wd / "test.smv"),
        "log": digest(wd / "answer.log"),
        "roots": len(roots),
        "answers": ans,
        "diff": diff,
        "ok": not diff,
    }


PIN = "64401fda511e163c155cf8182e7f52982614825b6fd1ae99eb545c862889e11a"


def run(binary, src, out, method, premise):
    require(
        premise in ["original", "completed"]
        and method in ["bdd", "sat"]
        and digest(src / "index.json") == PIN,
        "input",
    )
    index = load(src / "index.json")
    out.mkdir()
    with ThreadPoolExecutor(4) as pool:
        rows = dict(
            zip(
                index,
                pool.map(lambda k: run_one(binary, src, out, k, index[k], method, premise), index),
                strict=True,
            )
        )
    print(Counter(tuple(v["diff"]) for v in rows.values()))
    print(Counter(k.split("-", 1)[1].rsplit("-", 1)[0] for k, v in rows.items() if not v["ok"]))
    (out / "results.json").write_text(
        json.dumps(
            {"binary": digest(binary), "method": method, "premise": premise, "rows": rows}, indent=2
        )
    )


if __name__ == "__main__":
    if len(sys.argv) == 2:
        generate(Path(sys.argv[1]))
    else:
        run(*(Path(x).resolve() for x in sys.argv[1:4]), sys.argv[4], sys.argv[5])
