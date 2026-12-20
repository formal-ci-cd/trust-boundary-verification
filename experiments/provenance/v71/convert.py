"""Offline paired compile/flatten only. Original relative paths retained for direct comparisons."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse, resource, shutil, subprocess, sys
from roots import check, read, write, digest, OLD

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v16"))
import scan

BINARY = "1898e562545d6cd7725568a41d61681aaae5005c28c2a1eadbb6dc882c08bceb"
SOLVER = "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f"


def reason(s):
    for token, code in [
        ("外部再利用workflowの原本", "external"),
        ("No such file or directory", "local"),
        ("matrix", "matrix"),
        ("jobs mapping", "jobs"),
        ("workflow_call", "workflow-call"),
        ("step数", "steps"),
        ("再利用", "reusable"),
        ("Composite", "composite"),
        ("inputs", "inputs"),
        ("permissions", "permissions"),
        ("secrets", "secrets"),
    ]:
        if token in s:
            return code
    return "other"


def inputs(c, mode):
    files = {"input.yml": c["nodes"][0]["sha"]}
    refs = {}
    if mode == "base":
        return files, refs
    queue = [0]
    seen = set()
    while queue:
        src = queue.pop()
        if src in seen:
            continue
        seen.add(src)
        for e in c["edges"]:
            if e["kind"] != "workflow" or e["src"] != src or e["status"] != "ok":
                continue
            if mode == "pinned" and e["how"] != "commit":
                continue
            n = c["nodes"][e["dst"]]
            name = Path(n["path"]).name
            check(
                name.endswith((".yaml", ".yml"))
                and name not in (".", "..")
                and "\\" not in name,
                "workflow path",
            )
            path = (
                f"external/{n['repo']}/{n['commit']}/"
                if (n["repo"], n["commit"])
                != (c["nodes"][0]["repo"], c["nodes"][0]["commit"])
                else ""
            ) + name
            check(path not in files or files[path] == n["sha"], "filename collision")
            files[path] = n["sha"]
            if e["mode"] == "external":
                check(
                    "=" not in e["ref"] and refs.get(e["ref"], path) == path,
                    "name clash",
                )
                refs[e["ref"]] = path
            queue.append(e["dst"])
    return files, refs


def run(a, k, arm, files, refs):
    d = a.dest / k / arm
    args = [
        "compile",
        "./input.yml",
        *scan.FLAGS,
        "--output",
        "model.smv",
        "--assume-upload-input",
    ]
    for name, p in sorted(refs.items()):
        args += ["--workflow-source", name + "=" + p]
    if not a.audit:
        d.mkdir(parents=True)
        for p, h in files.items():
            dest = d / p
            check(dest.resolve().is_relative_to(d.resolve()), "outside")
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(a.store / "blobs" / h, dest)
        with (d / "compile.log").open("xb") as f:
            process = subprocess.run(
                [a.binary, *args],
                cwd=d,
                stdin=subprocess.DEVNULL,
                stdout=f,
                stderr=subprocess.STDOUT,
            )
        result = dict(
            flags=args, exit=process.returncode, compiler_log=digest(d / "compile.log")
        )
        if not process.returncode:
            script = b"read_model -i model.smv\nflatten_hierarchy\nshow_vars -s\necho FINISHED\nquit\n"
            try:
                done = subprocess.run(
                    ["NuSMV", "-int"],
                    cwd=d,
                    input=script,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    timeout=120,
                )
                result["load_exit"] = done.returncode
                text = done.stdout
            except subprocess.TimeoutExpired as error:
                result["load_exit"] = "timeout"
                text = error.stdout or b""
            (d / "load.log").write_bytes(text)
            result["load_log"] = digest(d / "load.log")
        write(d / "trial.json", result)
    r = read(d / "trial.json")
    check(
        all(digest(d / p) == h for p, h in files.items())
        and r["flags"] == args
        and digest(d / "compile.log") == r["compiler_log"],
        "manifest",
    )
    out = dict(exit=r["exit"], files=len(files), status="rejected")
    if r["exit"]:
        out["error"] = (
            reason((d / "compile.log").read_text(errors="replace").split("\n")[0])
            if r["exit"] == 1
            else "abnormal"
        )
        return out
    check(digest(d / "load.log") == r["load_log"], "load log")
    text = (d / "load.log").read_bytes()
    ok = (
        r["load_exit"] == 0
        and b"NuSMV > FINISHED" in text
        and b"Number of bits:" in text
        and not any(t in text.upper() for t in [b"ERROR", b"UNDEFINED", b"ABORTING"])
    )
    p = d / "model.smv.map.json"
    m = read(p)
    out.update(
        scan.classify(m),
        model=digest(d / "model.smv"),
        mapping=digest(p),
        status="flat" if ok else "load-failed",
        load_exit=r["load_exit"],
        jobs=len(m["ir"]["jobs"]),
    )
    return out


def case(a, k):
    c = a.graph[k]
    records = {}
    sets = {}
    for arm in ("base", "pinned", "snapshot"):
        files, refs = inputs(c, arm)
        identity = (tuple(sorted(files.items())), tuple(sorted(refs.items())))
        if identity in sets:
            records[arm] = dict(records[sets[identity]], reuse=sets[identity])
        else:
            records[arm] = run(a, k, arm, files, refs)
            sets[identity] = arm
    o = a.old[k]
    r = records["base"]
    check(
        c["nodes"][0]["sha"] == o["source"]
        and r["exit"] == o["exit"]
        and (
            r["exit"]
            or (
                r["model"] == o["model"]
                and r["mapping"] == o["mapping"]
                and o["flat"] == (r["status"] == "flat")
            )
        ),
        "base mismatch " + k,
    )
    return records


def summarize(a, results):
    summary = dict(
        binary=digest(a.binary),
        solver=digest(Path(shutil.which("NuSMV"))),
        before=OLD,
        inputs=len(results),
        stages={},
    )
    for arm in ("base", "pinned", "snapshot"):
        counter = Counter()
        pressure = Counter()
        direct = Counter()
        change = Counter()
        reasons = Counter()
        for k, rows in results.items():
            r = rows[arm]
            base = rows["base"]
            g = a.table[k]
            ok = r["status"] == "flat"
            counter[r["status"]] += 1
            counter["physical_runs"] += int("reuse" not in r)
            counter["with_dependencies"] += int(r["files"] > 1)
            if g["group"] != "absent":
                direct[r["status"]] += 1
            if ok:
                counter["save"] += int(bool(r["objects"]))
                counter["receive"] += int(bool(r["media"]))
                counter["named"] += int(bool(r["named"]))
            else:
                reasons[r.get("error", r["status"])] += 1
            if base["status"] != "flat":
                pressure[
                    g["error"]
                    + " -> "
                    + ("flat" if ok else r.get("error", r["status"]))
                ] += 1
            elif not ok:
                change["lost"] += 1
            elif base["model"] != r["model"]:
                change["model"] += 1
            elif base["mapping"] != r["mapping"]:
                change["map"] += 1
            else:
                change["unchanged"] += 1
        summary["stages"][arm] = dict(
            counts=counter,
            primary_direct=direct,
            old_rejections=pressure,
            prior_flat=change,
            reasons=reasons,
        )
    return summary


def main(a):
    resource.setrlimit(resource.RLIMIT_AS, (12 * 1024**3, 12 * 1024**3))
    check(
        digest(a.binary) == BINARY and digest(Path(shutil.which("NuSMV"))) == SOLVER,
        "toolchain",
    )
    check(digest(a.baseline / "base/records.json") == OLD, "wrong baseline")
    a.graph = read(a.store / "workflows.json")
    a.old = {r["key"]: r for r in read(a.baseline / "base/records.json")}
    a.table = {r["key"]: r for r in read(a.baseline / "table/local.json")}
    check(
        a.graph.keys() == a.table.keys() == a.old.keys() and len(a.graph) == 1000,
        "sample",
    )
    keys = sorted(a.graph)
    if a.small:
        keys = sorted(
            {
                x
                for cat in ["local", "external", "matrix", "jobs", None]
                for x in [k for k in keys if a.table[k]["error"] == cat][:3]
            }
        )
    if not a.audit:
        a.dest.mkdir()
    with ThreadPoolExecutor(a.workers) as pool:
        results = dict(zip(keys, pool.map(lambda k: case(a, k), keys), strict=True))
    summary = summarize(a, results)
    for name, obj in [("cases", results), ("summary", summary)]:
        dest = a.dest / (name + ".json")
        if not a.audit:
            write(dest, obj)
        check(read(dest) == obj, "recount")
    print({k: v["counts"] for k, v in summary["stages"].items()})


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for n in ("binary", "store", "baseline", "dest"):
        p.add_argument(n, type=Path)
    p.add_argument("--audit", action="store_true")
    p.add_argument("--small", action="store_true")
    p.add_argument("--workers", type=int, default=8)
    main(p.parse_args())
