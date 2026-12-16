"""A possible input of an unparsed script, never an established content use."""

import json
import shutil
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from single import decode, digest, load, require

POSITIVE = {
    "cat": "cat P",
    "quote": 'cat "P"',
    "cp": "cp P target",
    "tar": "tar -xzf P",
    "hash": "sha256sum P",
    "workdir": "cat a.txt",
    "comments": "# nothing\n          cat P",
    "copy-force": "cp -f P target",
    "redirect": "cat P > result.txt",
    "tar-options": "tar -xf P -C target",
}
NEGATIVE = {
    "late": "echo others\n          cat P",
    "cd": "cd out\n          cat a.txt",
    "stdin": "cat -",
    "listing": "ls P",
    "recursive": "cp -R P target",
    "comment": "# cat P",
    "prefix": "echo cat P",
    "glob": "cat out/*",
    "dynamic": 'cat "$FILE"',
    "shell": "cat P",
    "heredoc": "cat <<END\n          cat P\n          END",
    "escaped": "cat out/../a.txt",
    "unknown": "tool -f P",
    "quoted": 'echo "cat P"',
    "directory": "cat P/",
}


def build(medium, case, cmd):
    cache = medium == "cache"
    folder = "dist" if cache else "out"
    name = folder + "/a.txt"
    if case in ["other", "skip", "overwrite", "no-producer", "unknown-producer"]:
        cmd = "cat " + (name if case != "other" else "other/a.txt")
    var = cmd.replace("P", name)
    gen = "make all" if case == "unknown-producer" else "echo amber > dist/a.txt"
    reader = ""
    if case == "skip":
        reader = "        if: false\n"
    if case == "shell":
        reader = "        shell: python\n"
    if case == "workdir":
        reader = f"        working-directory: {folder}\n"
    prior = "      - run: echo amber > " + name + "\n" if case == "overwrite" else ""
    producer = "        if: false\n" if case == "no-producer" else ""
    selector = "key" if cache else "name"
    text = f"""on: pull_request
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: |
          mkdir -p dist
          {gen}
{producer}      - uses: actions/{"cache/save" if cache else "upload-artifact"}@v4
        with:
          {selector}: sample
          path: dist/
  read:
    needs: build
    runs-on: ubuntu-latest
    steps:
      - uses: actions/{"cache/restore" if cache else "download-artifact"}@v4
        with:
          {selector}: sample
          path: {folder if cache else "out/"}
{prior}      - run: |
          {var}
          make check
{reader}"""
    expect = {"candidate": case not in NEGATIVE}
    if expect["candidate"]:
        expect.update(
            path="/workspace/" + ("other/a.txt" if case == "other" else name),
            admitted=case not in ["skip", "other", "overwrite", "no-producer"],
            silent=True,
        )
    return text, expect


def prepare(root, aligned=False):
    root.mkdir()
    index = {}
    for medium in ["artifact", "cache"]:
        if aligned and medium != "cache":
            continue
        for case, cmd in (
            POSITIVE
            | NEGATIVE
            | dict.fromkeys(["other", "skip", "overwrite", "no-producer", "unknown-producer"], "")
        ).items():
            body, expect = build(medium, case, cmd)
            if aligned:
                body = body.replace("path: dist\n", "path: dist/\n")
            name = medium + "-" + case
            f = root / (name + ".yml")
            f.write_text(body)
            index[name] = {"sha": digest(f), "expect": expect}
    (root / "index.json").write_text(json.dumps(index, indent=2, sort_keys=True))
    print(len(index), digest(root / "index.json"))


def one(binary, src, out, k, c, method):
    d = out / k
    d.mkdir()
    shutil.copyfile(src / (k + ".yml"), d / "main.yml")
    require(digest(d / "main.yml") == c["sha"], "YAML drift")
    (d / "opts.json").write_text(
        '{"runs":[{"run":"run0","event":"pull_request","fork":false,"default_branch":"main","base_branch":"main"}],"cache_inventory_complete":true,"operation_outcome":true}'
    )
    p = subprocess.run(
        [
            binary,
            "compile",
            "main.yml",
            "--scenario",
            "opts.json",
            "--trace-member-receipts",
            "--trace-uses",
            "--output",
            "model.smv",
        ],
        cwd=d,
        capture_output=True,
        check=True,
    )
    (d / "compile.log").write_bytes(p.stdout + p.stderr)
    m = load(d / "model.smv.map.json")
    require(
        any(op["kind"] == "Opaque" for op in m["ir"]["jobs"][1]["steps"][-1]["operations"]),
        "lost unknown",
    )
    require(m["verdict"] == "unknown-coverage", "unqualified")
    candidates = [x for x in m["use_sites"] if x["kind"] == "candidate-operand-read"]
    require(len(candidates) <= 1, "duplicate")
    ans = {"candidate": bool(candidates)}
    record = {"model": digest(d / "model.smv"), "answers": ans}
    if candidates:
        site = candidates[0]
        ans["path"] = site["file"]
        event = site["symbol"]
        received = (
            "("
            + " | ".join(
                [
                    x["received"]
                    for x in m.get("member_receipts", [])
                    if x["destination"] == site["file"]
                ]
                or ["FALSE"]
            )
            + ")"
        )
        # Only the modeled completion of this script is allowed to record the event.
        queries = {
            "admitted": "pc_j1 = done & object_0 & " + received + " & " + event,
            "silent": "pc_j1 = done & !" + event,
            "detached": event + " & !" + received,
            "early": "pc_j1 = s" + str(site["step"]) + " & " + event,
        }
        if k.endswith("-no-producer"):
            queries["silent"] = "pc_j0 = done & !" + event
        (d / "test.smv").write_text(
            (d / "model.smv").read_text()
            + "\nDEFINE\n"
            + "".join("  test_" + a + " := " + b + ";\n" for a, b in queries.items())
        )
        mode, inv = (
            ("go", "check_invar")
            if method == "bdd"
            else ("go_bmc", "check_invar_bmc_inc -a zigzag -k 24")
        )
        req = "\n".join(
            [
                "read_model -i test.smv",
                mode,
                "echo BEGINV4",
                *[inv + ' -p "' + p + '"' for p in ["FALSE", *["!test_" + x for x in queries]]],
                "echo ENDV4",
                "quit",
                "",
            ]
        ).encode()
        (d / "commands").write_bytes(req)
        p = subprocess.run(
            ["NuSMV", "-int"],
            cwd=d,
            input=req,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=90,
            check=False,
        )
        (d / "answer.log").write_bytes(p.stdout)
        require(p.returncode == 0, "process")
        results = decode(p.stdout, list(queries))
        require(not results.pop("early"), "early event")
        require(not results.pop("detached"), "candidate without preceding receipt")
        ans.update(results)
        record.update(log=digest(d / "answer.log"), test=digest(d / "test.smv"))
    record["ok"] = ans == c["expect"]
    return record


PIN = "a374e78f15614d1ff412743f19beeb069e434a093f45cac81e617dc4fe017e82"


ALIGNED = "aad3de321f5c529a8cba1a116db28c308909e64b7790c79f98ff183849cd8d83"


def run(binary, src, out, method):
    require(digest(src / "index.json") in (PIN, ALIGNED) and method in ["bdd", "sat"], "inputs")
    data = load(src / "index.json")
    out.mkdir()
    with ThreadPoolExecutor(4) as pool:
        rows = dict(
            zip(
                data,
                pool.map(lambda k: one(binary, src, out, k, data[k], method), data),
                strict=True,
            )
        )
    (out / "results.json").write_text(
        json.dumps({"method": method, "binary": digest(binary), "rows": rows}, indent=2)
    )
    print(Counter((v["ok"], v["answers"]["candidate"]) for v in rows.values()))
    print([k for k, v in rows.items() if not v["ok"]][:8])


if __name__ == "__main__":
    if len(sys.argv) in (2, 3):
        prepare(Path(sys.argv[1]), sys.argv[2:] == ["aligned"])
    else:
        run(*(Path(x).resolve() for x in sys.argv[1:4]), sys.argv[4])
