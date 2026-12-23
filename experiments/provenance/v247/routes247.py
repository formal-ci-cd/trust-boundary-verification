"""Check explicit source/receiver bindings over pinned benign CI examples."""

import resource
import shutil
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from design247 import V, encode, material, registry, require, sha

sys.path.insert(0, str(V / "v187"))
from evaluate import parse, read, run
from panel import dump

PIN = "e03aefe921306759615dea6f72dbc30c403f03070ebf3f0fa790ac233a96d313"
PUBLIC = [
    "no_pr_object_available",
    "no_pr_object_restored",
    "no_pr_object_restored_contents_write",
    *[
        "no_pr_outcome_" + t + s
        for t in ("saved", "sent")
        for s in ("", "_yes", "_no", "_branch", "_stuck")
    ],
]
COLS = [
    "available",
    "restore",
    "write",
    "c",
    "c_yes",
    "c_no",
    "c_fork",
    "c_stuck",
    "d",
    "d_yes",
    "d_no",
    "d_fork",
    "d_stuck",
]


def bind(m, q):
    jobs = m["ir"]["jobs"]
    [i] = [i for i, j in enumerate(jobs) if j["run"] == 0 and j["id"] == q["from_job"]]
    [j] = [i for i, j in enumerate(jobs) if j["run"] == 1 and j["id"] == q["to_job"]]
    [o] = [
        o
        for o in m["objects"]
        if (o["job"], o["step"], o["name"]) == (i, q["from_step"], q["name"])
    ]
    [r] = [
        r
        for r in m["object_receipts"]
        if (r["object"], r["job"], r["step"]) == (o["id"], j, q["to_step"])
    ]
    return (
        o["id"],
        r["received"],
        m["run_pair"]["object_restorations"][r["received"]],
        jobs[j]["permissions"]["contents"] == "write",
    )


def probe(raw, m, policies):
    core, sep, tail = raw.decode().partition("CTLSPEC NAME ")
    require(sep and all(l.startswith(sep) for l in (sep + tail).splitlines()), "footer")
    require(
        m["require_artifact_selection"]
        and m["disable_cancel_input"]
        and m["primary_property"] == PUBLIC[1],
        "scope",
    )
    require(
        [r["code"] for r in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "coverage",
    )
    jobs = m["ir"]["jobs"]
    send = [i for i, t in enumerate(jobs) if t["run"] == 0]
    recv = [i for i, t in enumerate(jobs) if t["run"] == 1]

    def terminal(indices):
        return " & ".join(
            f"(pc_j{i} in {{done,failed,skipped,cancelled}})" for i in indices
        )

    defs = {
        "end": terminal(send + recv),
        "send": terminal(send),
        "wait": " & ".join(f"(pc_j{i} = waiting)" for i in recv),
    }
    labels = {c: m["properties"][p] for c, p in zip(COLS, PUBLIC, strict=True)}
    bindings = []
    for idx, q in enumerate(policies):
        o, r, h, w = bind(m, q)
        bindings.append([o, r, h])
        key = f"r{idx}_"

        def name(t, key=key):
            return "v247_" + key + t

        defs[key + "available"] = f"pr_placement_context & {o} & {o}_untrusted"
        defs[key + "restore"] = h
        defs[key + "write"] = h if w else "FALSE"
        defs[key + "c"] = name("available") + " & v247_wait"
        defs[key + "d"] = name("c") + " & v247_send"
        defs[key + "y"] = "v247_end & " + h
        defs[key + "z"] = "v247_end & !" + h
        for t in ("available", "restore", "write", "c", "d"):
            labels[key + t] = "AG !" + name(t)
        for x in ("c", "d"):
            base = key + x
            ready = name(x)
            pos, neg = name("y"), name("z")
            labels[base + "_yes"] = f"AG !({ready} & EF {pos})"
            labels[base + "_no"] = f"AG !({ready} & EF {neg})"
            labels[base + "_fork"] = f"AG !(({ready} & EF {pos}) & EF {neg})"
            labels[base + "_stuck"] = f"AG !({ready} & !(EF v247_end))"
    require(
        len(bindings)
        == len(m["run_pair"]["object_restorations"])
        == len({r[1] for r in bindings}),
        "exhaustive routes",
    )
    text = (
        core + "DEFINE\n" + "".join(f"  v247_{k} := ({v});\n" for k, v in defs.items())
    )
    return (
        (
            text
            + "CTLSPEC FALSE;\n"
            + "".join(f"CTLSPEC {s};\n" for s in labels.values())
        ).encode(),
        labels,
        bindings,
    )


def build_cmd(b):
    return [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--trace-run-pair",
        "0:1",
        "--trace-pr-placement",
        "outcomes",
        "--require-artifact-selection",
        "--disable-cancel-input",
        "--output",
        "pair.smv",
    ]


def one(dest, b, row, audit):
    k, files, routes = row
    policies = [q for q, _ in routes]
    comp = build_cmd(b)
    cmd = ["NuSMV", "-ctt", "-dynamic", "-dcx", "probe.smv"]
    path = dest / (k + ".zip")
    if not audit:
        with tempfile.TemporaryDirectory(dir=dest) as tmp:
            wd = Path(tmp)
            for n, v in files.items():
                (wd / n).write_bytes(v)
            a = run(comp, wd, "build")
            require(a["code"] == 0, (k, "build"))
            p, _, _ = probe(
                (wd / "pair.smv").read_bytes(),
                read((wd / "pair.smv.map.json").read_bytes()),
                policies,
            )
            (wd / "probe.smv").write_bytes(p)
            dump(wd / "calls.json", [a, run(cmd, wd, "ctl")])
            with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED) as z:
                for f in sorted(wd.iterdir()):
                    z.write(f, f.name)
    with zipfile.ZipFile(path) as z:
        require(
            len(set(z.namelist())) == len(z.namelist())
            and all(z.read(n) == v for n, v in files.items()),
            "archive",
        )
        a, c = read(z.read("calls.json"))
        require(a["cmd"] == comp and c["cmd"] == cmd and a["code"] == 0, "invocations")
        model = z.read("pair.smv")
        p, spec, binding = probe(model, read(z.read("pair.smv.map.json")), policies)
        require(p == z.read("probe.smv"), "query")
        log = z.read("ctl.log")
    result = {
        "model": sha(model),
        "probe": sha(p),
        "log": sha(log),
        "bindings": binding,
        "ms": c["ms"],
    }
    try:
        require(c["code"] == 0, "solver")
        values, _ = parse(log.decode(), {"properties": spec})
        result["aggregate"] = [values[n] for n in COLS]
        result["answers"] = [
            [values[f"r{i}_" + t] for t in COLS] for i in range(len(policies))
        ]
    except (ValueError, KeyError) as err:
        result["unknown"] = str(err)
    return result


def main(dest, b, pilot, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    d = registry()
    require(sha(encode(d)) == PIN, "design")
    cases = list(material())
    if pilot:
        cases = [cases[i] for i in [0, 1, 22, 23, 192, 321, 447, 448, 493, 550, 572]]
    if not audit:
        dest.mkdir()
    solver = Path(shutil.which("NuSMV"))

    def tools():
        return {"binary": sha(b.read_bytes()), "solver": sha(solver.read_bytes())}

    meta = tools()
    with ThreadPoolExecutor(12) as pool:
        rows = {}
        for item, r in zip(
            cases,
            pool.map(lambda x: one(dest, b.resolve(), x, audit), cases),
            strict=True,
        ):
            rows[item[0]] = r
            if len(rows) % 100 == 0:
                print(len(rows), flush=True)
    require(
        {p.stem for p in dest.glob("*.zip")} == rows.keys() and meta == tools(),
        "integrity",
    )
    payload = {"meta": meta, "rows": rows, "design": PIN}
    if not audit:
        dump(dest / "results.json", payload)
    require(payload == read((dest / "results.json").read_bytes()), "replay")
    bad = [k for k, r in rows.items() if "unknown" in r]
    diff = [
        k
        for k, r in rows.items()
        if "answers" in r and r["answers"] != [a for q, a in d[k]["routes"]]
    ]
    print(
        "models",
        len(rows),
        "unknown",
        len(bad),
        "mismatch",
        len(diff),
        diff[:3],
        flush=True,
    )
    if pilot:
        require(not bad, [rows[k]["unknown"] for k in bad[:2]])


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        "--pilot" in sys.argv,
        "--audit" in sys.argv,
    )
