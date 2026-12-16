"""Counterfactual pairs on locally authored YAML. Never execute scripts from a workflow."""

import io
import json
import re
import subprocess
import sys
import tarfile
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

from single import decode, digest, examples, load, require


# The oracle round-trips one known file. It uses no IR, model, shell, or external repo.
def file_oracle(value, relay, sink):
    data = io.BytesIO()
    raw = (value + "\n").encode()
    with tarfile.open(fileobj=data, mode="w") as tar:
        item = tarfile.TarInfo("item.bin")
        item.size = len(raw)
        tar.addfile(item, io.BytesIO(raw))
    data.seek(0)
    with tarfile.open(fileobj=data, mode="r") as tar:
        body = tar.extractfile("item.bin").read()
    if relay == "rewrite":
        body = b"amber\n"
    if relay == "recreate":
        body = b"blue\n"
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr("item.bin", body)
    with zipfile.ZipFile(data) as z:
        received = z.read("item.bin")
    result = received.strip().decode()
    if sink == "constant":
        return "fixed"
    if sink == "inverse":
        return "blue" if result == "amber" else "amber"
    if sink == "flat":
        return "amber"
    return result


def prepare(d, multiline=False):
    d.mkdir()
    rows = {}
    seeds = {k: s for k, s, c in examples() if c["case"] == "resave" and "-v4-" in k}
    for mode, relay, sink, scope in product(
        ["split", "post"],
        ["forward", "copy", "rewrite", "recreate"],
        ["argument", "constant", "inverse", "flat"],
        ["read", "write"],
    ):
        base = seeds[mode + "-v4-resave"]
        mark = "      - uses: actions/upload-artifact@v4"
        instruction = {
            "forward": "",
            "copy": "cp pkg/item.bin second.bin",
            "rewrite": "echo amber > pkg/item.bin",
            "recreate": "rm pkg/item.bin\n          echo blue > pkg/item.bin",
        }[relay]
        if instruction:
            base = base.replace(mark, "      - run: |\n          " + instruction + "\n" + mark)
        if relay == "copy":
            base = base.replace(
                "path: pkg/item.bin\n          name: forwarded",
                "path: second.bin\n          name: forwarded",
            ).replace("copy/item.bin", "copy/second.bin")
        operation = {
            "argument": 'echo "$v" > decision',
            "constant": "echo fixed > decision",
            "inverse": 'if [ "$v" = amber ]; then echo blue > decision; else echo amber > decision; fi',
            "flat": 'if [ "$v" = amber ]; then echo amber > decision; else echo amber > decision; fi',
        }[sink]
        base = base.replace("contents: write", "contents: " + scope)
        value = base.split("      - run: cat ")[1].strip()
        base = (
            base.split("      - run: cat ")[0]
            + "      - run: |\n          v=$(cat "
            + value
            + ")\n          "
            + operation
            + "\n"
        )
        if multiline:
            base = (
                base.replace("; then echo ", "; then\n            echo ")
                .replace("; else echo ", "\n          else\n            echo ")
                .replace("; fi\n", "\n          fi\n")
            )
        key = f"{mode}-{relay}-{sink}-{scope}"
        files = []
        for seed in ["amber", "blue"]:
            p = d / (key + "-" + seed + ".yml")
            p.write_text(
                base.replace("echo amber > pkg/item.bin", "echo " + seed + " > pkg/item.bin", 1)
            )
            files.append(digest(p))
        oracle = [file_oracle(v, relay, sink) for v in ["amber", "blue"]]
        linked = relay in ("forward", "copy")
        changed = oracle[0] != oracle[1]
        rows[key] = {
            "sha": files,
            "oracle": oracle,
            "expect": {
                "paired": True,
                "linked": linked,
                "changed": changed,
                "same": not changed,
                "write_link": linked and scope == "write",
                "write_change": changed and scope == "write",
                "outside": False,
            },
        }
    (d / "index.json").write_text(json.dumps(rows, indent=2, sort_keys=True))
    print(len(rows), digest(d / "index.json"))


def world(binary, wd, yaml, label):
    wd.mkdir()
    (wd / "main.yml").write_text(yaml)
    (wd / "scenario.json").write_text(
        '{"operation_outcome":true,"cache_inventory_complete":true,"runs":[{"run":"run0","event":"push","base_branch":"main","default_branch":"main"}]}'
    )
    p = subprocess.run(
        [
            binary,
            "compile",
            "main.yml",
            "--scenario",
            "scenario.json",
            "--trace-lineage",
            "object_0:.",
            "--trace-write-scope",
            "contents",
            "--output",
            "model.smv",
        ],
        cwd=wd,
        capture_output=True,
        check=True,
    )
    (wd / "compile.log").write_bytes(p.stdout + p.stderr)
    m = load(wd / "model.smv.map.json")
    ids = {j["id"]: i for i, j in enumerate(m["ir"]["jobs"])}
    require(set(ids) == {"producer", "reader", "final"} and len(m["objects"]) == 2, "jobs")
    j = ids["final"]
    [site] = [x for x in m["use_sites"] if x["job"] == j and x["kind"] == "file-read"]
    left = [
        x
        for x in m["member_receipts"]
        if x["object"] == "object_0" and x["job"] == ids["reader"] and x.get("root_file")
    ]
    right = [
        x
        for x in m["member_receipts"]
        if x["object"] == "object_1" and x["job"] == j and x["destination"] == site["file"]
    ]
    require(len(left) == len(right) == 1, "receipts")
    file = f"file_j{j}_v" + b"/workspace/decision".hex()
    require(file + "_content" in m["variables"], "missing content")
    ready = [f"pc_j{n} = done" for n in ids.values()] + [
        "object_0",
        "object_1",
        left[0]["received"],
        right[0]["received"],
        site["content_flag"],
        file,
    ]
    terms = {
        "done": " & ".join(ready),
        "linked": m["lineage"]["reads"][site["symbol"]],
        "permission": m["lineage"]["rights"][str(j)]["contents"],
    }
    for x in ("amber", "blue", "fixed"):
        value = "v" + (x + "\n").encode().hex()
        terms[x] = (
            file + "_content = " + value
            if value in m["variables"][file + "_content"]["domain"]
            else "FALSE"
        )
    raw = (wd / "model.smv").read_text()
    header, rest = raw.split("\nFROZENVAR\n")
    same, body = rest.split("\nVAR\n")
    constants = header.split("CONSTANTS ")[1].strip()[:-1].split(", ")
    args = re.findall(r"^  (\w+) : ", same, re.MULTILINE)
    require(
        len(set(args)) == len(args) == len(same.splitlines()) - 1
        and same.splitlines().count("IVAR") == 1,
        "choices",
    )
    code, props = body.split("\nCTLSPEC ", 1)
    require(
        all(line.startswith("CTLSPEC ") for line in ("CTLSPEC " + props).splitlines()),
        "removed transition",
    )
    vars_, logic = code.split("\nDEFINE\n", 1)
    states = re.findall(r"^  (\w+) : ", vars_, re.MULTILINE)
    init = re.findall(r"^  init\((\w+)\)", logic, re.MULTILINE)
    nxt = re.findall(r"^  next\((\w+)\)", logic, re.MULTILINE)
    require(
        sorted(states) == sorted(init) == sorted(nxt)
        and len(set(states)) == len(vars_.splitlines()),
        "open choice",
    )
    require("{" not in re.sub(r" in \{[\w, ]+\}", "", logic) and "union" not in logic, "free value")
    text = (
        "MODULE "
        + label
        + "("
        + ", ".join(args)
        + ")\nVAR\n"
        + code
        + "\nDEFINE\n"
        + "".join("  pair_" + k + " := " + v + ";\n" for k, v in terms.items())
    )
    return constants, same, ", ".join(args), text


def check(binary, src, out, k, row):
    d = out / k
    d.mkdir()
    files = [src / (k + "-" + s + ".yml") for s in ["amber", "blue"]]
    require([digest(p) for p in files] == row["sha"], "drift")
    a, b = [p.read_text() for p in files]
    require(
        a.replace("echo amber > pkg/item.bin", "echo blue > pkg/item.bin", 1) == b and a != b,
        "only seed",
    )
    l, x, arg, one = world(binary, d / "a", a, "left")
    r, y, arg2, two = world(binary, d / "b", b, "right")
    require(x == y and arg == arg2, "unshared choices")
    model = (
        "MODULE main\nCONSTANTS "
        + ", ".join(sorted(set(l + r)))
        + ";\nFROZENVAR\n"
        + x
        + "\nVAR\n  a : left("
        + arg
        + ");\n  b : right("
        + arg
        + ");\nDEFINE\n"
    )
    both = lambda t: "(a.pair_" + t + " & b.pair_" + t + ")"
    equal = "(" + " | ".join(both(t) for t in ["amber", "blue", "fixed"]) + ")"
    op = "(a.pair_" + row["oracle"][0] + " & b.pair_" + row["oracle"][1] + ")"
    q = {
        "paired": both("done"),
        "linked": "test_paired & " + both("linked"),
        "changed": "test_paired & !" + equal,
        "same": "test_paired & " + equal,
        "write_link": "test_linked & " + both("permission"),
        "write_change": "test_changed & " + both("permission"),
        "outside": "test_paired & !" + op,
    }
    model += "".join("  test_" + n + " := " + s + ";\n" for n, s in q.items()) + one + two
    (d / "test.smv").write_text(model)
    answers = {}
    for method, engine, inv in [
        ("bdd", "go", "check_invar"),
        ("sat", "go_bmc", "check_invar_bmc_inc -a zigzag -k 32"),
    ]:
        req = "\n".join(
            [
                "read_model -i test.smv",
                engine,
                "echo BEGINV4",
                *[inv + ' -p "' + v + '"' for v in ["FALSE", *["!test_" + n for n in q]]],
                "echo ENDV4",
                "quit",
                "",
            ]
        ).encode()
        (d / (method + ".in")).write_bytes(req)
        p = subprocess.run(
            ["NuSMV", "-int"],
            cwd=d,
            input=req,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
            timeout=120,
        )
        (d / (method + ".log")).write_bytes(p.stdout)
        require(p.returncode == 0, "solver")
        answers[method] = decode(p.stdout, list(q))
    return {
        "model": digest(d / "test.smv"),
        "answers": answers,
        "ok": answers["bdd"] == answers["sat"] == row["expect"],
    }


PIN = "d4177d39308c56941d7c6af8ffbed4d8c1dda6c0887f931617156a0cd66a508c"
MULTI = "8cebaecbd1af02119f9939ff75ec7d0276854701e56b6d6766eaa77cb549aed5"


def run(binary, src, out):
    require(digest(src / "index.json") in (PIN, MULTI), "expectations")
    out.mkdir()
    idx = load(src / "index.json")
    with ThreadPoolExecutor(4) as pool:
        data = dict(
            zip(idx, pool.map(lambda k: check(binary, src, out, k, idx[k]), idx), strict=True)
        )
    (out / "results.json").write_text(json.dumps(data, indent=2))
    print(
        Counter(
            (
                row["ok"],
                row["answers"]["bdd"]["linked"],
                row["answers"]["bdd"]["changed"],
                row["answers"]["bdd"]["write_change"],
            )
            for row in data.values()
        )
    )


if __name__ == "__main__":
    if len(sys.argv) in (2, 3):
        prepare(Path(sys.argv[1]), sys.argv[2:] == ["multiline"])
    else:
        run(*(Path(x).resolve() for x in sys.argv[1:]))
