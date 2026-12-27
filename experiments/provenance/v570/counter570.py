"""Condition on generation, never on transfer. The fixtures are data only."""

import shutil
import subprocess
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / "v564"), str(V / "v554"), str(V / "v531")]
from check531 import ands, atom
from check554 import verify
from inputs564 import cfg, pair
from observe531 import digest, encode, need, read_file

CHOICES = ("a", "b", "ab")
CASES = ("xor", "all", *CHOICES)
GATES = ("ab", "a", "b", "")
FILES = ("a", "b")


def fixture(case, gate, assume):
    settings = cfg()
    settings["assume_upload_input"] = assume
    files = pair("base")
    if case in ("xor", "all"):
        selection = (
            '("a", "b")'
            if case == "all"
            else '("a",) if int(os.environ["GITHUB_RUN_ID"]) % 2 == 0 else ("b",)'
        )
        body = f"""python3 - <<'PY'
import os
from pathlib import Path
out = Path("out")
out.mkdir()
names = {selection}
for name in names:
    (out / (name + ".txt")).write_text("NOTE\\n")
PY"""
    else:
        body = "mkdir -p out\n" + "\n".join(
            "echo NOTE > out/" + x + ".txt" for x in case
        )
    source = (
        files["source.yml"]
        .decode()
        .replace(
            "echo NOTE-A > note.txt",
            "|\n          " + body.replace("\n", "\n          "),
        )
        .replace("path: note.txt", "path: out/")
    )
    for f in FILES:
        source += f"      - run: cat out/{f}.txt\n"
        if f not in gate:
            source += "        continue-on-error: true\n"
    files["source.yml"] = source.encode()
    files["reader.yml"] = files["reader.yml"].split(b"      - name: Observe note")[0]
    files["settings.json"] = encode(settings)
    return files


def specs():
    defs = {
        "fin": "(pc_j0 in {done,failed,skipped,cancelled} & pc_j1 in {done,failed,skipped,cancelled})",
        "ready": "(pc_j0 = s1 & outcome_j0_s0 = " + atom("success") + ")",
    }
    for mask in CHOICES:
        defs["src_" + mask] = ands(
            [
                "ready",
                *[
                    ("" if f in mask else "!")
                    + "file_j0_"
                    + atom("/workspace/out/" + f + ".txt")
                    for f in FILES
                ],
            ]
        )
    defs["single"] = "(src_a | src_b)"
    defs["nonempty"] = "(single | src_ab)"
    q = {
        "init": "FALSE",
        "B": "AG !pr_artifact_boundary",
        "cause": "AG !(pr_artifact_boundary & !pr_object_restored)",
    }
    for key in ("ready", "single", "nonempty", "src_a", "src_b", "src_ab"):
        q[key + "_exists"] = f"AG !{key}"
        q[key + "_blocked"] = f"AG !({key} & !(EF fin))"
        q[key + "_B"] = f"AG !({key} & EF pr_artifact_boundary)"
        q[key + "_yes"] = f"AG !({key} & EF (fin & pr_artifact_boundary))"
        q[key + "_no"] = f"AG !({key} & EF (fin & !pr_artifact_boundary))"
    extra = "DEFINE\n" + "".join(f"  {key} := {v};\n" for key, v in defs.items())
    extra += "".join(f"CTLSPEC NAME q_{key} := {v};\n" for key, v in q.items())
    return q, extra.encode()


def run(b, out):
    out.mkdir()
    solver = Path(shutil.which("NuSMV"))
    q, extra = specs()
    rows = {}
    for case in CASES:
        for gate in GATES:
            for assume in (False, True):
                key = f"{case}-{gate or 'none'}-{int(assume)}"
                d = out / key
                d.mkdir()
                inputs = fixture(case, gate, assume)
                for name, content in inputs.items():
                    (d / name).write_bytes(content)
                with (d / "compile.log").open("xb") as log:
                    subprocess.run(
                        [
                            b,
                            "compile",
                            "source.yml",
                            "reader.yml",
                            "--scenario",
                            "settings.json",
                            "--output",
                            "pair.smv",
                        ],
                        cwd=d,
                        stdout=log,
                        stderr=log,
                        check=True,
                    )
                model = (d / "pair.smv").read_bytes()
                m = read_file(d / "pair.smv.map.json")
                jobs = m["ir"]["jobs"]
                need([j["id"] for j in jobs] == ["send", "collect"], "order")
                shape = [s["operations"][0]["kind"] for s in jobs[0]["steps"]]
                need(
                    shape
                    == [
                        "Opaque" if case in ("xor", "all") else "Program",
                        "Upload",
                        "Program",
                        "Program",
                    ],
                    shape,
                )
                need(
                    b"CTLSPEC NAME no_pr_artifact_boundary := AG !pr_artifact_boundary;"
                    in model,
                    "B",
                )
                probe, values = verify(solver, d, model, extra, "check")
                need(
                    len(values) == len(q) and values.keys() == set(q.values()),
                    "answers",
                )
                answers = {k: not values[v] for k, v in q.items()}
                rows[key] = {
                    "inputs": {n: digest(x) for n, x in inputs.items()},
                    "model": digest(model),
                    "probe": probe,
                    "reach": answers,
                    "diagnostics": sorted({x["code"] for x in m["ir"]["diagnostics"]}),
                }
    data = {
        "rows": rows,
        "compiler": digest(b.read_bytes()),
        "solver": digest(solver.read_bytes()),
        "ctl": digest(extra),
    }
    (out / "result.json").write_bytes(encode(data))
    return data


if __name__ == "__main__":
    run(*(Path(x).resolve() for x in sys.argv[1:]))
