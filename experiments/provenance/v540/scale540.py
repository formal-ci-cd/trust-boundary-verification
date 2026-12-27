"""Controlled fan-in with a fixed number of reachability queries."""

import os
import shutil
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v539"))
from design539 import ensure, inputs, sha
from measure539 import answers, read, save, timed


def cohort():
    for n in (1, 2, 4, 6, 8):
        for style in ["chain", "free"] if n > 1 else ["free"]:
            for privilege in (False, True):
                yield (
                    f"{n}-{style}-" + ("write" if privilege else "read"),
                    (n, style, privilege),
                )


def fixture(n, style, write):
    y = inputs("once", "either", True, True, write, True)
    a, step = y["source.yml"].decode().split("  send:\n")
    b, down = y["reader.yml"].decode().split("    steps:\n")
    b += "    steps:\n"
    for i in range(n):
        a += f"  send{i}:\n"
        if style == "chain" and i:
            a += f"    needs: send{i - 1}\n"
        a += step.replace("name: note,", f"name: note{i},").replace(
            "echo alpha", f"echo alpha{i}"
        )
        b += down.replace("name: note\n", f"name: note{i}\n").replace(
            "path: shelf\n", f"path: shelf{i}\n"
        )
    y.update({"source.yml": a.encode(), "reader.yml": b.encode()})
    return y


def one(d, b, k, args, env):
    d.mkdir()
    n = args[0]
    y = fixture(*args)
    for name, raw in y.items():
        (d / name).write_bytes(raw)
    rc, ms = timed(
        d,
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
        "compile",
        env,
    )
    r = {"compile_ms": ms, "inputs": {name: sha(v) for name, v in y.items()}}
    if rc:
        return {**r, "status": "rejected"}
    m = read(d / "pair.smv.map.json")
    o = m["objects"]
    hits = m["object_receipts"]
    ensure(len(o) == len(hits) == n and len(m["ir"]["jobs"]) == n + 1, k)
    by_id = {v["id"]: v["job"] for v in o}
    ensure(
        {(by_id[h["object"]], h["job"], h["step"]) for h in hits}
        == {(i, n, i) for i in range(n)},
        k,
    )
    done = " & ".join(
        f"pc_j{j} in {{done,failed,skipped,cancelled}}" for j in range(n + 1)
    )
    allin = " & ".join(h["received"] for h in hits)
    q = {
        "p_all": "AG !obs_all",
        "p_missing": "AG !obs_missing",
        "p_boundary": "AG !pr_artifact_boundary",
    }
    # NuSMV prints set literals as nested unions. Keep exact answer matching via aliases.
    aliases = f"\nDEFINE\n  obs_all := ({allin});\n  obs_missing := (({done}) & !({allin}));\n".encode()
    raw = (d / "pair.smv").read_bytes()
    core = b"".join(
        x for x in raw.splitlines(keepends=True) if not x.startswith(b"CTLSPEC NAME ")
    )
    ensure(b"CTLSPEC" not in core, k)
    body = (
        core
        + aliases
        + "".join(
            f"CTLSPEC NAME {name} := {value};\n" for name, value in q.items()
        ).encode()
    )
    (d / "test.smv").write_bytes(body)
    save(
        d / "test.smv.map.json",
        {**m, "properties": q, "primary_property": "p_boundary"},
    )
    rc, ms = timed(
        d,
        [
            b,
            "verify",
            "test.smv",
            "--dependency-order",
            "--answers-only",
            "--timeout",
            "30",
            "--log",
            "solver.log",
        ],
        "verify",
        {**env, "RSS_FILE": str(d / "rss.jsonl")},
    )
    r.update(
        ms=ms,
        variables=len(m["variables"]),
        model=sha(raw),
        probe=sha(body),
        diagnostics=sorted({v["code"] for v in m["ir"]["diagnostics"]}),
    )
    if (d / "rss.jsonl").exists():
        import json

        r["solver"] = [
            json.loads(s) for s in (d / "rss.jsonl").read_text().splitlines()
        ]
    if rc and not (d / "verify.out").stat().st_size:
        return {**r, "status": "unknown"}
    doc = read(d / "verify.out")
    if doc["status"] == "timeout":
        return {**r, "status": "timeout"}
    if rc:
        return {**r, "status": "unknown"}
    return {
        **r,
        "status": doc["status"],
        "reach": answers(
            doc, (d / "solver.log").read_bytes(), q, (d / "verify.out").read_text()
        ),
    }


def run(folder, b):
    folder.mkdir()
    exe = Path(shutil.which("NuSMV")).resolve()
    env = dict(os.environ)
    result = {k: [] for k, _ in cohort()}
    for step in range(3):
        if step == 2:
            w = folder / "NuSMV"
            w.write_bytes(
                ("#!" + sys.executable + "\n").encode()
                + (V / "v539/rss539.py").read_bytes()
            )
            w.chmod(0o700)
            env.update(
                PATH=str(folder) + os.pathsep + env["PATH"], REAL_SOLVER=str(exe)
            )
        for k, args in list(cohort())[:: (-1 if step == 1 else 1)]:
            row = one(folder / f"{k}-{step}", b, k, args, env)
            result[k].append(row)
            print(step, k, row["status"], row.get("ms"), row.get("reach"), flush=True)
    save(
        folder / "scale.json",
        {
            "compiler": sha(b.read_bytes()),
            "solver": sha(exe.read_bytes()),
            "rows": result,
        },
    )


if __name__ == "__main__":
    run(*[Path(s).resolve() for s in sys.argv[1:]])
