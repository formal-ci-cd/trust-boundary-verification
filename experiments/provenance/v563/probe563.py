"""Only fictional read-only workflows. Source data supply equality multiplicities, not YAML."""

import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

from labels563 import D, V, digest, encode, groups, label, need, summary

sys.path[:0] = [str(V / "v554"), str(V / "v531")]
from check531 import ands, atom
from check554 import verify
from make531 import DOWN, UP
from observe531 import read_file


def counts(rows):
    need(encode(summary(rows)) == (D / "label-counts.json").read_bytes(), "population")
    out = {}
    for name, block in groups(rows):
        c = Counter()
        for row in block:
            if label(row) not in ("overlap", "disjoint"):
                continue
            a, b = row
            # Keep equality and ordering within the definition pair. Never copy the names.
            ids = {}
            for _, _, n in a + b:
                ids.setdefault(n, len(ids))
            need(len(ids) == len({k.lower() for k in ids}), "case-only change")
            c.update(f"{ids[x]}_{ids[y]}" for _, _, x in a for _, _, y in b)
        out[name] = dict(c)
    return out


def make(key):
    a, b = map(int, key.split("_"))
    return f"""name: Fixed paper note
on: push
permissions: {{contents: read}}
jobs:
  send:
    runs-on: ubuntu-latest
    steps:
      - run: echo NOTE > note.txt
      - uses: {UP}
        with: {{name: note-{a}, path: note.txt}}
  view:
    runs-on: ubuntu-latest
    needs: send
    steps:
      - uses: {DOWN}
        continue-on-error: true
        with: {{name: note-{b}, path: received}}
      - run: cat received/note.txt
        continue-on-error: true
""".encode()


def formulas():
    # Outcome labels use the step result and the file; no receipt atom is assumed to exist.
    f = "file_j1_" + atom("/workspace/received/note.txt")
    defs = {
        "fin": "(pc_j0 in {done,skipped,cancelled,failed} & pc_j1 in {done,skipped,cancelled,failed})"
    }
    for k, success in [("got", True), ("miss", False)]:
        status = atom("success" if success else "failure")
        defs[k] = ands(
            [
                "pc_j0 = done",
                "pc_j1 = done",
                "object_0",
                "outcome_j0_s1 = " + atom("success"),
                "outcome_j1_s0 = " + status,
                "outcome_j1_s1 = " + status,
                ("" if success else "!") + f,
            ]
        )
    defs["outside"] = "(fin & !(got | miss))"
    checks = ["FALSE", "AG !got", "AG !miss", "AG !outside"]
    text = (
        "\nDEFINE\n"
        + "".join(f"  {k} := {expr};\n" for k, expr in defs.items())
        + "".join(f"CTLSPEC NAME t{i} := {expr};\n" for i, expr in enumerate(checks))
    )
    return text.encode(), checks


def config(required):
    cfg = {
        "cache_inventory_complete": True,
        "disable_cancel_input": True,
        "operation_outcome": True,
        "repository_default_write": False,
    }
    if required:
        cfg["require_artifact_selection"] = True
    return encode(cfg)


def generate(b, out, required):
    out.mkdir(parents=True)
    n = read_file(D / "weights.json")
    cfg = config(required)
    solver = Path(shutil.which("NuSMV"))
    extra, q = formulas()
    answers = {}
    for k in sorted(set().union(*n.values())):
        d = out / k
        d.mkdir()
        (d / "note.yml").write_bytes(make(k))
        (d / "settings.json").write_bytes(cfg)
        with (d / "compile.log").open("xb") as f:
            subprocess.run(
                [
                    b,
                    "compile",
                    "note.yml",
                    "--scenario",
                    "settings.json",
                    "--output",
                    "note.smv",
                ],
                cwd=d,
                stdout=f,
                stderr=f,
                check=True,
            )
        m = read_file(d / "note.smv.map.json")
        need([j["id"] for j in m["ir"]["jobs"]] == ["send", "view"], "job binding")
        raw = (d / "note.smv").read_bytes()
        probe, data = verify(solver, d, raw, extra, "check")
        need(set(q) == set(data), "probes")
        answers[k] = {
            "yaml": digest(make(k)),
            "model": digest(raw),
            "probe": probe,
            "answers": [data[x] for x in q],
        }
    doc = {
        "compiler": digest(b.read_bytes()),
        "solver": digest(solver.read_bytes()),
        "settings": digest(cfg),
        "queries": digest(extra),
        "rows": answers,
    }
    (out / "probe.json").write_bytes(encode(doc))
    file = D / ("required.json" if required else "free.json")
    if file.exists():
        need(encode(doc["rows"]) == encode(read_file(file)["rows"]), "replay")
    return doc


def compare(data, required):
    need(data["settings"] == digest(config(required)), "assumptions")
    n = read_file(D / "weights.json")
    need(
        set(data["rows"]) == set().union(*n.values())
        and data["queries"] == digest(formulas()[0]),
        "roster",
    )
    for k, v in data["rows"].items():
        a, b = k.split("_")
        need(
            v["yaml"] == digest(make(k))
            and encode(v["answers"])
            == encode([False, a != b, required and a == b, True]),
            k,
        )
    print(
        "distinct isolated controls",
        len(data["rows"]),
        "same/different",
        sum(a == b for a, b in (k.split("_") for k in data["rows"])),
        sum(a != b for a, b in (k.split("_") for k in data["rows"])),
    )
    for name, counts_ in n.items():
        print(
            name,
            sum(counts_.values()),
            sum(c for k, c in counts_.items() if k.split("_")[0] == k.split("_")[1]),
        )


if __name__ == "__main__":
    if len(sys.argv) == 2:
        sys.stdout.buffer.write(encode(counts(read_file(Path(sys.argv[1])))))
    else:
        for required in (False, True):
            arm = "required" if required else "free"
            data = (
                generate(
                    Path(sys.argv[1]).resolve(),
                    Path(sys.argv[2]).resolve() / arm,
                    required,
                )
                if len(sys.argv) == 3
                else read_file(D / (arm + ".json"))
            )
            compare(data, required)
