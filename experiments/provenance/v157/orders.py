"""A closed two-writer synthetic experiment; never reads external workflows."""

import argparse
import itertools
import json
import re
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v156"))
from check import invoke
from fixtures156 import digest, dump, inputs, need


def vectors():
    for order, condition in itertools.product(
        ("free", "ab", "ba"), ("all", "success", "failure")
    ):
        for values in itertools.product((False, True), repeat=5):
            yield (order, condition, *values)


def reference(v, fixed=False):
    order, condition, oa, ob, ca, cb, w = v
    possible = set()
    for first, second in (
        ("ab", "ba")
        if order == "free" and not fixed
        else ("ba",)
        if order == "ba"
        else ("ab",)
    ):
        replace = {"a": oa, "b": ob}[second]
        keep = {"a": ca, "b": cb}[second]
        for deleted in [False, True] if replace else [False]:
            final = second if deleted else first
            result = "success" if deleted or keep else "failure"
            if condition in ("all", result):
                possible.add(final)
    return {
        "a": "a" in possible,
        "b": "b" in possible,
        "p2": bool(possible),
        "write": bool(possible) and w,
    }


def material(v):
    order, condition, oa, ob, ca, cb, w = v
    src = "name: Parcel\non: pull_request\npermissions: {contents: read}\njobs:\n"
    for name, replace, keep in [("a", oa, ca), ("b", ob, cb)]:
        dep = f"    needs: {order[0]}\n" if order != "free" and order[1] == name else ""
        src += f"""  {name}:
    runs-on: ubuntu-latest
{dep}    steps:
      - run: echo {name} > card.txt
      - uses: actions/upload-artifact@v4
        continue-on-error: {str(keep).lower()}
        with:
          name: postcard
          path: card.txt
          overwrite: {str(replace).lower()}
"""
    gate = (
        "true"
        if condition == "all"
        else f"github.event.workflow_run.conclusion == '{condition}'"
    )
    dst = f"""    if: {gate}
    permissions: {{actions: read, contents: {"write" if w else "read"}}}
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: postcard
          path: mail
          run-id: ${{{{ github.event.workflow_run.id }}}}
          github-token: ${{{{ github.token }}}}
"""
    data = inputs("pull_request", True, "", dst)
    data["source.yml"] = src.encode()
    return data


def freeze():
    return {
        f"t{i:03d}": {
            "v": list(v),
            "files": {n: digest(b) for n, b in material(v).items()},
            "expected": reference(v),
            "fixed": reference(v, True),
        }
        for i, v in enumerate(vectors())
    }


def one(b, d, key, row):
    root = d / key
    root.mkdir()
    for name, blob in material(row["v"]).items():
        (root / name).write_bytes(blob)
    cmd = [
        b,
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--trace-run-pair",
        "0:1",
        "--trace-pr-placement",
        "objects",
        "--output",
        "pair.smv",
    ]
    rc, _ = invoke(cmd, root, "compile")
    if rc != 0:
        return {"code": rc}
    m = json.loads((root / "pair.smv.map.json").read_bytes())
    subjects = {o["id"]: m["ir"]["jobs"][o["job"]]["id"] for o in m["objects"]}
    observations = {
        subjects[r["object"]]: m["run_pair"]["object_restorations"][r["received"]]
        for r in m["object_receipts"]
    }
    need(set(observations) == {"a", "b"} and len(m["object_receipts"]) == 2, "binding")
    probes = {
        **observations,
        "p2": "pr_object_restored",
        "write": "pr_object_restored_contents_write",
        "both": f"{observations['a']} & {observations['b']}",
        "early": "pr_object_restored & !pr_object_available",
        "credit": "pr_object_restored_contents_write & !pr_object_restored",
    }
    for obj, name in subjects.items():
        probes["wrong_" + name] = f"{observations[name]} & (!{obj} | !{obj}_untrusted)"
    text = (root / "pair.smv").read_text()
    audit = text.split("CTLSPEC NAME")[0] + "\nTRANS cancel_job = 0\nDEFINE\n"
    audit += "".join(f"  audit_{n} := {expr};\n" for n, expr in probes.items())
    audit += "CTLSPEC FALSE;\n" + "".join(f"CTLSPEC AG !audit_{n};\n" for n in probes)
    (root / "audit.smv").write_text(audit)
    rc, dt = invoke(["NuSMV", "-dynamic", "-ctt", "audit.smv"], root, "ctl")
    body = (root / "ctl.out").read_text(errors="replace")
    if (
        rc != 0
        or "No deadlock state exists" not in body
        or not re.search(r"-- specification FALSE\s+is false", body)
        or re.search(r"\b(?:error|undefined|aborting|fatal)\b", body, re.IGNORECASE)
    ):
        return {"code": rc, "invalid": True}
    out = {}
    for name in probes:
        [value] = re.findall(
            r"^-- specification AG !audit_" + name + r"\s+is (true|false)\s*$",
            body,
            re.MULTILINE,
        )
        out[name] = value == "false"
    return {
        "answers": out,
        "seconds": dt,
        "model": digest(text.encode()),
        "audit": digest(audit.encode()),
        "log": digest(body.encode()),
    }


def main(args):
    plan = freeze()
    source = args.root / "expected.json"
    if args.freeze:
        need(len(plan) == 288, "size")
        dump(source, plan)
        print(digest(source.read_bytes()))
        return
    need(
        digest(source.read_bytes()) == args.pin
        and json.loads(source.read_bytes()) == plan,
        "pin",
    )
    d = args.root / "models"
    d.mkdir()
    items = list(plan.items())
    with ThreadPoolExecutor(args.workers) as pool:
        rows = dict(
            zip(
                plan,
                pool.map(lambda e: one(args.binary.resolve(), d, *e), items),
                strict=True,
            )
        )
    dump(args.root / "rows.json", rows)
    print(Counter("complete" if "answers" in r else str(r) for r in rows.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("--freeze", action="store_true")
    p.add_argument("--pin")
    p.add_argument("--binary", type=Path)
    p.add_argument("--workers", type=int, default=4)
    main(p.parse_args())
