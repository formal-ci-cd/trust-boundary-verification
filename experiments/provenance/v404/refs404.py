"""Probe the same run-level branch comparison on both commands of a composite."""

import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v382"))
from panel382 import base, dump, encode, need, read, sha

ROWS = {
    "main": ("push", "main", "main", True),
    "other": ("push", "release", "main", False),
    "pull": ("pull_request", "main", "main", False),
    "case": ("push", "Feature/Red", "feature/red", True),
    "free": ("push", None, "feature/green", None),
}


def cases():
    for k, reverse, negative, depth in product(ROWS, (0, 1), (0, 1), (0, 1, 2)):
        event, branch, test, equal = ROWS[k]
        left = "github.ref"
        right = "'refs/heads/" + test + "'"
        if reverse:
            left, right = right, left
        cond = left + (" != " if negative else " == ") + right
        run = {"run": "run0", "event": event, "fork": False, "runner_os": "Linux"}
        if branch:
            run["base_branch"] = branch
        data = {
            "settings.json": encode(
                {
                    "runs": [run],
                    "operation_outcome": True,
                    "disable_cancel_input": True,
                    "cache_inventory_complete": True,
                }
            )
        }
        body = [
            {"shell": "bash", "run": "echo ok > note.txt"},
            {
                "uses": "actions/upload-artifact@v4",
                "with": {"name": "memo", "path": "note.txt"},
            },
        ]

        def call(i):
            return [{"uses": f"lab/note{i}@v1"}]

        steps = call(0) if depth else body
        for step in steps:
            step["if"] = cond
        data["source.yml"] = encode(
            {
                "name": "Notes",
                "on": event,
                "jobs": {"make": {"runs-on": "ubuntu-latest", "steps": steps}},
            }
        )
        refs = {}
        for i in range(depth):
            path = f"note{i}.yml"
            data[path] = encode(
                {
                    "name": "Notes",
                    "description": "sample",
                    "runs": {
                        "using": "composite",
                        "steps": body if i == depth - 1 else call(i + 1),
                    },
                }
            )
            refs[f"lab/note{i}@v1"] = {"path": path, "sha256": sha(data[path])}
        if refs:
            data["actions.json"] = encode(refs)
        on = equal is None or equal != bool(negative)
        off = equal is None or not on
        yield (
            f"{k}-{reverse}{negative}-{depth}",
            data,
            {"run": on, "saved": on, "skipped": off, "partial": False, "done": True},
        )


def signature():
    return sha(
        encode(
            {
                k: [{n: sha(v) for n, v in data.items()}, want]
                for k, data, want in cases()
            }
        )
    )


def one(d, b, k, data, audit):
    x = d / k
    cmd = [
        str(b),
        "compile",
        "source.yml",
        "--scenario",
        "settings.json",
        "--output",
        "pair.smv",
    ]
    if "actions.json" in data:
        cmd += ["--composite-sources", "actions.json"]
    if not audit:
        x.mkdir()
        for n, value in data.items():
            (x / n).write_bytes(value)
        dump(x / "compile.json", base.run(cmd, x, "compile"))
    need(all((x / n).read_bytes() == v for n, v in data.items()), k)
    rec = read((x / "compile.json").read_bytes())
    need(rec["cmd"] == cmd and type(rec["code"]) is int, k)
    if rec["code"]:
        msg = (x / "compile.log").read_text().strip()
        need("呼出し条件" in msg and not (x / "pair.smv").exists(), (k, msg))
        return {"rejection": msg}
    raw = (x / "pair.smv").read_bytes()
    mapping = (x / "pair.smv.map.json").read_bytes()
    m = read(mapping)
    need(len(m["objects"]) == 1 and len(m["ir"]["jobs"]) == 1, "shape")
    row = {
        "model": sha(raw),
        "mapping": sha(mapping),
        "diagnostics": [v["code"] for v in m["ir"]["diagnostics"]],
    }
    head, mark, _ = raw.partition(b"CTLSPEC NAME ")
    need(mark and b"obs404_" not in head, "probe")
    a = "outcome_j0_s0 = v" + b"success".hex()
    sx = "v" + b"skipped".hex()
    skipped = f"outcome_j0_s0 = {sx} & outcome_j0_s1 = {sx}"
    expr = {
        "run": a,
        "saved": "object_0",
        "skipped": skipped,
        "partial": f"pc_j0 = done & (({a}) xor object_0)",
        "done": "pc_j0 = done",
    }
    props = {s: f"AG !obs404_{s}" for s in expr}
    probe = (
        head
        + (
            "DEFINE\n"
            + "".join(f"  obs404_{n} := {v};\n" for n, v in expr.items())
            + "CTLSPEC FALSE;\n"
            + "".join(f"CTLSPEC {v};\n" for v in props.values())
        ).encode()
    )
    cmd = ["NuSMV", "-ctt", "-dcx", "check.smv"]
    if not audit:
        (x / "check.smv").write_bytes(probe)
        dump(x / "run.json", base.run(cmd, x, "trial"))
    rec = read((x / "run.json").read_bytes())
    need(
        rec["cmd"] == cmd
        and rec["code"] == 0
        and (x / "check.smv").read_bytes() == probe,
        "run",
    )
    log = (x / "trial.log").read_bytes()
    ans, _ = base.parse(log.decode(), {"properties": props})
    return {**row, "answers": ans, "probe": sha(probe), "log": sha(log)}


def check(out, after):
    rows = out["rows"]
    need(
        out["pin"] == signature()
        and out["solver"] == base.SOLVER
        and rows.keys() == {k for k, _, _ in cases()}
        and len(rows) == 60,
        "scope",
    )
    differences = []
    count = 0
    for k, y, want in cases():
        r = rows[k]
        if not after and not k.endswith("-0"):
            need("呼出し条件" in r["rejection"], k)
            continue
        count += 1
        need(
            r["model"] == rows[k[:-1] + "0"]["model"]
            and "ref-context" in r["diagnostics"],
            k,
        )
        for name, v in want.items():
            if v != r["answers"][name]:
                differences.append((k, name))
    print(
        count,
        "accepted",
        len(rows) - count,
        "rejected",
        len(differences),
        "differences",
        differences[:5],
        flush=True,
    )
    if after:
        need(not differences, "new answers")


def main(d, b, after, audit):
    def versions():
        return {
            "bin": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        }

    if not audit:
        d.mkdir()
    out = versions()
    with ThreadPoolExecutor(3) as pool:
        tasks = {k: pool.submit(one, d, b, k, y, audit) for k, y, _ in cases()}
        rows = {k: f.result() for k, f in tasks.items()}
    need(out == versions(), "tools")
    out.update(rows=rows, pin=signature())
    if not audit:
        dump(d / "results.json", out)
    need(out == read((d / "results.json").read_bytes()), "logged")
    check(out, after)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for n in ("before", "after"):
            check(read((D / (n + ".json")).read_bytes()), n == "after")
    else:
        main(
            Path(sys.argv[1]),
            Path(sys.argv[2]).resolve(),
            sys.argv[3] == "after",
            "--audit" in sys.argv,
        )
