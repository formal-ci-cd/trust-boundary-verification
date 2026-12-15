"""Measure whole-object receipt channels. Never infer the presence of any named file."""

import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections import Counter
from pathlib import Path

from cohort_v3 import bound_file, digest, lines, load, reconstruct
from consistency import probes
from induction import augment
from levels import atom, save
from receipt import COMMAND


def project(text):
    text = re.sub(
        r"^  next\(object_receipt_\d+(?:_untrusted)?\) := case\n(?:    [^\n]*\n)+  esac;\n",
        "",
        text,
        flags=re.M,
    )
    return re.sub(
        r"^  (?:init\(object_receipt_\d+(?:_untrusted)?\)|object_receipt_\d+(?:_untrusted)?) :[^\n]*\n",
        "",
        text,
        flags=re.M,
    )


def join(terms):
    # Balanced parentheses avoid a parser stack proportional to candidate count.
    if not terms:
        raise ValueError("no observations")
    while len(terms) > 1:
        terms = [
            "(" + " | ".join(terms[i : i + 2]) + ")" if len(terms[i : i + 2]) == 2 else terms[i]
            for i in range(0, len(terms), 2)
        ]
    return terms[0]


def questions(mapping, smv):
    base, _ = probes(mapping, smv)
    text = augment(base)
    prior = {}
    terms = ["v3_not_inductive"]
    any_ = []
    obj = {r["id"]: r for r in mapping["objects"]}
    for r in mapping["object_receipts"]:
        o = obj[r["object"]]
        name = o["id"]
        if name not in prior:
            success = f"outcome_j{o['job']}_s{o['step']} = {atom('success')}"
            prior[name] = (f"v3_seen_{name}", f"({name} & {success})")
        any_.append(r["received"])
        terms.append(f"({r['received']} & !{prior[name][0]})")
    text += "\nVAR\n" + "".join(f"  {k} : boolean;\n" for k, _ in prior.values())
    text += "ASSIGN\n" + "".join(
        f"  init({k}) := FALSE;\n  next({k}) := {k} | {expr};\n" for k, expr in prior.values()
    )
    terms.append("!(transfer <-> v3_received)")
    text += (
        "DEFINE\n  v3_received := " + join(any_) + ";\n  v3_wrong_order := " + join(terms) + ";\n"
    )
    return text, len(prior)


def prepare(binary, old, root, out):
    out.mkdir()
    index = lines(root / "accepted/rows.jsonl")
    members = {r["id"]: r for r in load(root / "receipt3/records.json")}
    records = []
    for i, files, name, _ in reconstruct(old, root):
        if i not in members:
            continue
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            for n, f in files.items():
                shutil.copyfile(f, d / n)
            info = index[i]
            cmd = [
                binary,
                "compile",
                "./" + name,
                "--output",
                "model.smv",
                "--trace-object-receipts",
            ]
            if info["mode"] != "standard":
                cmd += ["--no-job-limit"]
            if info["size"] > 1048576 or info["mode"] in ["shared", "compact"]:
                cmd += ["--share-cache-save-guards", "--constrain-cache-priority"]
            subprocess.run(cmd, cwd=d, capture_output=True, check=True, preexec_fn=bound_file)
            m = load(d / "model.smv.map.json")
            text = (d / "model.smv").read_text()
            expected = (root / "invariants" / f"{i}.smv").read_text().rsplit("\nDEFINE\n", 1)[0]
            if project(text) != expected:
                raise ValueError("changed baseline " + str(i))
            n = len(m.get("object_receipts", []))
            record = dict(id=i, sites=n, named=members[i]["n"] > 0)
            if n:
                augmented, sources = questions(m, text)
                file = out / f"{i}.smv"
                file.write_text(augmented)
                objects = {o["id"]: o["cache"] for o in m["objects"]}
                kinds = Counter(
                    "cache" if objects[r["object"]] else "artifact" for r in m["object_receipts"]
                )
                record.update(
                    kinds=dict(kinds), origins=sources, size=file.stat().st_size, model=digest(file)
                )
            elif record["named"]:
                raise ValueError("missing parent object")
            records.append(record)
    if len(records) != 107:
        raise ValueError("input drift")
    save(out / "records.json", records)
    selected = [r for r in records if r["sites"]]
    (out / "commands").write_bytes(COMMAND)
    (out / "order").write_text(
        "".join(f"{r['id']}\n" for r in sorted(selected, key=lambda r: -r["size"]))
    )
    with (out / "SHA256SUMS").open("x") as f:
        for p in [out / "commands", out / "order", *sorted(out.glob("*.smv"))]:
            print(digest(p), "", p.name, file=f)
    with tarfile.open(out / "input.tar.gz", "x:gz") as t:
        for p in [out / "commands", out / "order", out / "SHA256SUMS", *sorted(out.glob("*.smv"))]:
            t.add(p, arcname=p.name)
    print(len(selected), sum(x["sites"] for x in selected), digest(out / "SHA256SUMS"))


if __name__ == "__main__":
    prepare(*(Path(x).resolve() for x in sys.argv[1:]))
