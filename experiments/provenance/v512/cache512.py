"""Measure the larger memo table independently of the unique table threshold."""

import re
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / n) for n in ("v502", "v511", "v263")]
from dependency511 import MARK, PARAMS, PROBES, commands
from order263 import order
from subset502 import CHOICE, TOOLS, encode, read, require, restore, run_process, sha

BASE = 4194304
LIMIT = 25200


def panel(g):
    archive = read((V / "v489" / f"{g}.json").read_bytes())
    arms = (
        ("10-wide-K-write", "10-wide-R-write")
        if g == "pilot"
        else (
            "48-wide-K-write",
            "56-wide-K-write",
            "64-wide-K-write",
            "72-wide-K-write",
            "72-wide-R-write",
        )
    )
    require(
        g in ("pilot", "rest")
        and archive["tools"] == TOOLS
        and set(arms) <= archive["full"].keys(),
        g,
    )
    return {
        name + f"-{size}": (
            name,
            size,
            archive["full"][name],
            archive["compact"][archive["full"][name]["tag"]]["answers"],
        )
        for name in arms
        for size in (1, 4)
    }


def layout():
    return {
        k: r["order"]
        for n, groups in ((459, ("pilot", "large")), (478, ("pilot", "rest")))
        for g in groups
        for k, r in read((V / f"v{n}/{g}.json").read_bytes())["rows"].items()
    }


def request(size):
    before = f'set "BDD.{PARAMS[0]}" {BASE}'.encode()
    after = f'set "BDD.{PARAMS[0]}" {BASE * size}'.encode()
    require(commands(BASE).count(before) == 1, "parameter")
    return commands(BASE).replace(before, after)


def response(data, props, factor):
    text = re.sub(r"^(?:NuSMV > )+", "", data.decode(), flags=re.MULTILINE)
    require(
        text.count(MARK) == 1
        and text.count("No deadlock state exists") == 1
        and not re.search(
            r"(?i)\b(error|aborting|undefined|fatal)\b|-> State:|Trace Type:", text
        ),
        "solver",
    )
    stats = {}
    for n in (
        *PARAMS,
        "Number of cache entries",
        "Number of cache look-ups",
        "Number of cache hits",
        "Number of cache collisions",
        "Memory in use",
        "Peak number of nodes",
    ):
        before, after = map(
            int, re.findall(r"(?m)^" + re.escape(n) + r": (\d+)[ \t]*$", text)
        )
        if n in PARAMS:
            require(before == after == BASE * (factor if n == PARAMS[0] else 1), n)
        stats[n] = after
    require(
        [v.split() for v in re.findall(r"(?m)^-- invariant (.*)$", text)]
        == [["FALSE", "is", "false"]],
        "initial",
    )
    records = re.findall(r"(?m)^-- specification (.+?)\s+is (true|false)[ \t]*$", text)
    actual = dict(records)
    require(
        len(records) == len(actual) == text.count("-- specification ") == 84
        and actual.pop("FALSE") == "false"
        and actual.keys() == set(props.values()),
        "series",
    )
    return stats, {n: actual[v] == "true" for n, v in props.items()}


def one(root, old, tag, item, audit):
    name, size, ref, _ = item
    src = old / name
    d = root / tag
    if not audit:
        d.mkdir()
    raw = (src / "pair.smv").read_bytes()
    meta = (src / "pair.smv.map.json").read_bytes()
    require(sha(raw) == ref["model"] and sha(meta) == ref["mapping"], name)
    m = read(meta)
    props = {n: m["properties"][n] for n in sorted(CHOICE)}
    core = b"".join(
        s for s in raw.splitlines(keepends=True) if not s.startswith(b"CTLSPEC NAME ")
    )
    require(
        b"CTLSPEC" not in core and raw.count(b"CTLSPEC NAME ") == len(m["properties"]),
        name,
    )
    model = (
        core
        + b"\n"
        + PROBES
        + "".join(f"CTLSPEC NAME {n} := {v};\n" for n, v in props.items()).encode()
    )
    for file, content in [("probe.smv", model), ("verify.cmd", request(size))]:
        if not audit:
            (d / file).write_bytes(content)
        require((d / file).read_bytes() == content, file)
    flags = order(d, m, audit, False)
    order_hash = sha((d / "byjob.ord").read_bytes())
    require(order_hash == layout()[name], (name, order_hash))
    cmd = ["NuSMV", "-dcx", "-mono", *flags, "-int"]
    log = d / "solver.log"
    if not audit:
        with (d / "time.json").open("xb") as out:
            out.write(
                encode([cmd, run_process(cmd, d, log, d / "verify.cmd", limit=LIMIT)])
            )
    args, r = read((d / "time.json").read_bytes())
    text = log.read_bytes()
    require(
        args == cmd
        and sha(text) == r["log"]
        and sha((d / "actual.ord").read_bytes()) == order_hash,
        "run",
    )
    r.update(
        model=sha(raw), probe=sha(model), order=order_hash, request=sha(request(size))
    )
    if r["timeout"] or r["exit"]:
        r["unknown"] = "timeout" if r["timeout"] else "exit"
    else:
        r["stats"], r["truth"] = response(text, props, size)
    return r


def check(g, doc):
    rows = doc["rows"]
    schedule = panel(g)
    orders = layout()
    require(doc["solver"] == TOOLS[1] and rows.keys() == schedule.keys(), "scope")
    totals = Counter()
    for tag, (name, size, ref, answers) in schedule.items():
        r = rows[tag]
        require(
            r["model"] == ref["model"]
            and r["order"] == orders[name]
            and r["request"] == sha(request(size))
            and r["elapsed_ms"] > 0
            and r["rss_bytes"] > 0,
            tag,
        )
        if size == 1:
            require(r["probe"] == rows[name + "-4"]["probe"], name)
        if "unknown" in r:
            require((r["exit"] or r["timeout"]) and "truth" not in r, tag)
            totals[r["unknown"]] += 1
            continue
        require(r["truth"].keys() == CHOICE and not r["exit"] and not r["timeout"], tag)
        truth = {**r["truth"], **restore(r["truth"])}
        require(
            len(truth) == len(answers) == 131
            and all(truth[n] is not v for n, v in answers.items()),
            tag,
        )
        require(
            r["stats"][PARAMS[0]] == BASE * size and r["stats"][PARAMS[1]] == BASE, tag
        )
        totals.update(complete=1, observed=83, derived=48)
    print(g, totals, flush=True)
    return totals


def main(work, archive, g, audit):
    resource.setrlimit(resource.RLIMIT_AS, (8 << 30, 8 << 30))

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
    data = {}
    with ThreadPoolExecutor(10) as pool:
        todo = {
            pool.submit(one, d, archive / g, tag, args, audit): tag
            for tag, args in panel(g).items()
        }
        for x in as_completed(todo):
            k = todo[x]
            r = data[k] = x.result()
            print(
                k, r.get("unknown", "ok"), r["elapsed_ms"], r["rss_bytes"], flush=True
            )
    doc = {"rows": data, "solver": solver()}
    if not audit:
        with (d / "results.json").open("xb") as out:
            out.write(encode(doc))
    require(read((d / "results.json").read_bytes()) == doc, g)
    check(g, doc)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for g in ("pilot", "rest"):
            check(g, read((D / f"{g}.json").read_bytes()))
    else:
        work, old, g, *flags = sys.argv[1:]
        require(flags in ([], ["--audit"]), "flags")
        main(Path(work), Path(old), g, bool(flags))
