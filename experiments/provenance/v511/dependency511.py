"""Reorder complete job blocks, leaving every bit within its original block."""

import re
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / n) for n in ("v506", "v216")]
from order216 import rearrange
from panel506 import (
    TOOLS,
    encode,
    observe,
    read,
    registration,
    require,
    run_process,
    sample,
    sha,
)

LIMIT = 21600
MARK = "FINISHED_511"
PARAMS = ("Hard limit for cache size", "Limit for fast unique table growth")
PROBES = b"\nCTLSPEC NAME compiler_initial_state_probe := FALSE;\nINVARSPEC NAME compiler_finite_initial_probe := FALSE;\n"


def cases(g):
    require(g in ("pilot", "rest"), g)
    return {
        f"{k}-{mode}-{arm}": (k, mode, arm)
        for k, mode, arm in product(
            range(2, 7), ("split", "bypass"), ("base", "adjacent")
        )
        if (k == 2) == (g == "pilot")
    }


def ranks(jobs):
    rank = {}
    for run in sorted({j["run"] for j in jobs}):
        positions = {j["id"]: idx for idx, j in enumerate(jobs) if j["run"] == run}
        pending = {
            v: [positions[k] for k in jobs[v]["needs"]] for v in positions.values()
        }
        while pending:
            ready = [j for j, p in pending.items() if all(i in rank for i in p)]
            require(ready, run)
            chosen = min(
                ready,
                key=lambda j: (-max((rank[i] for i in pending[j]), default=-1), j),
            )
            rank[chosen] = len(rank)
            del pending[chosen]
    require(len(rank) == len(jobs), "indices")
    return rank


def reorder(m, bits):
    jobs = m["ir"]["jobs"]
    rank = ranks(jobs)
    owners = {x["id"]: x["job"] for x in m["objects"]}
    owners.update({x["received"]: x["job"] for x in m["object_receipts"]})

    def group(bit):
        name = bit.split(".")[0]
        if m["variables"][name]["kind"] != "VAR":
            return -1
        match = re.search(r"_j(\d+)(?:_|$)", name)
        if match:
            return rank[int(match[1])]
        obj = re.match(r"object_(?:receipt_)?[0-9]+(?=_|$)", name)
        return rank[owners[obj[0]]] if obj else len(rank)

    order = sorted(bits, key=group)
    require(
        len(set(order)) == len(order) == len(bits)
        and set(order) == set(bits)
        and order != bits,
        "permutation",
    )
    return order, sorted(rank, key=rank.get)


def commands(size):
    return (
        "".join(f'set "BDD.{p}" {size}\n' for p in PARAMS)
        + "set_bdd_parameters -s\nread_model -i probe.smv\ngo\nwrite_order -o actual.ord\ncompute_reachable\ncheck_fsm\ncheck_ctlspec\ncheck_invar\nprint_bdd_stats\necho "
        + MARK
        + "\nquit -x\n"
    ).encode()


def verify(text, props, size):
    text = re.sub(r"^(?:NuSMV > )+", "", text, flags=re.MULTILINE)
    require(
        not re.search(
            r"(?i)\b(error|aborting|undefined|fatal)\b|-> State:|Trace Type:", text
        ),
        "diagnostic",
    )
    require(
        text.count(MARK) == 1 and text.count("No deadlock state exists") == 1, "domain"
    )
    for key in PARAMS:
        require(
            re.findall(r"(?m)^" + re.escape(key) + r": (\d+)[ \t]*$", text)
            == [str(size)] * 2,
            key,
        )
    matches = re.findall(r"(?m)^-- specification (.+?)\s+is (true|false)[ \t]*$", text)
    require(
        len(matches) == text.count("-- specification ") == len(props) + 1, "coverage"
    )
    table = dict(matches)
    require(
        len(table) == len(matches)
        and table.pop("FALSE") == "false"
        and table.keys() == set(props.values())
        and [v.split() for v in re.findall(r"(?m)^-- invariant (.*)$", text)]
        == [["FALSE", "is", "false"]],
        "answers",
    )
    return {n: table[q] == "false" for n, q in props.items()}


def one(root, origin, k, mode, arm, audit):
    label = f"{k}-{mode}"
    d = root / (label + "-" + arm)
    src = origin / label
    if not audit:
        d.mkdir()

    def bind(n, v):
        if not audit:
            (d / n).write_bytes(v)
        require((d / n).read_bytes() == v, (d, n))

    def invoke(stem, cmd, req, limit):
        control = d / (stem + ".cmd")
        log = d / (stem + ".log")
        clock = d / (stem + ".json")
        bind(control.name, req)
        if not audit:
            with clock.open("xb") as f:
                f.write(encode([cmd, run_process(cmd, d, log, control, limit=limit)]))
        args, r = read(clock.read_bytes())
        require(args == cmd and r["log"] == sha(log.read_bytes()), stem)
        return r

    require(
        all((src / n).read_bytes() == v for n, v in sample(k, mode).items()), "input"
    )
    m = read((src / "pair.smv.map.json").read_bytes())
    smv, props = observe(m, k, mode, (src / "pair.smv").read_bytes())
    require(
        smv == (src / "probe.smv").read_bytes()
        and props == read((src / "probe.smv.map.json").read_bytes())["properties"],
        label,
    )
    pos = smv.index(b"CTLSPEC")
    raw = smv[:pos] + PROBES + smv[pos:]
    bind("probe.smv", raw)
    initial = invoke(
        "bits",
        ["NuSMV", "-int"],
        b"read_model -i probe.smv\nflatten_hierarchy\nencode_variables\nwrite_order -o start.ord\nquit -x\n",
        60,
    )
    require(not initial["exit"] and not initial["timeout"], "initial")
    bits = rearrange((d / "start.ord").read_text().splitlines(), m)
    current = (src / "solver.log").read_bytes()
    [expected] = re.findall(rb"(?m)^job_order_sha256: ([a-f0-9]{64})$", current)
    require(
        sha(("\n".join(bits) + "\n").encode()) == expected.decode(),
        "match original order",
    )
    adjacent, r = reorder(m, bits)
    chosen = bits if arm == "base" else adjacent
    order = ("\n".join(chosen) + "\n").encode()
    bind("input.ord", order)
    size = 4194304
    cmd = ["NuSMV", "-i", "input.ord", "-mono", "-dcx", "-int"]
    record = invoke("check", cmd, commands(size), LIMIT)
    record.update(
        order=sha(order),
        jobs=list(range(len(r))) if arm == "base" else r,
        model=sha(smv),
        probed=sha(raw),
        command=sha(commands(size)),
    )
    readback = d / "actual.ord"
    if record["timeout"] or record["exit"]:
        record["unknown"] = "timeout" if record["timeout"] else "exit"
        if not readback.is_file() or readback.read_bytes() != order:
            record["stage"] = "order-unconfirmed"
    else:
        require(readback.read_bytes() == order, "readback")
        record["answers"] = verify((d / "check.log").read_text(), props, size)
    return record


def check(g, doc):
    cohort = cases(g)
    reg = registration()
    require(
        reg == read((V / "v506/expected.json").read_bytes())
        and doc["solver"] == TOOLS[1]
        and doc["rows"].keys() == cohort.keys(),
        "panel",
    )
    counts = Counter()
    for key, (k, kind, arm) in cohort.items():
        r = doc["rows"][key]
        if arm == "base":
            second = doc["rows"][f"{k}-{kind}-adjacent"]
            require(
                all(r[n] == second[n] for n in ("model", "probed", "command"))
                and sorted(second["jobs"]) == r["jobs"]
                and r["order"] != second["order"],
                "source",
            )
        if "stage" in r:
            require(r["stage"] == "order-unconfirmed" and "unknown" in r, key)
        if "unknown" in r:
            require("answers" not in r and (r["timeout"] or r["exit"]), key)
            counts[r["unknown"]] += 1
        else:
            require(
                not r["exit"]
                and not r["timeout"]
                and r["answers"] == reg["rows"][f"{k}-{kind}"][1],
                key,
            )
            counts.update(complete=1, answers=len(r["answers"]))
    print(g, counts, flush=True)
    return counts


def run(work, old, g, audit):
    resource.setrlimit(resource.RLIMIT_AS, (5 << 30, 5 << 30))

    def solver():
        return sha(Path(shutil.which("NuSMV")).read_bytes())

    require(solver() == TOOLS[1], "solver")
    if g == "rest":
        require(
            check("pilot", read((work / "pilot/results.json").read_bytes()))["complete"]
            == 4,
            "pilot",
        )
    d = work / g
    if not audit:
        d.mkdir()
    rows = {}
    with ThreadPoolExecutor(16) as pool:
        tasks = {
            pool.submit(one, d, old / g, *args, audit): key
            for key, args in cases(g).items()
        }
        for t in as_completed(tasks):
            k = tasks[t]
            r = rows[k] = t.result()
            print(
                k, r.get("unknown", "ok"), r["elapsed_ms"], r["rss_bytes"], flush=True
            )
    doc = {"solver": solver(), "rows": rows}
    if not audit:
        with (d / "results.json").open("xb") as out:
            out.write(encode(doc))
    require(read((d / "results.json").read_bytes()) == doc, "audit")
    check(g, doc)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for g in ("pilot", "rest"):
            check(g, read((D / (g + ".json")).read_bytes()))
    else:
        root, old, g, *flags = sys.argv[1:]
        require(flags in ([], ["--audit"]), "flags")
        run(Path(root), Path(old), g, bool(flags))
