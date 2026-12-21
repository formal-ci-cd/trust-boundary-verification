"""Compare paths in frozen inert YAML models with local selector data, never service behaviour."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
import sys, argparse, subprocess, threading, resource, json, time

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v122"), str(V / "v117")]
from matrix import matrix, sha
from corpus import require, emit, digest, read
from stages import solve, check_solver
from joint import fixture

PIN = "648f7fe7d6b70cb237cf73d06a901983e12cd0663ac44fbfc7c33d6f2e6623c4"
REFERENCE = "dc3a67a09e7c9a20f8dc8de38abe972a6bd4b4fea36090d1df764dc94474a772"


def generate(row, mode):
    cache = mode == "cache"
    data = fixture(
        dict(
            medium="cache" if cache else "artifact",
            origin="main",
            enabled=True,
            label="amber",
            permission="read",
            save=True,
            create=True,
            receive=True,
            after="keep",
        )
    )

    def step(f):
        if f.endswith("/"):
            return "mkdir -p " + f.rstrip("/")
        extra = ("mkdir -p " + f.rsplit("/", 1)[0] + " && ") if "/" in f else ""
        return extra + "echo 'sample' > " + f

    prep = "".join(f"      - run: {step(f)}\n" for f in row["paths"])
    t = data["source.yml"].decode()
    start = t.index("      - if: true")
    finish = t.index("      - if: true", start + 1)
    t = t[:start] + prep + t[finish:]
    paths = "|\n" + "\n".join("            " + p for p in row["globs"])
    t = t.replace("path: container/", "path: " + paths)
    if mode == "include":
        t += "          include-hidden-files: true\n"
    data["source.yml"] = t.encode()
    if cache:
        data["reader.yml"] = (
            data["reader.yml"]
            .decode()
            .replace("path: container/", "path: " + paths)
            .encode()
        )
    return data


def cohort(source):
    pin = digest(source / "plan.json")
    if pin == "b440f7def81e84b197f2d668e6526eead06821220f1c3bf34335baa8d3bc38dc":
        sys.path.insert(0, str(V / "v124"))
        from more import more

        rows = dict(more())
    else:
        require(pin == PIN, "matrix digest")
        rows = dict(matrix())
    require(read(source / "plan.json") == rows, "matrix")
    for k, r in rows.items():
        for mode in ["default", "include", "cache"]:
            f = generate(r, mode)
            yield (
                k + "-" + mode,
                f,
                dict(files={n: sha(data) for n, data in f.items()}, mode=mode, cell=k),
            )


def compile_case(d, b, f, pair, audit):
    flags = (
        ["--trace-run-pair", "0:1"]
        if pair
        else [
            "--trace-object-receipts",
            "--trace-member-receipts",
            "--track-received-paths",
        ]
    )
    cmd = [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--output",
        "pair.smv",
        "--require-artifact-selection",
        *flags,
    ]
    log = d / "compile.log"
    if not audit:
        d.mkdir(parents=True)
        for n, x in f.items():
            (d / n).write_bytes(x)
        with log.open("xb") as out:
            run = subprocess.run(cmd, cwd=d, stdout=out, stderr=subprocess.STDOUT)
        emit(d / "record.json", dict(args=cmd, exit=run.returncode, log=digest(log)))
    r = read(d / "record.json")
    require(
        r["args"] == cmd
        and r["log"] == digest(log)
        and r["exit"] in (0, 1)
        and all((d / n).read_bytes() == x for n, x in f.items()),
        "compile",
    )
    if r["exit"]:
        return log.read_text().splitlines()[0][:190]
    return read(d / "pair.smv.map.json")


def query(d, meta, pair, audit):
    terms = {"initial": "TRUE", "object": "object_0"}
    locations = {}
    for i, m in enumerate(meta["members"]):
        name = "m" + str(i)
        terms[name] = m["presence"]
        sym = m.get("source_file") or m.get("ws_file")
        locations[name] = meta["variables"][sym]["source"] if sym else None
    for i, r in enumerate(meta.get("member_receipts", [])):
        name = "r" + str(i)
        terms[name] = r["received"]
        locations[name] = r["destination"]
    if pair:
        for i, p in enumerate(meta["run_pair"]["placements"]):
            name = "p" + str(i)
            terms[name] = p["placed"]
            locations[name] = p["receipt"]["destination"]
    m = d / "pair.smv"
    result = {
        mode: solve(d / mode, m, terms, mode, 120, audit)
        for mode in ["sat", "backward"]
    }
    a = result["sat"]["answer"]
    require(a == result["backward"]["answer"] and a["initial"] == "reach", "solver")
    return dict(
        results=result,
        paths=locations,
        model=digest(m),
        mapping=digest(d / "pair.smv.map.json"),
        codes=sorted(set(x["code"] for x in meta["ir"]["diagnostics"])),
    )


def case(b, d, f, audit):
    out = {}
    for key, flag in [("general", False), ("pair", True)]:
        m = compile_case(d / key, b, f, flag, audit)
        if isinstance(m, str):
            out[key] = dict(rejected=m)
        elif len(m["objects"]) != 1:
            out[key] = dict(
                rejected="no single modeled object",
                codes=[x["code"] for x in m["ir"]["diagnostics"]],
            )
        else:
            out[key] = query(d / key, m, flag, audit)
    return out


def main(a, make_inputs=cohort):
    check_solver()
    threading.stack_size(4 << 20)
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    b = a.binary.resolve()
    require(digest(b) == a.binary_pin, "binary")
    inputs = {k: (f, x) for k, f, x in make_inputs(a.source)}
    plan = {k: x for k, (f, x) in inputs.items()}
    d = a.dest
    if a.freeze:
        d.mkdir()
        emit(d / "plan.json", plan)
        print(len(plan), digest(d / "plan.json"))
        return
    require(digest(d / "plan.json") == a.pin and read(d / "plan.json") == plan, "plan")
    keys = [
        k
        for k in inputs
        if not a.small
        or k[:4] in ("p019", "p036", "p055", "p090", "p118", "p162", "p198", "p200")
    ]
    out = d / ("pilot" if a.small else "grid")
    if not a.audit:
        out.mkdir()
    rows = {}
    with ThreadPoolExecutor(14) as pool:
        tasks = {pool.submit(case, b, out / k, inputs[k][0], a.audit): k for k in keys}
        for n, f in enumerate(as_completed(tasks), 1):
            rows[tasks[f]] = f.result()
            if n % 64 == 0:
                print(time.strftime("%X"), n, flush=True)
    emit(out / "rows.json", rows)
    print(
        len(rows),
        Counter((k, "rejected" in x) for r in rows.values() for k, x in r.items()),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for n in ("binary", "source", "dest"):
        p.add_argument(n, type=Path)
    for n in ("freeze", "audit", "small"):
        p.add_argument("--" + n, action="store_true")
    p.add_argument("--pin")
    p.add_argument("--binary-pin", required=True)
    main(p.parse_args())
