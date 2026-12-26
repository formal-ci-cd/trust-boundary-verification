"""Replay the serialized values in NuSMV's SAT trace executor. No new workflow evaluation."""

import re
import resource
import shutil
import sys
from concurrent.futures import ProcessPoolExecutor
from itertools import repeat
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.sax.saxutils import escape, quoteattr

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v423"))
from cli423 import LEVELS, TOOLS, check, dump, read, require, run_process, sha


def reference():
    rows = {}
    for stage in LEVELS:
        doc = read((D.parent / f"v423/{stage}.json").read_bytes())
        check(doc, stage)
        for n, r in doc["rows"].items():
            require(n not in rows and "unknown" not in r, "input")
            rows[n] = (stage, r)
    return rows


def normalize(frames, m, *, allow_initial=False):
    variables = m["variables"]
    state_keys = {n for n, v in variables.items() if v["kind"] in ("VAR", "FROZENVAR")}
    input_keys = {n for n, v in variables.items() if v["kind"] == "IVAR"}
    require(len(state_keys) + len(input_keys) == len(variables), "state types")

    def fill(row, names):
        vals = {k: row[k] for k in names if k in row}
        for n in names - vals.keys():
            one = re.fullmatch(r"\{(\w+)\}", variables[n]["domain"])
            require(one is not None, ("missing", n))
            vals[n] = one[1]
        return vals

    states = [fill(t["values"], state_keys) for t in frames]
    actions = [fill(t["inputs"], input_keys) for t in frames[:-1]]
    loops = [i for i, f in enumerate(frames) if f["loop_start"]]
    require(
        len(loops) <= 1
        and (
            not loops or (loops[0] < len(states) - 1 and states[loops[0]] == states[-1])
        ),
        "loop",
    )
    require(
        len(states) >= (1 if allow_initial else 2) and not frames[-1]["inputs"],
        "trace length or last action",
    )
    return states, actions, loops


def xml(path, xs, us):
    with path.open("x") as f:
        f.write(
            '<?xml version="1.0" encoding="UTF-8"?>\n<counter-example type="1" desc="Fixed trace">'
        )

        def fields(name, i, vals):
            f.write(f'<{name} id="{i}">')
            for k, v in sorted(vals.items()):
                f.write(f"<value variable={quoteattr(k)}>{escape(v)}</value>")
            f.write(f"</{name}>")

        for i, x in enumerate(xs):
            f.write("<node>")
            fields("state", i + 1, x)
            if i < len(us):
                fields("input", i + 2, us[i])
            f.write("</node>")
        f.write("<loops> </loops></counter-example>")


def replay(d, states, actions, negative):
    if negative:
        require(actions[0]["actor"] != "0", "actor not active")
        actions = [{**actions[0], "actor": "0"}, *actions[1:]]
    seed = d / "fixed.xml"
    xml(seed, states, actions)
    control = d / "commands.txt"
    control.write_bytes(
        b"read_model -i pair.smv\ngo_bmc\nread_trace fixed.xml\nexecute_traces -e sat 1\nquit -x\n"
    )
    log = d / "sat.log"
    rec = run_process(["NuSMV", "-int"], d, log, control, limit=180)
    txt = log.read_text()
    require(
        not rec["timeout"] and "Trace is stored at 1 index" in txt,
        (d.name, "load", txt[-350:]),
    )
    accepted = "Trace 1 execution completed successfully." in txt
    steps = re.findall(r"(?m)^([0-9]+) steps performed\.$", txt)
    if negative:
        require(
            not accepted and "execution failed" in txt, (d.name, "negative", txt[-360:])
        )
    else:
        require(
            rec["exit"] == 0
            and accepted
            and steps == [str(len(actions))]
            and not re.search(
                r"\b(error|aborting|undefined|invalid|fatal)\b", txt, re.IGNORECASE
            ),
            (d.name, rec["exit"], steps, txt[-420:]),
        )
    return [sha(seed.read_bytes()), rec["log"], rec["elapsed_ms"], rec["rss_bytes"]]


def one(root, archive, item):
    k, (stage, ref) = item
    inpath = archive / stage / k
    data = (inpath / "result.log").read_bytes()
    raw = (inpath / "pair.smv").read_bytes()
    meta = (inpath / "pair.smv.map.json").read_bytes()
    require(
        [sha(x) for x in (data, raw, meta)]
        == [ref["log"], ref["model"], ref["mapping"]],
        k,
    )
    report = read(data)
    m = read(meta)
    names = {v: n for n, v in report["selected_properties"].items()}
    rows = {}
    control = None
    for w in report["witnesses"]:
        n = names[w["property"]]
        require(n not in rows and len(w["states"]) == ref["lengths"][n], "length")
        states, actions, loops = normalize(w["states"], m)

        def trial(negative, xs=states, us=actions):
            with TemporaryDirectory(dir=root) as temp:
                d = Path(temp)
                (d / "pair.smv").write_bytes(raw)
                return replay(d, xs, us, negative)

        results = trial(False)
        rows[n] = [len(actions), len(states[0]), len(actions[0]), loops, *results]
        if k == "10-wide-K_one":
            control = trial(True)
    require(rows.keys() == ref["lengths"].keys(), "paths")
    return k, {"paths": rows, "negative": control, "source": sha(data)}


def validate(result, items):
    require(result.keys() == items.keys(), "cohort")
    paths = steps = loops = 0
    for k, t in result.items():
        ref = items[k][1]
        require(
            t["paths"].keys() == ref["lengths"].keys() and t["source"] == ref["log"],
            "binding",
        )
        require((t["negative"] is not None) == (k == "10-wide-K_one"), "negative")
        for n, (count, x, u, loop, xmlsha, logsha, ms, rss) in t["paths"].items():
            require(
                count == ref["lengths"][n] - 1
                and x > 0
                and u > 0
                and len(loop) <= 1
                and all(0 <= i < count for i in loop)
                and ms > 0
                and rss > 0
                and all(len(bytes.fromhex(v)) == 32 for v in [xmlsha, logsha]),
                k,
            )
            paths += 1
            steps += count
            loops += len(loop)
    print(len(items), paths, steps, loops, flush=True)


def partition(stage):
    return {
        n: r
        for n, r in reference().items()
        if ("pilot" if n.startswith("10-wide-K_") else "rest") == stage
    }


def main(root, archive, stage, *, panel=None):
    def cohort(name):
        return partition(name) if panel is None else panel(archive, name)

    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    require(
        sha(Path(shutil.which("NuSMV")).read_bytes()) == TOOLS[1]
        and stage in ("pilot", "rest"),
        "solver",
    )
    if stage == "rest":
        validate(read((root / "pilot/results.json").read_bytes()), cohort("pilot"))
    d = root / stage
    d.mkdir()
    items = cohort(stage)
    rows = {}
    with ProcessPoolExecutor(6) as pool:
        for n, v in pool.map(one, repeat(d), repeat(archive), items.items()):
            print(n, len(v["paths"]), flush=True)
            rows[n] = v
    validate(rows, items)
    dump(d / "results.json", rows)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
    else:
        for stage in ("pilot", "rest"):
            validate(read((D / (stage + ".json")).read_bytes()), partition(stage))
