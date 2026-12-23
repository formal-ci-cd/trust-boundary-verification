"""Separate skip, retrieval failure and cancellation in one-step reader controls."""

import resource
import shutil
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v234"))
from projection import PIN, design, dump, encode, files, parse, read, require, run, sha

MODES = {
    "strict": (False, False),
    "optional": (False, True),
    "cancel": (True, False),
    "both": (True, True),
}


def settings(r, optional):
    y = files(r["args"], r["late"])
    require({n: sha(v) for n, v in y.items()} == r["sha"], "original")
    cfg = read(y["settings.json"])
    require(
        cfg["require_artifact_selection"] and cfg["operation_outcome"], "assumptions"
    )
    if optional:
        cfg["require_artifact_selection"] = False
        y["settings.json"] = encode(cfg)
    return y


def instrument(smv, m, cancel, optional):
    jobs = m["ir"]["jobs"]
    [j] = [i for i, r in enumerate(jobs) if r["run"] == 1]
    require(
        len(jobs) == 4
        and len(jobs[j]["steps"]) == 1
        and jobs[j]["id"] == "receive"
        and len(m["object_receipts"]) == 1,
        "sites",
    )
    require(
        m.get("require_artifact_selection", False) == (not optional)
        and not m.get("disable_cancel_input", False),
        "mode",
    )
    require(
        [d["code"] for d in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "coverage",
    )
    head, sep, tail = smv.partition("CTLSPEC NAME ")
    require(
        sep and all(line.startswith(sep) for line in (sep + tail).splitlines()),
        "queries",
    )
    head += (
        "TRANS "
        + (f"cancel_job in {{0,{j + 1}}}" if cancel else "cancel_job = 0")
        + "\nDEFINE\n"
    )
    picks = {
        "p": "no_pr_object_restored",
        "write": "no_pr_object_restored_contents_write",
    }
    for at in ["saved", "sent"]:
        for end in ["", "_yes", "_no", "_branch", "_stuck"]:
            picks[at + end] = "no_pr_outcome_" + at + end
    specs = {n: m["properties"][v] for n, v in picks.items()}
    for state in ["skipped", "failed", "cancelled"]:
        head += f"  reason245_{state} := (pr_outcome_no & pc_j{j} = {state});\n"
        for at in ["saved", "sent"]:
            specs[at + "_" + state] = (
                f"AG !((pr_outcome_{at} & EF pr_outcome_yes) & EF reason245_{state})"
            )
    specs["other"] = "AG !reason245_other"
    head += f"  reason245_other := (pr_outcome_no & pc_j{j} = done);\n"
    return (
        head + "CTLSPEC FALSE;\n" + "".join(f"CTLSPEC {s};\n" for s in specs.values())
    ).encode(), specs


def predictions(r, cancel, optional):
    p = r["predicted"]
    obs = {"p": p["yes"], "write": p["write"], "other": False}
    extra = (cancel or optional) and p["yes"]
    for at in ["saved", "sent"]:
        skip = p["branch"] if at == "saved" else False
        obs[at] = True
        obs[at + "_yes"] = p["yes"]
        obs[at + "_no"] = extra or p["no"]
        obs[at + "_stuck"] = False
        obs[at + "_branch"] = skip or extra
        obs[at + "_skipped"] = skip
        obs[at + "_failed"] = optional and p["yes"]
        obs[at + "_cancelled"] = cancel and p["yes"]
    return obs


def one(dest, b, k, r, mode, audit):
    cancel, optional = MODES[mode]
    y = settings(r, optional)
    comp = [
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
        "--output",
        "pair.smv",
    ]
    ctl = ["NuSMV", "-dynamic", "-ctt", "-dcx", "probe.smv"]
    name = dest / (k + "-" + mode + ".zip")
    if not audit:
        with tempfile.TemporaryDirectory(dir=dest) as t:
            wd = Path(t)
            for n, v in y.items():
                (wd / n).write_bytes(v)
            a = run(comp, wd, "build")
            require(a["code"] == 0, "build")
            probe, _ = instrument(
                (wd / "pair.smv").read_text(),
                read((wd / "pair.smv.map.json").read_bytes()),
                cancel,
                optional,
            )
            (wd / "probe.smv").write_bytes(probe)
            dump(wd / "calls.json", [a, run(ctl, wd, "ctl")])
            with zipfile.ZipFile(name, "x", compression=zipfile.ZIP_DEFLATED) as z:
                for f in sorted(wd.iterdir()):
                    z.write(f, f.name)
    with zipfile.ZipFile(name) as z:
        require(
            len(set(z.namelist())) == len(z.namelist())
            and all(z.read(n) == v for n, v in y.items()),
            "archive",
        )
        a, c = read(z.read("calls.json"))
        require(a["cmd"] == comp and c["cmd"] == ctl and a["code"] == 0, "invocations")
        text = z.read("pair.smv")
        probe, spec = instrument(
            text.decode(), read(z.read("pair.smv.map.json")), cancel, optional
        )
        require(probe == z.read("probe.smv"), "query")
        log = z.read("ctl.log")
    out = {"probe": sha(probe), "log": sha(log), "model": sha(text)}
    try:
        require(c["code"] == 0, "nonzero")
        out["answers"], _ = parse(log.decode(), {"properties": spec})
    except (ValueError, KeyError) as err:
        out["unknown"] = str(err)
    return out


def main(d, b, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    table = design()
    require(sha(encode(table)) == PIN, "inputs")
    solver = Path(shutil.which("NuSMV"))

    def versions():
        return {"binary": sha(b.read_bytes()), "solver": sha(solver.read_bytes())}

    stamp = versions()
    if not audit:
        d.mkdir()

    def task(k):
        return {m: one(d, b.resolve(), k, table[k], m, audit) for m in MODES}

    with ThreadPoolExecutor(8) as pool:
        rows = dict(zip(table, pool.map(task, table), strict=True))
    require(
        {p.stem for p in d.glob("*.zip")} == {k + "-" + m for k in table for m in MODES}
        and versions() == stamp,
        "integrity",
    )
    results = {"rows": rows, "tools": stamp}
    if not audit:
        dump(d / "results.json", results)
    else:
        require(read((d / "results.json").read_bytes()) == results, "repeat")
    for m, v in MODES.items():
        print(
            m,
            "unknown",
            sum("unknown" in r[m] for r in rows.values()),
            "match",
            sum(
                r[m].get("answers") == predictions(table[k], *v)
                for k, r in rows.items()
            ),
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), "--audit" in sys.argv)
