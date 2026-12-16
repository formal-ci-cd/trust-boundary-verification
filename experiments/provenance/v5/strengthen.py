"""Prove auxiliary claims together with the goal. Never assume the auxiliary facts."""

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

from check_models import digest, require

# isort: split
from cohort import load, objects, receipt

COMMAND = b"""read_model -i model.smv
go_bmc
echo INITCHECK
check_invar_bmc_inc -a zigzag -k 1 -p "FALSE"
echo PROVE
check_invar_bmc_inc -a zigzag -k 8 -p "!v5_bad"
echo COMPLETE
quit
"""


def controls():
    pre = """on: push
jobs:
  sample:
    runs-on: ubuntu-latest
"""
    upload = """      - uses: actions/upload-artifact@v4
        with:
          name: bundle
          path: dist/item
"""
    download = """      - uses: actions/download-artifact@v4
        with:
          name: bundle
          path: out
      - run: cat out/item
"""
    for positive in (False, True):
        save = "      - run: echo blue > dist/item\n" + upload
        yield (
            "member",
            positive,
            pre + "    steps:\n" + (save + download if positive else download + save),
            [prefix(0, 0, 1 if positive else 3)],
        )
        cond = "true" if positive else "matrix.name == 'blue'"
        yield (
            "object",
            positive,
            pre
            + """    strategy:
      matrix:
        name: [amber, blue]
    steps:
      - uses: actions/cache@v4
        if: """
            + cond
            + """
        with:
          key: common
          path: dist
      - run: echo blue > dist/item
""",
            blocked([0]),
        )


def prefix(obj, j, s):
    labels = ", ".join(["waiting", *(f"s{i}" for i in range(s + 1))])
    return f"(object_{obj} & (pc_j{j} in {{{labels}}}))"


def blocked(ids):
    return [f"object_{i}{s}" for i in ids for s in ("", "_armed")]


def probe(base, aux, d, expected, goal="v3_received"):
    src = base + "\nDEFINE\n  v5_bad := " + " | ".join([goal, *aux]) + ";\n"
    f = d / "model.smv"
    f.write_text(src)
    (d / "commands").write_bytes(COMMAND)
    p = subprocess.run(
        ["NuSMV", "-int"],
        input=COMMAND,
        cwd=d,
        timeout=150,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    (d / "solver.log").write_bytes(p.stdout)
    log = p.stdout.decode().replace("NuSMV > ", "")
    require(
        p.returncode == 0
        and not re.search(
            r"error|aborting|undefined|not well typed|unknown command", log, re.IGNORECASE
        ),
        "solver",
    )
    require(
        re.findall(r"^(INITCHECK|PROVE|COMPLETE) *$", log, re.MULTILINE)
        == ["INITCHECK", "PROVE", "COMPLETE"],
        "markers",
    )
    require(
        re.findall(r"^-- invariant (\S+) +is (true|false) *$", log, re.MULTILINE)
        == [("FALSE", "false"), ("!v5_bad", expected)],
        "proof",
    )
    require("-> State: 1.1 <-" in log, "empty")
    return {
        "base": hashlib.sha256(base.encode()).hexdigest(),
        "formula": digest(f),
        "result": expected,
        "auxiliary_terms": len(aux),
    }


def run(root, mode, d):
    if mode == "control":
        d.mkdir()
        record = {}
        for kind, positive, src, aux in controls():
            tag = kind + str(int(positive))
            w = d / tag
            w.mkdir()
            (w / "test.yml").write_text(src)
            subprocess.run(
                [
                    (root / "five").resolve(),
                    "compile",
                    "test.yml",
                    "--trace-" + kind + "-receipts",
                    "--output",
                    "plain.smv",
                ],
                cwd=w,
                check=True,
                capture_output=True,
            )
            m = load(w / "plain.smv.map.json")
            require(m.get(kind + "_receipts"), "empty receipt")
            base = (objects.questions if kind == "object" else receipt.measure)(
                m, (w / "plain.smv").read_text()
            )[0]
            record[tag] = probe(base, aux, w, "false" if positive else "true")
            if positive:
                record[tag + "-direct"] = probe(base, [], dsub(w, "direct"), "false")
            print(tag, "ok")
        (d / "control.json").write_text(json.dumps(record, indent=2))
    else:
        checks = load(d / "control.json")
        require(len(checks) == 6, "calibration")
        cases = {}
        initial = load(root / "c5/initial.json")
        for kind, i, aux in [
            ("object", "294", blocked([0, 2, 4])),
            ("member", "352", [prefix(0, 0, 10)]),
        ]:
            row = initial[kind][i]
            require(row["existence"] == "unknown" and row["invariant"] == "proved", "baseline")
            f = root / "c5" / kind / (i + ".smv")
            require(row["model"] == digest(f), "model")
            result = probe(f.read_text(), aux, dsub(d, kind), "true")
            require(result["base"] == digest(f), "translation")
            cases[kind] = result
            print(kind, "proved")
        (d / "results.json").write_text(
            json.dumps(
                {
                    "controls": checks,
                    "claims": cases,
                    "command": hashlib.sha256(COMMAND).hexdigest(),
                },
                indent=2,
            )
            + "\n"
        )


def dsub(d, key):
    path = d / key
    path.mkdir()
    return path


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]))
