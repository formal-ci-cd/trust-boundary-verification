"""Fixed path examples. Distinguish an unresolved input from an absent transfer."""

import json
import shutil
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from single import decode, digest, load, require

ENV = "${{ env.BASE }}"
WORK = "${{ github.workspace }}"
TEMP = "${{ runner.temp }}"
STEPS = "${{ steps.make.outputs.folder }}"
FORMATS = [
    "workflow",
    "job",
    "step",
    "mixed-case",
    "shadow",
    "suffix-glob",
    "wrong-folder",
    "different-version",
    "step-temp",
    "home",
    "output",
    "env-adjacent",
    "env-mutable",
    "env-nested",
    "runtime",
    "parent",
    "other-context",
    "output-if",
    "output-continue",
    "output-wrong",
    "output-dynamic",
    "home-other",
]
BLOCKED = set(FORMATS[12:])


def build(case, channel):
    cache = channel != "artifact"
    sv = {"artifact": "upload-artifact", "split": "cache/save", "combined": "cache"}[channel]
    rv = "download-artifact" if not cache else "cache/restore"
    fmt = "key" if cache else "name"
    src = "dist"
    root = WORK + "/dist"
    dest = "out"
    sel = ""
    step = ""
    job = ""
    top = ""
    prior = ""
    if case == "mixed-case":
        root = "${{GITHUB.WORKSPACE}}/dist"
    if case == "wrong-folder":
        root = WORK + "/elsewhere"
    if case == "parent":
        root = WORK + "/../dist"
    if case == "env-nested":
        root = "${{ env.OTHER }}/dist"
    if case == "runtime":
        root = "${{ inputs.directory }}/dist"
    if case == "other-context":
        root = TEMP + "/dist"
    path = ENV
    lookup = WORK + "/dist"
    if case in ["step", "shadow", "step-temp"]:
        if case == "shadow":
            top = f"env:\n  BASE: {WORK}/wrong\n"
        if case == "step-temp":
            root = TEMP + "/dist"
            src = "/tmp/runner/dist"
            lookup = root
        step = f"        env:\n          BASE: {root}\n"
    elif case == "job":
        job = f"    env:\n      BASE: {root}\n"
    elif case.startswith("home"):
        src = "/runner-home/dist"
        path = "~/dist" if case == "home" else "~other/dist"
        lookup = path
        dest = "~/out"
    elif case.startswith("output") or case == "env-adjacent":
        if case == "output-if":
            sel = "        if: false\n"
        if case == "output-continue":
            sel = "        continue-on-error: true\n"
        value = "$(make dir)" if case == "output-dynamic" else "dist"
        target = "GITHUB_OUTPUT" if case != "env-adjacent" else "GITHUB_ENV"
        key = "BASE" if case == "env-adjacent" else "folder"
        prior = f'''      - id: make
{sel}        run: echo "{key}={value}" >> "${target}"
'''
        path = ENV if case == "env-adjacent" else STEPS
        lookup = "dist"
        if case == "output-wrong":
            path = STEPS.replace("make", "other")
    else:
        top = f"env:\n  BASE: {root}\n"
        if case == "env-mutable":
            prior = """      - run: echo "BASE=changed" >> "$GITHUB_ENV"
      - run: echo ready
"""
        if case == "suffix-glob":
            path += "/*.txt"
            lookup += "/*.txt"
        if case == "different-version":
            lookup = "dist"
    place = src if cache else "/runner-home/out" if case == "home" else "out"
    selector = lookup if cache else dest
    save = f"""      - uses: actions/{sv}@v4
{step}        with:
          {fmt}: files
          path: {path}
"""
    generate = f"""      - run: |
          mkdir -p {src}
          echo amber > {src}/a.txt
"""
    producer = prior + save + generate if channel == "combined" else generate + prior + save
    text = f"""on: push
{top}jobs:
  build:
    runs-on: ubuntu-latest
{job}    steps:
{producer}  read:
    needs: build
    runs-on: ubuntu-latest
    steps:
      - uses: actions/{rv}@v4
        with:
          {fmt}: files
          path: {selector}
      - run: cat {place}/a.txt
"""
    accepted = case not in BLOCKED
    expected = {"supported": accepted}
    if accepted:
        receive = case != "wrong-folder" and not (cache and case == "different-version")
        expected.update(
            save=case != "wrong-folder", receive=receive, exact=receive, different=False
        )
    return text, expected


def generate(d):
    d.mkdir()
    data = {}
    for case in FORMATS:
        for channel in ["artifact", "split", "combined"]:
            text, expect = build(case, channel)
            k = channel + "-" + case
            p = d / (k + ".yml")
            p.write_text(text)
            data[k] = {"sha": digest(p), "expect": expect}
    (d / "index.json").write_text(json.dumps(data, sort_keys=True, indent=2))
    print(len(data), digest(d / "index.json"))


def one(binary, src, out, k, c, method):
    d = out / k
    d.mkdir()
    shutil.copyfile(src / (k + ".yml"), d / "main.yml")
    require(digest(d / "main.yml") == c["sha"], "fixture")
    (d / "scenario.json").write_text(
        '{"operation_outcome":true,"cache_inventory_complete":true,"runs":[{"run":"run0","event":"push","default_branch":"main","base_branch":"main"}]}'
    )
    p = subprocess.run(
        [
            binary,
            "compile",
            "main.yml",
            "--trace-uses",
            "--trace-object-receipts",
            "--trace-member-receipts",
            "--scenario",
            "scenario.json",
            "--output",
            "model.smv",
        ],
        cwd=d,
        capture_output=True,
        check=True,
    )
    (d / "compile.log").write_bytes(p.stdout + p.stderr)
    m = load(d / "model.smv.map.json")
    supported = len(m["objects"]) == 1 and any(
        op["kind"] in ("Download", "Cache") for op in m["ir"]["jobs"][1]["steps"][0]["operations"]
    )
    diag = sorted({x["code"] for x in m["ir"]["diagnostics"]})
    answers = {"supported": supported}
    record = {"diag": diag, "model": digest(d / "model.smv"), "answers": answers}
    if supported:
        read = [x for x in m["use_sites"] if x["job"] == 1 and x["kind"] == "file-read"]
        require(len(read) == 1, "no reader")
        r = read[0]
        trace = "pc_j1 = done & object_0 & transfer & " + r["content_flag"]
        value = r["content_value"] + " = v616d6265720a"
        probes = {
            "premise": "pc_j0 = done",
            "save": "object_0",
            "receive": "transfer",
            "exact": trace + " & " + value,
            "different": trace + " & !(" + value + ")",
        }
        (d / "test.smv").write_text(
            (d / "model.smv").read_text()
            + "\nDEFINE\n"
            + "".join("  test_" + n + " := " + q + ";\n" for n, q in probes.items())
        )
        engine, inv = (
            ("go", "check_invar")
            if method == "bdd"
            else ("go_bmc", "check_invar_bmc_inc -a zigzag -k 24")
        )
        commands = "\n".join(
            [
                "read_model -i test.smv",
                engine,
                "echo BEGINV4",
                *[inv + ' -p "' + q + '"' for q in ["FALSE", *["!test_" + n for n in probes]]],
                "echo ENDV4",
                "quit",
                "",
            ]
        ).encode()
        (d / "commands").write_bytes(commands)
        p = subprocess.run(
            ["NuSMV", "-int"],
            cwd=d,
            input=commands,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=90,
            check=False,
        )
        (d / "answer.log").write_bytes(p.stdout)
        require(p.returncode == 0, "solver")
        a = decode(p.stdout, list(probes))
        require(a.pop("premise"), "vacuous")
        answers.update(a)
        record.update(log=digest(d / "answer.log"), test=digest(d / "test.smv"))
    record["ok"] = answers == c["expect"] and (
        supported
        or any(code in ("workspace-path", "action-expression-unverifiable") for code in diag)
    )
    return record


PIN = "0df14e1f418832071e7116c77165cc5b496adabf4e9733267b785a2e585d1001"


def run(binary, src, out, method):
    require(method in ("bdd", "sat") and digest(src / "index.json") == PIN, "index")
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
    print(Counter((v["ok"], v["answers"]["supported"]) for v in rows.values()))
    print([k for k, v in rows.items() if not v["ok"]][:26])


if __name__ == "__main__":
    if len(sys.argv) == 2:
        generate(Path(sys.argv[1]))
    else:
        run(*(Path(x).resolve() for x in sys.argv[1:4]), sys.argv[4])
