"""Compile snapshot inputs. No workflow code, model properties or network access."""

import argparse, re, resource, shutil, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v71"))
from convert import inputs, scan, SOLVER, reason
from roots import digest, check, read, write


def target(e):
    return e["kind"] == "action" and re.fullmatch(
        r"actions/(?:upload-artifact(?:/merge)?|download-artifact|cache(?:/save|/restore)?)@.+",
        e["ref"],
        re.I,
    )


def definitions(g):
    ids = {e["src"] for e in g["edges"] if target(e)}
    refs = {}
    for e in g["edges"]:
        if (
            e.get("mode") == "external"
            and e["status"] == "ok"
            and e["kind"] == "action"
            and e["dst"] in ids
            and g["nodes"][e["src"]]["kind"] == "workflow"
        ):
            h = g["nodes"][e["dst"]]["sha"]
            check(refs.setdefault(e["ref"], h) == h, "ambiguous reference")
    return refs


def trial(a, k, arm, extra=None):
    d = a.dest / k / arm
    files, refs = inputs(a.workflows[k], "snapshot")
    args = [
        "compile",
        "./input.yml",
        *scan.FLAGS,
        "--output",
        "model.smv",
        "--assume-upload-input",
    ]
    for n, p in sorted(refs.items()):
        args += ["--workflow-source", n + "=" + p]
    if extra is not None:
        if arm == "composite":
            spec = {}
            for n, h in extra.items():
                p = "definitions/" + h
                spec[n] = dict(path=p, sha256=h)
                files[p] = h
            args += ["--composite-sources", "extra.json"]
        else:
            spec = extra
            args += ["--matrix-domain", "extra.json"]
    if not a.audit:
        d.mkdir(parents=True)
        for p, h in files.items():
            out = d / p
            check(out.resolve().is_relative_to(d.resolve()), "outside")
            out.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(a.store / "blobs" / h, out)
        if extra is not None:
            write(d / "extra.json", spec)
        with (d / "compile.log").open("xb") as f:
            status = subprocess.run(
                [a.binary, *args],
                cwd=d,
                stdin=subprocess.DEVNULL,
                stdout=f,
                stderr=subprocess.STDOUT,
            ).returncode
        r = dict(flags=args, exit=status, compiler_log=digest(d / "compile.log"))
        if status == 0:
            try:
                proc = subprocess.run(
                    ["NuSMV", "-int"],
                    cwd=d,
                    input=b"read_model -i model.smv\nflatten_hierarchy\nshow_vars -s\necho FINISHED\nquit\n",
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    timeout=120,
                )
                r["load_exit"], data = proc.returncode, proc.stdout
            except subprocess.TimeoutExpired as exc:
                r["load_exit"], data = "timeout", exc.stdout or b""
            (d / "load.log").write_bytes(data)
            for p in ["model.smv", "model.smv.map.json", "load.log"]:
                r[p] = digest(d / p)
        write(d / "trial.json", r)
    r = read(d / "trial.json")
    check(
        all(digest(d / p) == h for p, h in files.items())
        and (extra is None or read(d / "extra.json") == spec)
        and r["flags"] == args
        and r["compiler_log"] == digest(d / "compile.log"),
        "input or log",
    )
    if r["exit"]:
        msg = (d / "compile.log").read_text(errors="replace").split("\n")[0]
        category = next(
            (
                code
                for token, code in [
                    ("matrix候補に直接のneeds", "needs"),
                    ("内部id", "inner-id"),
                    ("内部stepの境界", "inner"),
                    ("出力", "outputs"),
                    ("呼出し条件", "caller"),
                    ("動的・長大", "inputs"),
                    ("未解決", "context"),
                ]
                if token in msg
            ),
            reason(msg),
        )
        return dict(status="rejected" if r["exit"] == 1 else "abnormal", error=category)
    for p in ["model.smv", "model.smv.map.json", "load.log"]:
        check(r[p] == digest(d / p), "model or load")
    log = (d / "load.log").read_bytes()
    ok = (
        r["load_exit"] == 0
        and b"NuSMV > FINISHED" in log
        and b"Number of bits:" in log
        and not any(t in log.upper() for t in [b"ERROR", b"UNDEFINED", b"ABORTING"])
    )
    m = read(d / "model.smv.map.json")
    return dict(
        status="flat" if ok else "load-failed",
        model=r["model.smv"],
        mapping=r["model.smv.map.json"],
        jobs=len(m["ir"]["jobs"]),
        **scan.classify(m),
    )


def case(a, k):
    result = {"plain": trial(a, k, "plain")}
    extra = definitions(a.graph[k])
    if extra:
        result["composite"] = trial(a, k, "composite", extra)
    if k in a.conditions:
        result["scenario"] = trial(a, k, "scenario", a.conditions[k])
    return result


def main(a):
    resource.setrlimit(resource.RLIMIT_AS, (12 * 1024**3, 12 * 1024**3))
    check(digest(Path(shutil.which("NuSMV"))) == SOLVER, "solver")
    for p, h in read(HERE.parent / "v71/lock.json")["entries"].items():
        check(digest(a.store / p) == h, p)
    check(
        digest(a.store / "workflows.json")
        == "70003d413c4e1218f3673584e83ccf17760d203f79f55edb680efc1b68d34608",
        "workflow graph",
    )
    a.graph = read(a.store / "resolved.json")
    a.workflows = read(a.store / "workflows.json")
    a.conditions = read(a.scenarios) if a.scenarios else {}
    keys = sorted(a.graph)
    check(
        len(keys) == 1000
        and a.workflows.keys() == a.graph.keys()
        and a.conditions.keys() <= a.graph.keys(),
        "sample",
    )
    if not a.audit:
        a.dest.mkdir()
    with ThreadPoolExecutor(8) as pool:
        rows = dict(zip(keys, pool.map(lambda k: case(a, k), keys), strict=True))
    obj = dict(binary=digest(a.binary), solver=SOLVER, rows=rows)
    out = a.dest / "results.json"
    if not a.audit:
        write(out, obj)
    check(read(out) == obj, "recount")
    print(
        {
            arm: [
                sum(arm in row for row in rows.values()),
                sum(row.get(arm, {}).get("status") == "flat" for row in rows.values()),
            ]
            for arm in ["plain", "composite", "scenario"]
        }
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ["binary", "store", "dest"]:
        p.add_argument(name, type=Path)
    p.add_argument("--audit", action="store_true")
    p.add_argument("--scenarios", type=Path)
    main(p.parse_args())
