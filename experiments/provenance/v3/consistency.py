"""Translation invariants only. Neither a risk oracle nor a workflow executor."""

import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections import Counter
from pathlib import Path

from cohort_v3 import bound_file, digest, lines, load, reconstruct
from levels import atom, save, sha

COMMAND = b"""read_model -i model.smv
go_bmc
echo INITCHECK
check_invar_bmc_inc -a zigzag -k 1 -p "FALSE"
echo SAVECHECK
check_invar_bmc_inc -a zigzag -k 16 -p "!v3_inconsistent"
echo LIVE
check_invar_bmc_inc -a zigzag -k 16 -p "!v3_created"
echo COMPLETE
quit
"""


def probes(m, model):
    violations = []
    objects = set()
    types = Counter()
    for item in m["objects"]:
        name = item["id"]
        outcome = f"outcome_j{item['job']}_s{item['step']}"
        if (
            not re.fullmatch(r"object_\d+", name)
            or name in objects
            or m["variables"][name]["initial"] != "FALSE"
        ):
            raise ValueError("object is not a distinct, initially absent save")
        if outcome not in m["variables"]:
            raise ValueError("missing outcome")
        objects.add(name)
        types["post" if item["post"] else "cache" if item["cache"] else "artifact"] += 1
        violations.append(f"({name} & !({outcome} = {atom('success')}))")
    if not violations or "v3_inconsistent" in model or "v3_created" in model:
        raise ValueError("inapplicable")
    return (
        model
        + "\nDEFINE\n  v3_inconsistent := ("
        + " | ".join(violations)
        + ");\n  v3_created := ("
        + " | ".join(sorted(objects))
        + ");\n"
    ), dict(types)


def decode(log, rc, predicate="!v3_inconsistent", active="!v3_created"):
    text = log.decode(errors="replace").replace("NuSMV > ", "")
    missing = dict(invariant="unknown", existence="unknown")
    if rc not in (0, 124) or re.search(
        r"error|\bundefined\b|aborting|not well typed|cannot assign|unknown command", text, re.I
    ):
        return missing
    keys = ["INITCHECK", "SAVECHECK", "LIVE", "COMPLETE"]
    marks = re.findall(r"^(INITCHECK|SAVECHECK|LIVE|COMPLETE) *$", text, re.M)
    if (rc == 0 and marks != keys) or marks != keys[: len(marks)] or len(marks) < 2:
        return missing
    blocks = re.split(r"^(?:INITCHECK|SAVECHECK|LIVE|COMPLETE) *$", text, flags=re.M)[1:]

    def answer(idx, expected):
        if idx + 1 >= len(marks):
            return "unknown"
        results = re.findall(r"^-- invariant (.*?) +is (true|false) *$", blocks[idx], re.M)
        if len(results) != 1 or results[0][0].strip() != expected:
            return "unknown"
        v = results[0][1]
        if v == "false":
            if "-> State: " not in blocks[idx]:
                return "unknown"
            if expected != "FALSE" and not re.search(
                r"^\s*" + expected[1:] + r" = TRUE\s*$", blocks[idx], re.M
            ):
                return "unknown"
        return v

    if answer(0, "FALSE") != "false":
        return missing
    return dict(
        invariant={"true": "proved", "false": "counterexample"}.get(
            answer(1, predicate), "unknown"
        ),
        existence={"true": "absent", "false": "present"}.get(answer(2, active), "unknown"),
    )


def controls(binary, out):
    out.mkdir()
    expected = {
        "normal": ("proved", "present"),
        "skip": ("proved", "absent"),
        "fault": ("counterexample", "present"),
    }
    for name, goal in expected.items():
        d = out / name
        d.mkdir()
        condition = "false" if name == "skip" else "true"
        (d / "control.yml").write_text(f"""on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo marker > mark.txt
      - uses: actions/upload-artifact@v4
        if: {condition}
        with:
          name: local
          path: mark.txt
""")
        subprocess.run(
            [binary, "compile", "control.yml", "--output", "plain.smv"],
            cwd=d,
            capture_output=True,
            check=True,
        )
        text, types = probes(load(d / "plain.smv.map.json"), (d / "plain.smv").read_text())
        if name == "fault":
            text = text.replace("init(object_0) := FALSE;", "init(object_0) := TRUE;")
        (d / "model.smv").write_text(text)
        p = subprocess.run(
            ["NuSMV", "-int"],
            cwd=d,
            input=COMMAND,
            timeout=90,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        (d / "solver.log").write_bytes(p.stdout)
        data = decode(p.stdout, p.returncode)
        print(name, data, flush=True)
        if (data["invariant"], data["existence"]) != goal:
            raise ValueError("wrong control answer")


def prepare(binary, old, root, out):
    controls(binary, out)
    previous = lines(root / "accepted/rows.jsonl")
    records = []
    for i, files, name, _ in reconstruct(old, root):
        info = previous[i]
        if not info.get("objects"):
            continue
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            for n, f in files.items():
                shutil.copyfile(f, d / n)
            cmd = [binary, "compile", "./" + name, "--output", "plain.smv"]
            if info["mode"] != "standard":
                cmd += ["--no-job-limit"]
            if info["size"] > 1048576 or info["mode"] in ["shared", "compact"]:
                cmd += ["--share-cache-save-guards", "--constrain-cache-priority"]
            subprocess.run(cmd, cwd=d, capture_output=True, check=True, preexec_fn=bound_file)
            base = sha(d / "plain.smv")
            m = load(d / "plain.smv.map.json")
            model, types = probes(m, (d / "plain.smv").read_text())
            file = out / f"{i}.smv"
            file.write_text(model)
            records.append(
                dict(
                    id=i,
                    types=types,
                    original=base == info["sha"],
                    model=digest(file),
                    size=file.stat().st_size,
                )
            )
    if len(records) != 107:
        raise ValueError("cohort drift")
    save(out / "records.json", records)
    (out / "commands").write_bytes(COMMAND)
    (out / "order").write_text(
        "".join(f"{r['id']}\n" for r in sorted(records, key=lambda r: -r["size"]))
    )
    with (out / "SHA256SUMS").open("x") as f:
        for p in [out / "commands", out / "order", *sorted(out.glob("*.smv"))]:
            print(digest(p), "", p.name, file=f)
    with tarfile.open(out / "input.tar.gz", "x:gz") as t:
        for p in [out / "commands", out / "order", out / "SHA256SUMS", *sorted(out.glob("*.smv"))]:
            t.add(p, arcname=p.name)
    print(len(records), digest(out / "SHA256SUMS"), flush=True)


if __name__ == "__main__":
    prepare(*(Path(p).resolve() for p in sys.argv[1:]))
