"""Test the public CLI against the v230 frozen probes on synthetic data only."""

import re
import resource
import shutil
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v230"))
from forks import MODES, dump, inputs, load_index, need, parse, read, run, sha
from recount229 import unpack

FIELDS = {
    "save": "no_pr_object_available",
    "p": "no_pr_object_restored",
    "write": "no_pr_object_restored_contents_write",
    "c": "no_pr_outcome_saved",
    "via_y": "no_pr_outcome_saved_yes",
    "via_z": "no_pr_outcome_saved_no",
    "fork_y_z": "no_pr_outcome_saved_branch",
    "stuck": "no_pr_outcome_saved_stuck",
    "d": "no_pr_outcome_sent",
    "d_y": "no_pr_outcome_sent_yes",
    "d_z": "no_pr_outcome_sent_no",
    "d_fork": "no_pr_outcome_sent_branch",
    "d_stuck": "no_pr_outcome_sent_stuck",
}
DECISIONS = ["fork_y_z", "d_fork"]


def commands(b, noc, req, forward=False):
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
        "model.smv",
    ]
    if req:
        comp.append("--require-artifact-selection")
    if noc:
        comp.append("--disable-cancel-input")

    def test(tag):
        cmd = [str(b), "verify", "model.smv", "--timeout", "100", "--log", tag + ".txt"]
        if tag == "full":
            return cmd + ["--dynamic-reordering"]
        return (
            cmd
            + ["--ctl-decision", FIELDS[tag]]
            + (["--ctl-forward"] if forward else [])
        )

    return {"compile": comp, **{tag: test(tag) for tag in ["full", *DECISIONS]}}


def examine(z, original, noc, req, forward=False):
    blob = z.read("model.smv")
    manifest = z.read("model.smv.map.json")
    m = read(manifest)
    need(
        m.get("disable_cancel_input", False) == noc
        and m.get("require_artifact_selection", False) == req,
        "assumptions",
    )
    need(m["primary_property"] == FIELDS["p"], "primary")
    lines = blob.decode().splitlines()
    need(lines.count("TRANS cancel_job = 0") == int(noc), "cancel")
    base = [
        s
        for s in lines
        if not s.startswith(("  pr_outcome_", "CTLSPEC NAME no_pr_outcome_"))
        and s != "TRANS cancel_job = 0"
    ]
    need(base == original.decode().splitlines(), "changed original model")
    report = read(z.read("full.log"))
    need(
        report["status"].startswith("completed-")
        and report["exit_code"] == 0
        and report["initial_states_nonempty"]
        and report["ctl_initial_states_nonempty"],
        "report",
    )
    log = z.read("full.txt").decode()
    need(
        re.findall(r"^-- invariant (.+?)\s+is (true|false)\s*$", log, re.MULTILINE)
        == [("FALSE", "false")],
        "finite",
    )
    values, _ = parse(log, m)
    need(len(report["properties"]) == len(values), "report inventory")
    reported = {r["expression"]: r["value"] for r in report["properties"]}
    need(
        all(reported[m["properties"][name]] is (not v) for name, v in values.items()),
        "report answers",
    )
    checked = {name: values[prop] for name, prop in FIELDS.items()}
    for field in DECISIONS:
        dec = read(z.read(field + ".log"))
        raw = z.read(field + ".txt").decode()
        need(
            dec["model_sha256"] == sha(blob)
            and dec["map_sha256"] == sha(manifest)
            and dec["status"].startswith("completed-")
            and dec["total"]
            and dec["initial_states_nonempty"]
            and dec["ctl_initial_states_nonempty"],
            "domain",
        )
        flags = "-dynamic -dcx -coi" if forward else "-dynamic -df -dcx -coi"
        need(
            dec.get("ctl_forward", False) is forward
            and f"NuSMV {flags} decision.smv" in raw
            and "NuSMV -dynamic -df -dcx -ctt domain.smv" in raw,
            "command flags",
        )
        expr = m["properties"][FIELDS[field]]
        need(
            dec["expression"] == expr
            and dec["property"] == FIELDS[field]
            and dec["formula_value"] is (not checked[field]),
            "decision",
        )
        found = re.findall(
            r"^-- specification (.+?)\s+is (true|false)\s*$", raw, re.MULTILINE
        )
        need(
            sorted(found)
            == sorted(
                [
                    ("FALSE", "false"),
                    ("FALSE", "false"),
                    (expr, str(not checked[field]).lower()),
                ]
            ),
            "focused raw",
        )
    return checked


def one(base, controlled, d, b, k, r, refs, audit, forward=False):
    files = inputs(base / "sample", k, r)
    with (
        zipfile.ZipFile(base / "panel" / (k + ".zip")) as old,
        zipfile.ZipFile(controlled / (k + ".zip")) as sel,
    ):
        for name, data in files.items():
            need(old.read(name) == sel.read(name) == data, "source")
        baseline = {False: old.read("pair.smv"), True: sel.read("pair.smv")}
    results = {}
    for tag, (noc, req) in MODES.items():
        cmds = commands(b, noc, req, forward)
        path = d / (k + "-" + tag + ".zip")
        if not audit:
            with tempfile.TemporaryDirectory(dir=d) as tmp:
                wd = Path(tmp)
                for n, blob in files.items():
                    (wd / n).write_bytes(blob)
                runs = {label: run(args, wd, label) for label, args in cmds.items()}
                dump(wd / "runs.json", runs)
                with zipfile.ZipFile(
                    path, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=2
                ) as z:
                    for f in sorted(wd.iterdir()):
                        z.write(f, f.name)
        with zipfile.ZipFile(path) as z:
            need(
                z.testzip() is None and len(set(z.namelist())) == len(z.namelist()),
                "archive",
            )
            need(all(z.read(n) == v for n, v in files.items()), "input")
            calls = read(z.read("runs.json"))
            need(cmds == {t: v["cmd"] for t, v in calls.items()}, "calls")
            result = {
                "archive": sha(path.read_bytes()),
                "ms": {t: v["ms"] for t, v in calls.items()},
            }
            results[tag] = result
            try:
                need(all(v["code"] == 0 for v in calls.values()), "exit")
                a = examine(z, baseline[req], noc, req, forward)
                result["answers"] = a
                result["disagreements"] = sorted(
                    n for n, v in a.items() if refs[tag][n] != v
                )
            except (ValueError, KeyError) as e:
                result["unknown"] = str(e)
    return results


def main(base, controlled, b, d, pilot, audit, forward=False):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    idx = load_index(base / "sample")
    refs = unpack(V / "v230")
    solver = Path(shutil.which("NuSMV"))

    def versions():
        return {"solver": sha(solver.read_bytes()), "binary": sha(b.read_bytes())}

    meta = versions()
    need(
        meta["solver"] == read((base / "panel/meta.json").read_bytes())["solver"],
        "solver",
    )
    keys = sorted(refs)
    need(
        set(keys) == {k for k, r in idx.items() if r["question"] == "external_pr"},
        "panel",
    )
    if pilot:
        keys = keys[:12]
    if not audit:
        d.mkdir()

    def task(k):
        return one(
            base, controlled, d, b.resolve(), k, idx[k], refs[k][1], audit, forward
        )

    rows = {}
    with ThreadPoolExecutor(9) as pool:
        for k, r in zip(keys, pool.map(task, keys), strict=True):
            rows[k] = r
            if len(rows) % 100 == 0:
                print(len(rows), flush=True)
    need(
        {p.stem for p in d.glob("*.zip")} == {k + "-" + m for k in keys for m in MODES}
        and meta == versions(),
        "archive membership",
    )
    out = {"meta": meta, "rows": rows}
    if audit:
        need(read((d / "results.json").read_bytes()) == out, "replay")
    else:
        dump(d / "results.json", out)
    all_runs = [v for r in rows.values() for v in r.values()]
    print(
        len(all_runs),
        "unknown",
        sum("unknown" in v for v in all_runs),
        "disagreements",
        sum(len(v.get("disagreements", [])) for v in all_runs),
        flush=True,
    )
    if pilot:
        need(
            all("unknown" not in v and not v["disagreements"] for v in all_runs),
            str(all_runs[0]),
        )


if __name__ == "__main__":
    main(
        *map(Path, sys.argv[1:5]),
        "--pilot" in sys.argv,
        "--audit" in sys.argv,
        "--forward" in sys.argv,
    )
