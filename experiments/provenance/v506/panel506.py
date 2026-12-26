"""Parametric paired DAGs that force simultaneous pending creates at the observed entry."""

import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / n) for n in ("v468", "v475", "v505")]
from basis475 import EXACT
from inputs468 import encode, inputs, sha
from measure505 import TOOLS, read, require, run_process, signature


def sample(k, mode):
    y = inputs(0, "NNNN", "0" if mode == "atomic" else "1", "1", "0", "SFrw")
    cfg = read(y["settings.json"])
    cfg["send_write_tokens"] = False
    y["settings.json"] = encode(cfg)
    source = "name: Notes\non: pull_request\njobs:\n"
    for i in range(2 * k + 1):
        label = "a" if i == 0 else f"b{i}" if i <= k else f"c{i - k}"
        source += f"  {label}:\n"
        if i > k:
            parents = "a" if mode == "bypass" and i == k + 1 else f"a, b{i - k}"
            source += f"    needs: [{parents}]\n"
        source += f"""    runs-on: ubuntu-latest
    permissions: {{contents: read}}
    steps:
      - run: echo sample{label} > {label}.txt
      - uses: actions/upload-artifact@v4
        with:
          name: report
          path: {label}.txt
          overwrite: {str(i != 0).lower()}
"""
    y["source.yml"] = source.encode()
    return y


def panel(g):
    require(g in ("pilot", "rest"), g)
    return {
        f"{k}-{mode}": (k, mode)
        for k, mode in product(range(1, 7), ("atomic", "split", "bypass"))
        if (k <= 2) == (g == "pilot")
    }


def forecast(k, mode):
    values = {"no_pr_artifact_boundary": True}
    for m, label in enumerate(EXACT):
        hit = False
        for n in range(k + 1):
            allowed = n == 0 or mode != "atomic"
            mask = 1 if n == k and mode == "split" else 5
            values[f"probe_{m}_{n}"] = allowed and mask == m
            hit |= values[f"probe_{m}_{n}"]
        values["no_delivery_object_0_saved_entry_" + label] = hit
    return values


def registration():
    return {
        "plan": sha((D / "plan.md").read_bytes()),
        "tools": TOOLS,
        "rows": {
            key: [signature(sample(k, mode)), forecast(k, mode)]
            for g in ("pilot", "rest")
            for key, (k, mode) in panel(g).items()
        },
    }


def observe(m, k, mode, raw):
    variables = m["variables"]
    queued = sorted(n for n in variables if n.startswith("artifact_pending_"))
    require(len(queued) == (0 if mode == "atomic" else 2 * k), "pending")
    require(
        m["ir"]["jobs"][0]["id"] == "a"
        and len(m["ir"]["jobs"]) == 2 * k + 3
        and len(m["object_receipts"]) == 2 * (2 * k + 1),
        "jobs",
    )
    require(
        [q["code"] for q in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "diagnostics",
    )
    total = " + ".join(f"(case {v} : 1; TRUE : 0; esac)" for v in queued) or "0"
    defs = ["DEFINE", f"  pending_total := {total};"]
    for n in range(k + 1):
        defs.append(f"  counted_{n} := pending_total = {n};")
    props = {"no_pr_artifact_boundary": m["properties"]["no_pr_artifact_boundary"]}
    saved = "delivery_object_0_saved"
    for j, suffix in enumerate(EXACT):
        key = "no_" + saved + "_entry_" + suffix
        props[key] = m["properties"][key]
        for n in range(k + 1):
            body = f"({saved} & counted_{n})"
            for i, outcome in enumerate(("gain", "plain", "missing")):
                term = "EF delivery_object_0_" + outcome
                if not j & (1 << i):
                    term = f"!({term})"
                body = f"({body} & {term})"
            props[f"probe_{j}_{n}"] = f"AG !(!{saved} & EX {body})"
    core = b"".join(
        line
        for line in raw.splitlines(keepends=True)
        if not line.startswith(b"CTLSPEC NAME ")
    )
    require(b"CTLSPEC" not in core and b"pending_total" not in core, "core")
    probe = (
        core
        + (
            "\n".join(defs)
            + "\n"
            + "".join(
                f"CTLSPEC NAME {name} := {expr};\n" for name, expr in props.items()
            )
        ).encode()
    )
    return probe, props


def one(root, b, tag, args, audit):
    k, mode = args
    d = root / tag
    y = sample(k, mode)
    if not audit:
        d.mkdir()

    def bind(n, data):
        if not audit:
            (d / n).write_bytes(data)
        require((d / n).read_bytes() == data, n)

    def invoke(n, cmd, limit):
        path = d / (n + ".json")
        log = d / (n + ".log")
        if not audit:
            with path.open("xb") as f:
                f.write(encode([cmd, run_process(cmd, d, log, limit=limit)]))
        actual, obs = read(path.read_bytes())
        require(actual == cmd and sha(log.read_bytes()) == obs["log"], n)
        return obs

    for name, data in y.items():
        bind(name, data)
    build = invoke(
        "build",
        [
            str(b),
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--no-job-limit",
            "--compare-initial-outcomes",
            "--exact-receipt-outcomes",
            "--output",
            "pair.smv",
        ],
        None,
    )
    require(not build["exit"], tag)
    raw = (d / "pair.smv").read_bytes()
    meta = (d / "pair.smv.map.json").read_bytes()
    m = read(meta)
    probe, props = observe(m, k, mode, raw)
    bind("probe.smv", probe)
    bind(
        "probe.smv.map.json",
        encode(
            {**m, "properties": props, "primary_property": "no_pr_artifact_boundary"}
        ),
    )
    cmd = [
        str(b),
        "verify",
        "probe.smv",
        "--answers-only",
        "--job-order",
        "--monolithic",
        "--large-bdd-tables",
        "--timeout",
        "21600",
        "--log",
        "solver.log",
    ]
    obs = invoke("call", cmd, 21720)
    log = (d / "solver.log").read_bytes()
    obs.update(
        source=signature(y),
        model=sha(raw),
        mapping=sha(meta),
        probe=sha(probe),
        solver=sha(log),
        variables=len(m["variables"]),
    )
    if obs["timeout"] or obs["exit"]:
        obs["unknown"] = (
            "timeout"
            if obs["timeout"] or b'"status": "timeout"' in (d / "call.log").read_bytes()
            else "exit"
        )
        return obs
    r = read((d / "call.log").read_bytes())
    require(
        b"No deadlock state exists" in log
        and log.count(b"TBV_BDD_CHECKS_FINISHED") == 1
        and r["initial_states_nonempty"]
        is r["ctl_initial_states_nonempty"]
        is r["answers_only"]
        is True
        and not r["witnesses"]
        and r["status"] == "completed-with-unknown-coverage",
        tag,
    )
    rows = {v["expression"]: v["value"] for v in r["properties"]}
    require(
        len(rows) == len(r["properties"]) == len(props)
        and all(type(v) is bool for v in rows.values()),
        tag,
    )
    obs["positive"] = {n: not rows[q] for n, q in props.items()}
    return obs


def check(g, doc):
    ref = registration()
    require(
        ref == read((D / "expected.json").read_bytes())
        and doc["tools"] == TOOLS
        and doc["rows"].keys() == panel(g).keys(),
        g,
    )
    counts = Counter()
    for key, r in doc["rows"].items():
        sig, q = ref["rows"][key]
        require(
            r["source"] == sig
            and r["elapsed_ms"] > 0
            and r["rss_bytes"] > 0
            and all(
                len(bytes.fromhex(r[n])) == 32
                for n in ("model", "mapping", "probe", "solver", "log")
            ),
            key,
        )
        if "unknown" in r:
            require("positive" not in r and (r["exit"] or r["timeout"]), key)
            counts[r["unknown"]] += 1
            continue
        require(
            q.keys() == r["positive"].keys() and not r["exit"] and not r["timeout"], key
        )
        counts.update(
            complete=1,
            answers=len(q),
            different=sum(x != r["positive"][n] for n, x in q.items()),
        )
    print(g, counts, flush=True)
    require(not counts["different"], g)
    return counts


def run(work, b, g, audit):
    resource.setrlimit(resource.RLIMIT_AS, (6 << 30, 6 << 30))

    def tools():
        return [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))]

    require(
        tools() == TOOLS and registration() == read((D / "expected.json").read_bytes()),
        "setup",
    )
    if g == "rest":
        prior = check("pilot", read((work / "pilot/results.json").read_bytes()))
        require(prior["complete"] == 6 and not prior["different"], "pilot")
    folder = work / g
    if not audit:
        folder.mkdir()
    rows = {}
    with ThreadPoolExecutor(12) as pool:
        jobs = {
            pool.submit(one, folder, b, tag, args, audit): tag
            for tag, args in panel(g).items()
        }
        for f in as_completed(jobs):
            k = jobs[f]
            x = rows[k] = f.result()
            print(k, x["elapsed_ms"], x.get("unknown", "completed"), flush=True)
    doc = {"tools": tools(), "rows": rows}
    path = folder / "results.json"
    if not audit:
        with path.open("xb") as out:
            out.write(encode(doc))
    require(read(path.read_bytes()) == doc, g)
    check(g, doc)


if __name__ == "__main__":
    if sys.argv[1:] == ["--register"]:
        with (D / "expected.json").open("xb") as out:
            out.write(encode(registration()))
    elif len(sys.argv) == 1:
        for g in ("pilot", "rest"):
            check(g, read((D / (g + ".json")).read_bytes()))
    else:
        work, b, g, *opts = sys.argv[1:]
        require(opts in ([], ["--audit"]), "flags")
        run(Path(work), Path(b).resolve(), g, bool(opts))
