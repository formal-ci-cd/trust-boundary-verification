"""Study the projection R (receipt), G (gain at receipt) and B (fork-conditioned boundary)."""

import shutil
import subprocess
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / "v531"), str(V / "v554")]
from check531 import ands, files, settings
from check554 import verify
from observe531 import digest, encode, need, read_file

EXTRA = ("same_only", "external_only", "both_write")


def variant(tag):
    name = "base" if tag in EXTRA else tag
    items = files()
    if tag == "both_write":
        items["base-source.yml"] = items["base-source.yml"].replace(
            b"contents: read", b"contents: write"
        )
    if tag in ("same_only", "external_only"):
        op = b"==" if tag == "same_only" else b"!="
        items["base-reader.yml"] = items["base-reader.yml"].replace(
            b"== 'success'",
            b"== 'success' && github.event.workflow_run.head_repository.full_name "
            + op
            + b" github.repository",
        )
    return name, items


def test(m):
    group = m["object_receipts"]
    objs = {o["id"]: o for o in m["objects"]}

    def write(job):
        [guard] = {s["privilege_guard"] for s in m["use_sites"] if s["job"] == job}
        return guard

    takes = []
    gains = []
    for r in group:
        src = objs[r["object"]]["job"]
        dst = r["job"]
        need(
            m["ir"]["jobs"][src]["run"] == 0 and m["ir"]["jobs"][dst]["run"] == 1,
            "runs",
        )
        takes.append(r["received"])
        gains.append(ands([r["received"], "!" + write(src), write(dst)]))
    defs = {
        "fin": ands(
            [
                f"pc_j{i} in {{done,failed,skipped,cancelled}}"
                for i in range(len(m["ir"]["jobs"]))
            ]
        ),
        "receipt": " | ".join(takes),
        "gain": " | ".join(gains),
    }
    q = {
        "initial": "FALSE",
        "exists": "AG !fin",
        "invalid": "AG !(gain & !receipt)",
        "link": "AG (pr_artifact_boundary <-> (fork_r0 & gain))",
    }
    for key in ("receipt", "gain", "pr_artifact_boundary"):
        q[key + "_some"] = f"AG !(fin & {key})"
        q[key + "_without"] = f"AG !(fin & !{key})"
    code = (
        "\nDEFINE\n"
        + "".join(f"  {n} := {x};\n" for n, x in defs.items())
        + "".join(f"CTLSPEC NAME audit_{n} := {x};\n" for n, x in q.items())
    )
    return code.encode(), q


def decode(row):
    if row["probe"] is None:
        return None
    v = row["answers"]
    need(
        v["initial"] is False
        and v["exists"] is False
        and v["invalid"] is True
        and v["link"] is True,
        "initial and link",
    )
    output = []
    for key in ("receipt", "gain", "pr_artifact_boundary"):
        yes, no = v[key + "_some"], v[key + "_without"]
        need(type(yes) is bool and type(no) is bool and not (yes and no), "termination")
        output.append("0" if yes else "1" if no else "?")
    return "".join(output)


def run(b, out):
    out.mkdir()
    rows = {}
    solver = Path(shutil.which("NuSMV"))
    originals = read_file(V / "v531/records.json")["rows"]
    for tag in [*read_file(V / "v531/observed.json")["pairs"], *EXTRA]:
        name, items = variant(tag)
        results = []
        for fork in [False, True]:
            d = out / (tag + str(int(fork)))
            folder = d / ".github/workflows"
            folder.mkdir(parents=True)
            for filename, data in items.items():
                (folder / filename).write_bytes(data)
            cfg = settings(name, False, True, fork)
            (d / "settings.json").write_bytes(encode(cfg))
            cmd = [
                b,
                "compile",
                *[f".github/workflows/{name}-{x}.yml" for x in ["source", "reader"]],
                "--scenario",
                "settings.json",
                "--output",
                "pair.smv",
            ]
            proc = subprocess.run(cmd, cwd=d, capture_output=True, check=False)
            (d / "log").write_bytes(proc.stdout + proc.stderr)
            if proc.returncode:
                need(
                    tag == "absent" and b"no-object-candidate" in proc.stderr,
                    (tag, proc.stderr[-100:]),
                )
                row = {"probe": None, "reason": "no-object-candidate"}
            else:
                m = read_file(d / "pair.smv.map.json")
                raw = (d / "pair.smv").read_bytes()
                if tag not in EXTRA:
                    need(
                        digest(raw) == originals[f"{tag}-0-{int(fork)}"]["smv"],
                        "model identity",
                    )
                extra, q = test(m)
                probe, actual = verify(solver, d, raw, extra, "gain")
                need(
                    len(actual) == len(q) and set(q.values()) == actual.keys(),
                    (tag, set(actual) ^ set(q.values())),
                )
                row = {
                    "probe": probe,
                    "model": digest(raw),
                    "formulas": digest(extra),
                    "answers": {k: actual[x] for k, x in q.items()},
                }
            results.append(row)
        rows[tag] = results
        print(tag, *map(decode, results))
    data = {
        "solver": digest(solver.read_bytes()),
        "compiler": digest(b.read_bytes()),
        "rows": rows,
    }
    (out / "controls.json").write_bytes(encode(data))
    if (D / "controls.json").exists():
        need(
            encode(rows) == encode(read_file(D / "controls.json")["rows"]),
            "control replay",
        )


if __name__ == "__main__":
    run(*(Path(x).resolve() for x in sys.argv[1:]))
