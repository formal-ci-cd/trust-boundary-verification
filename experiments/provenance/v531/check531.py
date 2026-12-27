"""Require all visible results of a hosted pair in one terminal state of its SMV."""

import shutil
import subprocess
import sys
from pathlib import Path

from make531 import HOME, cases, files
from observe531 import digest, encode, need, read_file

D = HOME
V = D.parent
OBS = D / "observed.json"
# These strings correspond to the registered, literal workflow steps.
PC = {"success": "done", "failure": "failed", "skipped": "skipped"}


def atom(v):
    return "v" + v.encode().hex()


def settings(tag, forced, paired=True, fork=False):
    cfg = {
        "operation_outcome": True,
        "disable_cancel_input": True,
        "cache_inventory_complete": True,
        "repository_visibility": "private",
        "repository_default_write": False,
        "send_write_tokens": False,
        "require_artifact_selection": True,
        "trace_write_scopes": ["contents"],
        "split_artifact_overwrite": tag in ("parallel", "overwrite", "empty"),
        "assume_overwrite_delete": forced,
        "runs": [
            {
                "run": "run0",
                "event": "pull_request",
                "fork": fork,
                "head_branch": "sample",
                "base_branch": "main",
                "default_branch": "main",
                "runner_os": "Linux",
            },
            {
                "run": "run1",
                "event": "workflow_run",
                "head_branch": "sample",
                "base_branch": "main",
                "default_branch": "main",
                "workflow_present": True,
                "runner_os": "Linux",
            },
        ],
    }
    if paired:
        cfg.update(trace_pr_placement="boundary", trace_run_pair=[0, 1])
    return cfg


def ands(xs):
    need(xs, "empty conjunction")
    a, *rest = xs
    for b in rest:
        a = f"({a} & {b})"
    return a


def literal(n, on):
    return n if on else "!" + n


def queries(m, o, tag, skip_inactive=False):
    jobs = m["ir"]["jobs"]
    js = {j["id"]: i for i, j in enumerate(jobs)}
    need(
        len(js) == len(jobs)
        and set(js)
        == set(o["jobs"]) | ({"invoke", "invoke__enter"} if tag == "call" else set()),
        tag,
    )
    ids = {
        obj["id"]: jobs[obj["job"]]["id"] + "@" + str(obj["step"])
        for obj in m["objects"]
    }
    need(
        len(set(ids.values())) == len(ids)
        and set(o["remaining"] + o["deleted"]) <= set(ids.values()),
        tag,
    )
    terms = {
        "jobs": [],
        "steps": [],
        "inventory": [],
        "permission": [],
        "selection": [],
        "contents": [],
    }
    for jname, obs in sorted(o["jobs"].items()):
        j = js[jname]
        if obs["status"] == "inactive":
            need(
                skip_inactive and jobs[j].get("matrix_conditions") and not obs["steps"],
                tag,
            )
            # No real job for this unchosen matrix candidate. The compiler folds its
            # dependency status to done, while all its real steps stay pending.
            terms["jobs"].append(f"pc_j{j} = done")
            for i in range(len(jobs[j]["steps"])):
                for signal in ("outcome", "conclusion"):
                    terms["steps"].append(f"{signal}_j{j}_s{i} = " + atom("pending"))
            continue
        terms["jobs"].append(f"pc_j{j} = {PC[obs['status']]}")
        if obs["status"] == "skipped":
            need(not obs["steps"], tag)
            continue
        need(len(obs["steps"]) == len(jobs[j]["steps"]), tag)
        for i, step in enumerate(obs["steps"]):
            if skip_inactive and step is None:
                continue
            outcome = "failure" if step.get("reason") else step["conclusion"]
            terms["steps"].extend(
                [
                    f"outcome_j{j}_s{i} = {atom(outcome)}",
                    f"conclusion_j{j}_s{i} = {atom(step['conclusion'])}",
                ]
            )
        guards = {s["privilege_guard"] for s in m["use_sites"] if s["job"] == j}
        need(len(guards) == 1 and obs["contents"] in ("read", "write"), (jname, guards))
        terms["permission"].append(
            literal(next(iter(guards)), obs["contents"] == "write")
        )
    for i, j in enumerate(jobs):
        if j["id"] not in o["jobs"]:
            terms["jobs"].append(f"pc_j{i} = done")
    for symbol, alias in ids.items():
        terms["inventory"].append(literal(symbol, alias in o["remaining"]))
    selected = set()
    for r in m.get("object_receipts", []):
        name = r["destination"].split("/")[-1]
        match = o["downloads"].get(name) == ids[r["object"]]
        terms["selection"].append(literal(r["received"], match))
        if match:
            selected.add(name)
    need(selected == o["downloads"].keys(), tag)
    for name, marker in sorted(o["markers"].items()):
        v = f"file_j{js['collect']}_" + atom("/workspace/" + name + "/note.txt")
        need(v + "_content" in m["variables"], v)
        terms["contents"].extend(
            [v, v + "_shared", v + "_content = " + atom(marker + "\n")]
        )
    terminal = ands(
        [f"pc_j{j} in {{done,failed,skipped,cancelled}}" for j in range(len(jobs))]
    )
    vals = {"terminal": terminal}
    for label, values in terms.items():
        if values:
            vals[label] = f"({terminal} & {ands(values)})"
    vals["joint"] = ands([q for n, q in vals.items() if n != "terminal"])
    vals["other"] = f"({terminal} & !{vals['joint']})"
    if "no_pr_artifact_boundary" in m["properties"]:
        vals["fork_boundary"] = "pr_artifact_boundary"
    return vals


def validate_record(tag, o):
    need(
        o["source"] in PC
        and o["receiver"] in PC
        and o["receiver"] == o["jobs"]["collect"]["status"],
        tag,
    )
    need(o["linked_by_run_id"] == (o["receiver"] != "skipped"), tag)
    need(
        o["downloads"].keys() == o["markers"].keys()
        and set(o["downloads"].values()) <= set(o["remaining"]),
        tag,
    )
    sent = [j for n, j in o["jobs"].items() if n != "collect"]
    need(all(j["contents"] == "read" for j in sent), tag)
    need(
        o["source"]
        == ("failure" if any(j["status"] == "failure" for j in sent) else "success"),
        tag,
    )
    if o["receiver"] != "skipped":
        need(
            o["jobs"]["collect"]["contents"]
            == ("write" if tag in ("base", "guard", "failure") else "read"),
            tag,
        )
    need(
        o["source"] == ("failure" if tag == "failure" else "success")
        or tag == "parallel",
        tag,
    )
    if tag == "parallel":
        need(
            (o["receiver"] == "skipped" and o["source"] == "failure")
            or (
                o["receiver"] == "success"
                and o["source"] == "success"
                and o["markers"].get("note") in ("NOTE-L", "NOTE-R")
            ),
            tag,
        )
        return
    need(
        o["receiver"] == {"absent": "failure", "guard": "skipped"}.get(tag, "success"),
        tag,
    )
    expected = {
        "guard": {},
        "absent": {},
        "overwrite": {"note": "NOTE-B"},
        "call": {"note": "NOTE-C"},
        "failure": {"note": "NOTE-A", "post": "NOTE-A"},
        "matrix": {"note-first": "NOTE-M", "note-second": "NOTE-M", "final": "NOTE-F"},
    }.get(tag, {"note": "NOTE-A"})
    need(o["markers"] == expected, tag)
    if tag == "absent":
        need(o["jobs"]["collect"]["steps"][0].get("reason") == "no-match", tag)
    if tag == "overwrite":
        need(o["deleted"] == ["send@1"] and o["downloads"]["note"] == "send@3", tag)
    if tag in ("empty", "collision"):
        step = o["jobs"]["send"]["steps"][-1]
        need(o["downloads"]["note"] == "send@1" and not o["deleted"], tag)
        need(
            step.get("warning") == "no-input"
            if tag == "empty"
            else step.get("reason") == "conflict" and step["conclusion"] == "success",
            tag,
        )


def invoke(d, cmd, log):
    with (d / log).open("xb") as out, (d / (log + ".err")).open("xb") as err:
        return subprocess.run(
            cmd, cwd=d, stdout=out, stderr=err, check=False
        ).returncode


def measure(root, b, tag, o, forced, fork, dispatch=None):
    name = tag + ("-delete" if forced else "-free") + ("-fork" if fork else "-same")
    d = root / name
    d.mkdir()
    a = d / ".github/workflows"
    a.mkdir(parents=True)
    for n, v in (files() if dispatch is None else dispatch).items():
        (a / n).write_bytes(v)
    inputs = [f".github/workflows/{tag}-{arm}.yml" for arm in ("source", "reader")]
    cmd = [b, "compile", *inputs, "--scenario", "settings.json", "--output", "pair.smv"]
    pairs = tag != "absent"
    if not pairs:
        (d / "settings.json").write_bytes(encode(settings(tag, forced, True, fork)))
        rc = invoke(d, cmd, "refusal")
        need(rc and "no-object-candidate" in (d / "refusal.err").read_text(), name)
    cfg = settings(tag, forced, pairs, fork)
    if dispatch is not None:
        cfg.pop("trace_pr_placement")
        cfg["runs"][0].update(event="workflow_dispatch", head_branch="main")
        cfg["runs"][1]["head_branch"] = "main"
    (d / "settings.json").write_bytes(encode(cfg))
    need(not invoke(d, cmd, "compile"), (d, (d / "compile.err").read_text()[-260:]))
    m = read_file(d / "pair.smv.map.json")
    orig = (d / "pair.smv").read_bytes()
    diagnostics = [(v["code"], v["message"]) for v in m["ir"]["diagnostics"]]
    formulas = queries(m, o, tag)
    return verify_probe(d, b, name, m, orig, formulas, cfg, pairs, diagnostics)


def verify_probe(d, b, name, m, orig, formulas, cfg, pairs, diagnostics):
    core = b"".join(
        x for x in orig.splitlines(keepends=True) if not x.startswith(b"CTLSPEC NAME ")
    )
    need(b"CTLSPEC" not in core, name)
    properties = {"q_" + k: "AG !observed_" + k for k in formulas}
    model = (
        core
        + (
            "\nDEFINE\n"
            + "".join(f"  observed_{k} := {q};\n" for k, q in formulas.items())
            + "".join(f"CTLSPEC NAME {k} := {q};\n" for k, q in properties.items())
        ).encode()
    )
    (d / "probe.smv").write_bytes(model)
    (d / "probe.smv.map.json").write_bytes(
        encode({**m, "properties": properties, "primary_property": "q_joint"})
    )
    rc = invoke(
        d,
        [
            b,
            "verify",
            "probe.smv",
            "--dependency-order",
            "--answers-only",
            "--timeout",
            "120",
            "--log",
            "solver.log",
        ],
        "response",
    )
    need(not rc, (name, (d / "response.err").read_text()[-150:]))
    doc = read_file(d / "response")
    log = (d / "solver.log").read_text()
    table = {s["expression"]: s["value"] for s in doc["properties"]}
    need(
        doc["initial_states_nonempty"]
        is doc["ctl_initial_states_nonempty"]
        is doc["answers_only"]
        is True
        and "No deadlock state exists" in log
        and len(table) == len(doc["properties"]) == len(properties)
        and set(table) == set(properties.values())
        and all(type(v) is bool for v in table.values()),
        name,
    )
    result = {k: not table[properties["q_" + k]] for k in formulas}
    print(
        name,
        doc["status"],
        [k for k, v in result.items() if v],
        sorted({k for k, t in diagnostics}),
        flush=True,
    )
    return {
        "verification": {
            "nonempty": doc["initial_states_nonempty"],
            "ctl_nonempty": doc["ctl_initial_states_nonempty"],
            "answers_only": doc["answers_only"],
            "deadlock_free": "No deadlock state exists" in log,
            "exit_code": doc["exit_code"],
            "invariants": table,
        },
        "settings": cfg,
        "diagnostics": diagnostics,
        "status": doc["status"],
        "smv": digest(orig),
        "probe": digest(model),
        "definitions": formulas,
        "positive": result,
        "receipt_candidate": pairs,
    }


def specs():
    for tag, *_ in cases():
        for forced in (
            [False, True] if tag in ("parallel", "overwrite", "empty") else [False]
        ):
            for fork in [False, True] if tag != "absent" else [False]:
                yield tag, forced, fork


def run(root, b):
    root.mkdir()
    observed = read_file(OBS)
    rows = {}
    for tag, forced, fork in specs():
        o = observed["pairs"][tag]
        validate_record(tag, o)
        rows[f"{tag}-{int(forced)}-{int(fork)}"] = measure(
            root, b, tag, o, forced, fork
        )
    doc = {
        "observations_sha": digest(OBS.read_bytes()),
        "compiler": digest(b.read_bytes()),
        "solver": digest(Path(shutil.which("NuSMV")).read_bytes()),
        "rows": rows,
    }
    (root / "records.json").write_bytes(encode(doc))


if __name__ == "__main__":
    root, b = map(Path, sys.argv[1:])
    run(root, b.resolve())
