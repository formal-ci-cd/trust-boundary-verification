"""Temporal consistency of modeled transfers. Does not test privilege or classify repositories."""

import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from cohort_v3 import bound_file, digest, lines, load, reconstruct
from consistency import probes
from induction import augment
from levels import atom, project, save
from relay_inputs import create

COMMAND = b"""read_model -i model.smv
go_bmc
echo INITCHECK
check_invar_bmc_inc -a zigzag -k 1 -p "FALSE"
echo SAVECHECK
check_invar_bmc_inc -a zigzag -k 2 -p "!v3_wrong_order"
echo LIVE
check_invar_bmc_inc -a zigzag -k 32 -p "!v3_received"
echo COMPLETE
quit
"""


def measure(m, src, fault=None):
    receipts = m.get("member_receipts", [])
    if not receipts:
        return None
    observed, _ = probes(m, src)
    base = augment(observed)
    objects = {x["id"]: x for x in m["objects"]}
    fields = {(x["object"], x["relative_path"]): x for x in m["members"]}
    if len(fields) != len(m["members"]) or len(objects) != len(m["objects"]):
        raise ValueError("ambiguous identity")
    arms = []
    terms = ["v3_not_inductive"]
    history = {}
    seen = set()
    for r in receipts:
        key = r["object"], r["relative_path"]
        if not key[1] or r["received"] in seen or objects[key[0]].get("initial"):
            raise ValueError("wrong origin or duplicate symbol")
        seen.add(r["received"])
        if fault == "other" and objects[key[0]]["name"] == "release-data":
            (dormant,) = [o["id"] for o in m["objects"] if o["name"] == "never-created"]
            key = dormant, key[1]
        if key not in history:
            o = objects[key[0]]
            mem = fields[key]
            name = "v3_seen_" + str(len(history))
            history[key] = name
            when = f"{o['id']} & {mem['presence']} & outcome_j{o['job']}_s{o['step']} = {atom('success')}"
            arms.append(f"  init({name}) := FALSE;\n  next({name}) := {name} | ({when});")
        terms.append(f"({r['received']} & !{history[key]})")
    if fault == "initial":
        key = receipts[0]["received"]
        base = base.replace(f"init({key}) := FALSE;", f"init({key}) := TRUE;")
    base += "\nVAR\n" + "".join(f"  {name} : boolean;\n" for name in history.values())
    base += "ASSIGN\n" + "\n".join(arms) + "\nDEFINE\n"
    base += "  v3_wrong_order := (" + " | ".join(terms) + ");\n"
    base += "  v3_received := (" + " | ".join(sorted(seen)) + ");\n"
    return base, len(history), len(receipts)


def decode(data, code):
    from consistency import decode as gates

    return gates(data, code, "!v3_wrong_order", "!v3_received")


def compare_base(actual, expected):
    if actual == expected:
        return "byte"

    # Receipt latches alter the number of existing variables used as fresh IDs.
    # Allow only a bijection of cache max inputs, paired by allocation order.
    def names(s):
        section = s.split("\nIVAR\n", 1)[1].split("\nVAR\n", 1)[0]
        ids = re.findall(r"^  (cache_max_\d+) : ", section, re.M)
        if len(set(ids)) != len(ids) or set(ids) != set(re.findall(r"\bcache_max_\d+\b", s)):
            raise ValueError("unexpected cache auxiliary declarations")
        return sorted(ids, key=lambda x: int(x[10:]))

    mapping = dict(zip(names(actual), names(expected), strict=True))
    aligned = re.sub(r"\bcache_max_\d+\b", lambda m: mapping[m[0]], actual)

    # Numeric suffixes crossing a decimal boundary affect lexical declaration order.
    def sort_inputs(s):
        left, decl = s.split("\nIVAR\n", 1)
        inputs, right = decl.split("\nVAR\n", 1)
        return left, sorted(inputs.splitlines()), right

    if not mapping or sort_inputs(aligned) != sort_inputs(expected):
        raise ValueError("different equations after alpha conversion")
    return "alpha"


def controls(binary, out):
    for name in ("normal", "skip", "initial", "other"):
        d = out / name
        create(d, "artifact", "direct", "argument", "amber", "write")
        producer = d / "0.yml"
        if name == "other":
            extra = producer.read_text().split("      - uses: ")[1]
            producer.write_text(
                producer.read_text()
                + "      - if: false\n        uses: "
                + extra.replace("release-data", "never-created")
            )
        if name == "skip":
            reader = d / "1.yml"
            reader.write_text(reader.read_text().replace("  open:\n", "  open:\n    if: false\n"))
        subprocess.run(
            [
                binary,
                "compile",
                "0.yml",
                "1.yml",
                "--scenario",
                "scenario.json",
                "--trace-member-receipts",
                "--output",
                "plain.smv",
            ],
            cwd=d,
            capture_output=True,
            check=True,
        )
        instrumented, _, _ = measure(
            load(d / "plain.smv.map.json"), (d / "plain.smv").read_text(), name
        )
        (d / "model.smv").write_text(instrumented)
        # The mismatched source is only observable after a multi-step prefix.
        checks = COMMAND.replace(b"-k 2 -p", b"-k 16 -p")
        (d / "request").write_bytes(checks)
        proc = subprocess.run(
            ["NuSMV", "-int"],
            cwd=d,
            input=checks,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=90,
        )
        (d / "solver.log").write_bytes(proc.stdout)
        answer = decode(proc.stdout, proc.returncode)
        print(name, answer, flush=True)
        if name in ("initial", "other"):
            if answer["invariant"] != "counterexample":
                raise ValueError("missed fault")
        elif answer["invariant"] != "proved" or answer["existence"] != (
            "absent" if name == "skip" else "present"
        ):
            raise ValueError("unexpected control")


def prepare(binary, old, root, out):
    out.mkdir()
    controls(binary, out)
    registry = {r["id"]: r for r in load(root / "invariants/records.json")}
    index = lines(root / "accepted/rows.jsonl")
    records = []
    for i, files, name, _ in reconstruct(old, root):
        if i not in registry:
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
                "plain.smv",
                "--trace-member-receipts",
            ]
            if info["mode"] != "standard":
                cmd += ["--no-job-limit"]
            if info["size"] > 1048576 or info["mode"] in ["shared", "compact"]:
                cmd += ["--share-cache-save-guards", "--constrain-cache-priority"]
            subprocess.run(cmd, cwd=d, capture_output=True, check=True, preexec_fn=bound_file)
            m = load(d / "plain.smv.map.json")
            model = (d / "plain.smv").read_text()
            expected = (root / "invariants" / f"{i}.smv").read_text().rsplit("\nDEFINE\n", 1)[0]
            equivalence = compare_base(project(model), expected)
            result = measure(m, model)
            if result is None:
                records.append(dict(id=i, n=0, baseline=equivalence))
                continue
            text, count, sites = result
            f = out / f"{i}.smv"
            f.write_text(text)
            records.append(
                dict(
                    id=i,
                    n=sites,
                    baseline=equivalence,
                    origins=count,
                    size=f.stat().st_size,
                    model=digest(f),
                )
            )
    if len(records) != 107:
        raise ValueError("denominator")
    save(out / "records.json", records)
    selected = [r for r in records if r["n"]]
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
    print(len(selected), sum(x["n"] for x in selected), digest(out / "SHA256SUMS"))


if __name__ == "__main__":
    prepare(*(Path(x).resolve() for x in sys.argv[1:]))
