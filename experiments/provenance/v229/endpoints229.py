"""Check the termination projections on the fixed v163 Artifact settings."""

import resource
import shutil
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v187"))
from evaluate import need, parse, read, run
from panel import dump, inputs, load_index, sha
from score import inspect

CMD = ["NuSMV", "-dynamic", "-df", "-ctt", "-dcx", "end.smv"]


def probe(original, m):
    head, sep, suffix = original.partition("CTLSPEC AG !req165_")
    need(
        sep and all(l.startswith(sep) for l in (sep + suffix).splitlines()), "original"
    )
    need(
        "e229_" not in head
        and not any(x in head for x in ("FAIRNESS", "JUSTICE", "COMPASSION")),
        "scope",
    )
    jobs = m["ir"]["jobs"]
    rec = [i for i, j in enumerate(jobs) if j["run"] == 1]
    need(
        rec and len(rec) < len(jobs) and all(j["run"] in [0, 1] for j in jobs),
        "two runs",
    )

    def terminal(indices):
        return " & ".join(
            f"(pc_j{i} in {{done,failed,skipped,cancelled}})" for i in indices
        )

    defs = {
        "p": "req165_p2",
        "end": terminal(range(len(jobs))),
        "r": terminal(rec),
        "t": terminal(rec[:1]),
        "c": "req165_save & " + " & ".join(f"(pc_j{i} = waiting)" for i in rec),
        "y": "e229_end & e229_p",
        "z": "e229_end & !e229_p",
        "ry": "e229_r & e229_p",
        "rz": "e229_r & !e229_p",
        "tz": "e229_t & !e229_p",
        "neg": "!e229_p",
        "early_p": "e229_p & !e229_end",
        "early_r": "e229_r & !e229_end",
        "early_rz": "e229_rz & !e229_end",
        "early_tz": "e229_tz & !e229_end",
        "early_neg": "!e229_p & !e229_end",
    }

    def possible(start, *goals):
        expr = "e229_" + start
        for g in goals:
            step = "!(EF e229_" + g[1:] + ")" if g.startswith("!") else "EF e229_" + g
            expr = f"({expr} & {step})"
        return "AG !" + expr

    specs = {
        k: possible(k)
        for k in [
            "p",
            "end",
            "r",
            "c",
            "y",
            "z",
            "early_p",
            "early_r",
            "early_rz",
            "early_tz",
            "early_neg",
        ]
    }
    for key, target in [
        ("p", "y"),
        ("ry", "y"),
        ("rz", "z"),
        ("tz", "z"),
        ("neg", "z"),
    ]:
        specs["no_extension_" + key] = possible(key, "!" + target)
    for goal in ["y", "z", "p", "ry", "rz", "tz", "neg"]:
        specs["via_" + goal] = possible("c", goal)
    for a, b in [("y", "z"), ("p", "rz"), ("ry", "rz"), ("p", "tz"), ("p", "neg")]:
        specs["fork_" + a + "_" + b] = possible("c", a, b)
    specs["stuck"] = possible("c", "!end")
    text = (
        head + "DEFINE\n" + "".join(f"  e229_{k} := ({v});\n" for k, v in defs.items())
    )
    return (
        text + "CTLSPEC FALSE;\n" + "".join(f"CTLSPEC {s};\n" for s in specs.values())
    ).encode(), specs


def trial(old, src, d, k, r, previous, audit):
    with zipfile.ZipFile(old / (k + ".zip")) as z:
        need(
            inspect(z, inputs(src, k, r), r) == previous and "answers" in previous,
            "baseline",
        )
        raw = z.read("query.smv")
        model, spec = probe(raw.decode(), read(z.read("pair.smv.map.json")))
    path = d / (k + ".zip")
    if not audit:
        with tempfile.TemporaryDirectory(dir=d) as tmp:
            wd = Path(tmp)
            (wd / "end.smv").write_bytes(model)
            dump(wd / "run.json", run(CMD, wd, "end"))
            with zipfile.ZipFile(
                path, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=3
            ) as z:
                for f in sorted(wd.iterdir()):
                    z.write(f, f.name)
    with zipfile.ZipFile(path) as z:
        need(
            sorted(z.namelist()) == ["end.log", "end.smv", "run.json"]
            and z.read("end.smv") == model,
            k,
        )
        call = read(z.read("run.json"))
        log = z.read("end.log")
    need(call["cmd"] == CMD, k)
    result = {
        "family": "control" if r["control"] else r["family"],
        "no_cancel": r["no_cancel"],
        "base": sha(raw),
        "probe": sha(model),
        "log": sha(log),
        "ms": call["ms"],
        "code": call["code"],
    }
    if call["code"] != 0:
        result["unknown"] = "exit"
        return result
    try:
        answers, _ = parse(log.decode(), {"properties": spec})
    except (KeyError, ValueError) as e:
        result["unknown"] = str(e)
        return result
    need(answers["p"] == previous["answers"]["p2"], "prior p2")
    result["answers"] = answers
    return result


def main(base, d, audit, pilot):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    src = base / "sample"
    old = base / "panel"
    idx = load_index(src)
    previous = read((old / "audited.json").read_bytes())
    solver = Path(shutil.which("NuSMV"))
    sig = sha(solver.read_bytes())
    need(sig == read((old / "meta.json").read_bytes())["solver"], "solver")
    keys = sorted(k for k, r in idx.items() if r["question"] == "external_pr")
    need(len(keys) == 925, "scope")
    if pilot:
        keys = keys[:12]
    if not audit:
        d.mkdir()

    def one(k):
        return trial(old, src, d, k, idx[k], previous[k], audit)

    rows = {}
    with ThreadPoolExecutor(10) as pool:
        for k, r in zip(keys, pool.map(one, keys), strict=True):
            rows[k] = r
            if len(rows) % 100 == 0:
                print(len(rows), flush=True)
    need(
        {p.stem for p in d.glob("*.zip")} == rows.keys()
        and sig == sha(solver.read_bytes()),
        "drift",
    )
    if audit:
        need(rows == read((d / "results.json").read_bytes()), "replay")
    else:
        dump(d / "results.json", rows)
    print(
        "runs",
        len(rows),
        "unknown",
        sum("unknown" in r for r in rows.values()),
        flush=True,
    )


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
    )
