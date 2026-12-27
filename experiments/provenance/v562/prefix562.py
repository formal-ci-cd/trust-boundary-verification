"""After-send forecast without any receiver input to the source conditions."""

import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "v531"))
from check531 import atom
from control562 import (
    D,
    V,
    ands,
    digest,
    encode,
    files,
    need,
    read_file,
    settings,
    verify,
)


def build(m, completed):
    jobs = m["ir"]["jobs"]
    [j] = [i for i, r in enumerate(jobs) if r["run"] == 1]
    need(jobs[j]["id"] == "collect" and j == len(jobs) - 1, "consumer")
    entry = [f"pc_j{j} = waiting"]
    need(
        set(completed) == {r["id"] for r in jobs if r["run"] == 0 and r["steps"]},
        "producer binding",
    )
    for i, job in enumerate(jobs[:j]):
        if job["steps"]:
            term = {"success": "done", "failure": "failed", "skipped": "skipped"}[
                completed[job["id"]]
            ]
            entry.append(f"pc_j{i} = {term}")
        else:
            entry.append(f"pc_j{i} in {{done,failed,skipped,cancelled}}")
    observed = []
    for i, step in enumerate(jobs[j]["steps"]):
        for a in step["operations"]:
            if a["kind"] == "Download":
                var = f"file_j{j}_" + atom(a["path"] + "/note.txt")
                need(a["name"] and var + "_shared" in m["variables"], "site")
                observed.append(
                    ands(
                        [
                            f"outcome_j{j}_s{i} = " + atom("success"),
                            var,
                            var + "_shared",
                        ]
                    )
                )
    need(observed, "observable")
    defs = {
        "frontier": ands(entry),
        "fin": ands(
            [f"pc_j{i} in {{done,failed,skipped,cancelled}}" for i in range(len(jobs))]
        ),
        "delivery": " | ".join(observed),
    }
    q = {
        "initial": "FALSE",
        "feasible": "AG !frontier",
        "stuck": "AG !(frontier & !(EF fin))",
        "got": "AG !(frontier & EF (fin & delivery))",
        "none": "AG !(frontier & EF (fin & !delivery))",
    }
    if m.get("object_receipts"):
        defs["history"] = " | ".join(r["received"] for r in m["object_receipts"])
        q["consistent"] = "AG (fin -> (history <-> delivery))"
    src = (
        "\nDEFINE\n"
        + "".join(f"  {k} := {x};\n" for k, x in defs.items())
        + "".join(f"CTLSPEC NAME q_{k} := {x};\n" for k, x in q.items())
    )
    return src.encode(), q


def verify_rows(rows):
    actual = read_file(V / "v531/observed.json")["pairs"]
    need(len(rows) == 11 and rows.keys() == actual.keys(), "cohort")
    for tag, row in rows.items():
        got = bool(actual[tag]["downloads"])
        v = {
            "initial": False,
            "feasible": False,
            "stuck": True,
            "got": not got,
            "none": got,
        }
        if tag != "absent":
            v["consistent"] = True
        need(encode(v) == encode(row["answers"]), (tag, row["answers"]))
    print("11 send-side projections, 9 deliveries, 2 without; 10 comparable histories")


def run(b, out):
    out.mkdir()
    obs = read_file(V / "v531/observed.json")["pairs"]
    ref = read_file(V / "v531/records.json")["rows"]
    rows = {}
    for tag, case in obs.items():
        d = out / tag
        folder = d / ".github/workflows"
        folder.mkdir(parents=True)
        for filename, raw in files().items():
            (folder / filename).write_bytes(raw)
        (d / "settings.json").write_bytes(
            encode(settings(tag, False, tag != "absent", False))
        )
        cmd = [
            b,
            "compile",
            *[f".github/workflows/{tag}-{x}.yml" for x in ["source", "reader"]],
            "--scenario",
            "settings.json",
            "--output",
            "pair.smv",
        ]
        subprocess.run(cmd, cwd=d, check=True, capture_output=True)
        raw = (d / "pair.smv").read_bytes()
        need(digest(raw) == ref[f"{tag}-0-0"]["smv"], "model")
        m = read_file(d / "pair.smv.map.json")
        extra, q = build(
            m, {k: x["status"] for k, x in case["jobs"].items() if k != "collect"}
        )
        probe, a = verify(Path(shutil.which("NuSMV")), d, raw, extra, "after")
        need(set(a) == set(q.values()), "query set")
        rows[tag] = {
            "probe": probe,
            "model": digest(raw),
            "answers": {k: a[v] for k, v in q.items()},
        }
    (out / "prefix.json").write_bytes(encode(rows))
    return rows


if __name__ == "__main__":
    if len(sys.argv) > 1:
        x = run(*(Path(v).resolve() for v in sys.argv[1:]))
        if (D / "prefix.json").exists():
            need(encode(x) == (D / "prefix.json").read_bytes(), "replay")
    else:
        x = read_file(D / "prefix.json")
    verify_rows(x)
