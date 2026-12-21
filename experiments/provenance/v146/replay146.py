"""Complete a reduced, finite placement witness without COI and execute every transition."""

from pathlib import Path
from xml.etree import ElementTree as ET
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import argparse, sys, threading, time, re, resource

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v126"), str(V / "v134")]
from compare126 import read, require, emit, digest, check_solver, inputs
from joint import named
from traces134 import evidence, TARGET, WRITE


def command(d, label, text, limit, audit):
    script = d / (label + ".cmd")
    raw = d / (label + ".json")
    log = d / (label + ".log")
    args = ["NuSMV", "-int"]
    if not audit:
        with script.open("x") as f:
            f.write(text)
        state = named.run_process(args, d, log, script, limit)
        emit(raw, dict(args=args, script=digest(script), limit=limit, **state))
    v = read(raw)
    require(
        v["args"] == args
        and v["script"] == digest(script)
        and script.read_text() == text
        and v["log"] == digest(log)
        and v["limit"] == limit,
        "job",
    )
    return log.read_text(errors="replace").replace("NuSMV > ", ""), v


def valid(text, state):
    # Allow enumeration names (e.g. failed) as values in the trace itself.
    return (
        not state["timeout"]
        and not state["exit"]
        and not re.search(
            r"(?im)type error|syntax error|unknown command|aborting|missing value|^error:|undefined symbol",
            text,
        )
    )


def declarations(path):
    fields = {"state": set(), "input": set()}
    section = None
    for line in path.read_text().splitlines():
        if not line.startswith(" "):
            section = {"VAR": "state", "IVAR": "input", "FROZENVAR": "state"}.get(line)
        elif section and line.strip():
            key = line.strip().split(" : ", 1)[0]
            require(re.fullmatch(r"\w+", key) and key not in fields[section], "name")
            fields[section].add(key)
    require(
        {"actor", "cancel_job"} <= fields["input"] and "pc_j0" in fields["state"],
        "declarations",
    )
    return fields


def frames(path):
    for _, frame in ET.iterparse(path):
        if frame.tag == "loops":
            require(not (frame.text or "").strip(), "loop")
        if frame.tag != "node":
            continue
        blocks = {}
        for block in frame:
            tag = block.tag
            require(
                tag not in blocks and tag in ("input", "state", "combinatorial"), "type"
            )
            items = {x.get("variable"): x.text for x in block}
            require(len(items) == len(block) and None not in items, "assignments")
            blocks[tag] = (int(block.get("id")), items)
        require("state" in blocks, "state")
        yield blocks
        frame.clear()


def check_xml(m, doc, partial, full, goal, subject=None):
    fields = declarations(m)
    states = []
    projected = 0
    total = 0
    inputs = 0
    for i, (a, b) in enumerate(zip(frames(partial), frames(full), strict=True), 1):
        for tag, (index, visible) in a.items():
            idx, values = b[tag]
            require(
                index == idx and all(values[k] == v for k, v in visible.items()),
                "projection",
            )
            projected += len(visible)
        require(
            b["state"][0] == i and fields["state"] <= b["state"][1].keys(),
            "complete state",
        )
        states.append(b["state"][1])
        total += sum(len(block[1]) for block in b.values())
        if "input" in b:
            require(
                b["input"][0] == i + 1
                and fields["input"] <= b["input"][1].keys()
                and i == inputs + 1,
                "complete input",
            )
            inputs += 1
    require(inputs == len(states) - 1 and inputs > 0, "length")
    witness = evidence(
        doc,
        subject if subject is not None else dict(opts=[], opaque=False, section="long"),
        states,
        goal,
    )
    require(witness["permission"] == (goal == WRITE), "authority")
    return dict(witness=witness, steps=inputs, projected=projected, all_values=total)


def execute(root, d, k, goal, audit, subject=None):
    m = root / k / "pair.smv"
    mapping = m.with_suffix(".smv.map.json")
    doc = read(mapping)
    if not audit:
        d.mkdir()
    info = dict(goal=goal, model=digest(m), mapping=digest(mapping), runs={})

    def run(name, script, limit):
        text, r = command(d, name, script, limit, audit)
        info["runs"][name] = dict(
            ms=r["elapsed_ms"],
            rss=r["rss_bytes"],
            timeout=r["timeout"],
            exit=r["exit"],
            log=r["log"],
        )
        return text, r

    prefix = f"read_model -i {m.resolve()}\n"
    load = "set cone_of_influence\n" + prefix + "go\ndynamic_var_ordering -e sift\n"
    text, r = run(
        "search",
        load
        + f'echo BEGIN\ncheck_invar -s backward -p "!{goal}"\nshow_traces -v -p 4 -o partial.xml 1\necho COMPLETE\nquit -x\n',
        1200,
    )
    part = d / "partial.xml"
    if (
        not valid(text, r)
        or re.findall(r"^-- invariant !(\w+)\s+is (true|false)\s*$", text, re.M)
        != [(goal, "false")]
        or not part.is_file()
    ):
        return dict(**info, status="no_reduced_witness")
    info["partial"] = digest(part)
    load = prefix + "go_bmc\necho BEGIN\n"
    text, r = run(
        "complete",
        load
        + "read_trace partial.xml\nexecute_partial_traces -v -e sat 1\nshow_traces -v -p 4 -o full.xml 2\necho COMPLETE\nquit -x\n",
        1200,
    )
    full = d / "full.xml"
    if (
        not valid(text, r)
        or text.count("Trace was successfully completed.") != 1
        or text.count("New complete trace is stored at 2 index.") != 1
        or not full.is_file()
    ):
        return dict(**info, status="not_completed")
    info["full"] = digest(full)
    info.update(check_xml(m, doc, part, full, goal, subject))
    steps = info["steps"]

    def check_steps(text):
        return re.findall(r"^-- executing step (\d+) \.\.\. ok *$", text, re.M) == list(
            map(str, range(1, steps + 1))
        )

    require(check_steps(text), "completion steps")
    template = (
        load
        + "read_trace TRACE.xml\nexecute_traces -v -e sat\necho COMPLETE\nquit -x\n"
    )
    text, r = run("replay", template.replace("TRACE", "full"), 1200)
    if not (
        valid(text, r)
        and check_steps(text)
        and text.count("Trace 1 execution completed successfully.") == 1
        and re.findall(r"^(\d+) steps? performed\.", text, re.M) == [str(steps)]
    ):
        return dict(**info, status="not_replayed")
    token = 'variable="pc_j0">waiting<'
    bad = full.read_text()
    require(token in bad, "initial value")
    bad = bad.replace(token, 'variable="pc_j0">done<', 1)
    invalid = d / "invalid.xml"
    if not audit:
        with invalid.open("x") as h:
            h.write(bad)
    require(invalid.read_text() == bad, "negative")
    info["negative"] = digest(invalid)
    text, r = run("negative", template.replace("TRACE", "invalid"), 180)
    if (
        r["timeout"]
        or text.count("Error: starting state is not initial state") != 1
        or text.count("Trace execution failed!") != 1
        or "execution completed successfully." in text
    ):
        return dict(**info, status="control_failed")
    return dict(**info, status="verified")


def main(a):
    check_solver()
    threading.stack_size(4 << 20)
    resource.setrlimit(resource.RLIMIT_AS, (5 << 30, 5 << 30))
    root = a.archive / "stage133/models"
    summary = read(V / "v142/base.json")
    require(
        digest(root / "rows.json")
        == "6f9947368883aa2833370d60b7cd9413d1141caa39a78874a5f1e4efc4340e11",
        "table",
    )
    models = read(root / "rows.json")
    fixed = {}
    for group in ("two", "four"):
        source = a.archive / (
            "stage126/coi/rows.json"
            if group == "four"
            else "stage133/current/rows.json"
        )
        require(digest(source) == summary[group]["coi_records"], "reference")
        for k, t in read(source).items():
            require(
                models[k]["model"] == digest(root / k / "pair.smv")
                and models[k]["mapping"] == digest(root / k / "pair.smv.map.json"),
                "model",
            )
            if t["answer"][2] == "reach":
                fixed[k] = WRITE if t["answer"][3] == "reach" else TARGET
    require(len(fixed) == 36 and list(fixed.values()).count(WRITE) == 30, "cohort")
    d = a.root / ("pilot" if a.small else "panel")
    if not a.audit:
        d.mkdir()
    keys = (
        ["c033", "180-reader-read"]
        if a.small
        else sorted(fixed, key=lambda k: (k.startswith("c"), k))
    )
    result = {}
    with ThreadPoolExecutor(a.workers) as pool:
        jobs = {
            pool.submit(execute, root, d / k, k, fixed[k], a.audit): k for k in keys
        }
        for task in as_completed(jobs):
            k = jobs[task]
            result[k] = task.result()
            print(time.strftime("%X"), k, result[k]["status"], flush=True)
    emit(d / "rows.json", result)
    print(Counter(x["status"] for x in result.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("archive", type=Path)
    p.add_argument("root", type=Path)
    p.add_argument("--audit", action="store_true")
    p.add_argument("--small", action="store_true")
    p.add_argument("--workers", type=int, default=16)
    main(p.parse_args())
