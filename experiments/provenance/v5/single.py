"""Expected outcomes of closed, single-file and directory cache transfers."""

import json
import shutil
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v4"))
from probe import decode, digest, load, require


def examples():
    for mode in ["split", "post"]:
        for version in ["v4", "v5", "v6"]:
            for key in [
                "normal",
                "copy",
                "without-extension",
                "rewrite",
                "look",
                "different",
                "skipped",
                "removed",
                "slash-file",
                "slash-dir",
                "region",
                "unknown-after-write",
                "future",
                "read-only",
                "resave",
            ]:
                leaf = "pkg/item" if key == "without-extension" else "pkg/item.bin"
                path = leaf + "/" if key == "slash-file" else "pkg/" if key == "slash-dir" else leaf
                write = "mkdir -p pkg\n          echo amber > " + leaf
                if key == "removed":
                    write += "\n          rm " + leaf
                if key == "region":
                    write = "make all"
                if key == "unknown-after-write":
                    write += "\n      - run: make all"
                if key == "skipped":
                    write = "echo amber > " + leaf + "\n        if: false"
                if key == "future":
                    write = "echo ready"
                build = "      - run: |\n          " + write + "\n"
                save = f"""      - uses: actions/cache{"/save" if mode == "split" else ""}@{version}
        with:
          key: sample-1
          path: {path}
"""
                if mode == "post":
                    build = save + build
                else:
                    build += save
                if key == "future":
                    build += f"      - run: echo amber > {leaf}\n"
                lookup = "\n          lookup-only: true" if key == "look" else ""
                consume = f"""      - uses: actions/cache/restore@{version}
        with:
          key: {"missing" if key == "different" else "sample-1"}
          path: {path}{lookup}
"""
                if key == "copy":
                    consume += f"      - run: cp {leaf} copy.bin\n"
                    leaf = "copy.bin"
                if key == "rewrite":
                    consume += f"      - run: echo amber > {leaf}\n"
                if key == "resave":
                    consume += f"""      - uses: actions/upload-artifact@v4
        with:
          path: {leaf}
          name: forwarded
  final:
    needs: reader
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: forwarded
          path: copy
"""
                    leaf = "copy/item.bin"
                consume += f"      - run: cat {leaf}\n"
                permission = "read" if key == "read-only" else "write"
                yaml = f"""on: push
permissions:
  contents: {permission}
jobs:
  producer:
    runs-on: ubuntu-latest
    steps:
{build}  reader:
    needs: producer
    runs-on: ubuntu-latest
    steps:
{consume}"""
                unsupported = key in ["region", "unknown-after-write", "slash-file"] or (
                    key == "future" and mode == "split"
                )
                save_possible = key not in ["removed", "skipped", "slash-file"] and (
                    key != "future" or mode == "post"
                )
                receive = save_possible and key not in ["look", "different"]
                expect = {"save": save_possible, "receive": receive}
                if not unsupported:
                    expect.update(
                        receipt=receive,
                        read=receive,
                        linked=receive and key != "rewrite",
                        write=receive and key not in ("rewrite", "read-only"),
                        wrong=False,
                    )
                yield (
                    f"{mode}-{version}-{key}",
                    yaml,
                    {
                        "source": None
                        if unsupported
                        else "object_0:" + ("item.bin" if key == "slash-dir" else "."),
                        "destination": "/workspace/" + leaf,
                        "expect": expect,
                        "case": key,
                    },
                )


def prepare(d):
    d.mkdir()
    cases = {}
    for k, body, meta in examples():
        p = d / (k + ".yml")
        p.write_text(body)
        cases[k] = dict(meta, sha=digest(p))
    (d / "expect.json").write_text(json.dumps(cases, sort_keys=True, indent=2))
    print(len(cases), digest(d / "expect.json"))


def one(binary, src, d, k, c, method):
    wd = d / k
    wd.mkdir()
    shutil.copyfile(src / (k + ".yml"), wd / "main.yml")
    require(digest(wd / "main.yml") == c["sha"], "YAML")
    (wd / "opts.json").write_text(
        json.dumps(
            {
                "cache_inventory_complete": True,
                "operation_outcome": True,
                "repository_default_write": True,
                "runs": [
                    {
                        "run": "run0",
                        "event": "push",
                        "base_branch": "main",
                        "default_branch": "main",
                    }
                ],
            }
        )
    )

    def compile_model(label, source):
        cmd = [
            binary,
            "compile",
            "main.yml",
            "--scenario",
            "opts.json",
            "--output",
            label + ".smv",
            "--trace-uses",
            "--trace-write-scope",
            "contents",
            "--trace-object-receipts",
            "--trace-member-receipts",
        ]
        if source:
            cmd += ["--trace-lineage", source]
        p = subprocess.run(cmd, cwd=wd, capture_output=True, check=False)
        (wd / (label + ".log")).write_bytes(p.stdout + p.stderr)
        if p.returncode != 0:
            require(b"trace-lineage:" in p.stderr and source, "unrelated rejection")
            return False
        return True

    tag = compile_model("tracked", c["source"] or "object_0:.")
    name = "tracked" if tag else "plain"
    if not tag:
        require(compile_model(name, None), "compile")
    m = load(wd / (name + ".smv.map.json"))
    jobs = {job["id"]: i for i, job in enumerate(m["ir"]["jobs"])}
    producer = jobs["producer"]
    reader = jobs["reader"]
    require(m["objects"][0]["cache"] and m["objects"][0]["job"] == producer, "no cache")
    require(
        any(
            op["kind"] == "Cache" and op["restore"]
            for op in m["ir"]["jobs"][reader]["steps"][0]["operations"]
        ),
        "restore missing",
    )

    def union(values):
        return "(" + " | ".join(values or ["FALSE"]) + ")"

    received = union(
        [
            x["received"]
            for x in m.get("object_receipts", [])
            if x["job"] == reader and x["object"] == "object_0"
        ]
    )
    q = {
        "premise": f"pc_j{producer} = done & (pc_j{reader} = s1 | pc_j{reader} = done)",
        "save": "object_0",
        "receive": received,
    }
    members = [
        x for x in m.get("member_receipts", []) if x["object"] == "object_0" and x["job"] == reader
    ]
    record = union([x["received"] for x in members])
    if tag and c["source"]:
        q["receipt"] = record
        reads = [
            s
            for s in m["use_sites"]
            if s["kind"] == "file-read"
            and s["file"] == c["destination"]
            and s["job"] == jobs.get("final", reader)
        ]
        if len(reads) == 1:
            r = reads[0]
            joint = (
                f"pc_j{r['job']} = done & object_0 & {received} & {record} & {r['content_flag']}"
            )
            same = r["content_value"] + " = v616d6265720a"
            lineage = m["lineage"]["reads"][r["symbol"]]
            q.update(
                read=joint + " & " + same,
                linked=joint + " & " + lineage,
                write=joint + " & " + lineage + "_write_contents",
                wrong=joint + " & !(" + same + ")",
            )
    smv = (
        (wd / (name + ".smv")).read_text()
        + "\nDEFINE\n"
        + "".join("  test_" + key + " := " + value + ";\n" for key, value in q.items())
    )
    (wd / "test.smv").write_text(smv)
    engine, check = (
        ("go", "check_invar")
        if method == "bdd"
        else ("go_bmc", "check_invar_bmc_inc -a zigzag -k 32")
    )
    args = (
        ["read_model -i test.smv", engine, "echo BEGINV4"]
        + [check + ' -p "' + x + '"' for x in ["FALSE", *["!test_" + key for key in q]]]
        + ["echo ENDV4", "quit", ""]
    )
    commands = "\n".join(args).encode()
    (wd / "commands").write_bytes(commands)
    p = subprocess.run(
        ["NuSMV", "-int"],
        cwd=wd,
        input=commands,
        timeout=90,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    (wd / "answer.log").write_bytes(p.stdout)
    require(p.returncode == 0, "solver")
    result = decode(p.stdout, list(q))
    return {
        "tag": tag,
        "case": c["case"],
        "members": len(members),
        "answers": result,
        "ok": (
            tag == bool(c["source"])
            and result == dict(premise=True, **c["expect"])
            and (bool(c["source"]) or not members)
        ),
        "model": digest(wd / "test.smv"),
        "log": digest(wd / "answer.log"),
    }


PIN = "3b20bfdc62b2907438c7e497804ac392c8dbab470a0553f4e307a1908da7df7d"


def evaluate(binary, src, d, method):
    require(method in ("bdd", "sat") and digest(src / "expect.json") == PIN, "cohort drift")
    cases = load(src / "expect.json")
    d.mkdir()
    with ThreadPoolExecutor(4) as pool:
        rows = dict(
            zip(
                cases,
                pool.map(lambda k: one(binary, src, d, k, cases[k], method), cases),
                strict=True,
            )
        )
    (d / "results.json").write_text(
        json.dumps({"binary": digest(binary), "method": method, "rows": rows}, indent=2)
    )
    print(Counter((x["ok"], x["tag"]) for x in rows.values()))
    print(Counter(x["case"] for x in rows.values() if not x["ok"]))


if __name__ == "__main__":
    if len(sys.argv) == 2:
        prepare(Path(sys.argv[1]))
    else:
        evaluate(*(Path(x).resolve() for x in sys.argv[1:4]), sys.argv[4])
