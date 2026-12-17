"""One-bit intervention on verified neutral histories. Never dispatch a workflow."""

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v18"))
import named
import transitions
from cohort import digest, read, require, write


def design(d, evidence):
    events = read(evidence / "events.json")
    require(len(events) == 184, "archive")
    tasks = {}
    for k, v in events.items():
        if not k.startswith("free/"):
            continue
        eligible = [r for r in v if r["choice"] != "missing"]
        if not eligible:
            continue
        chosen = min(
            eligible,
            key=lambda r: (r["executed_at"], r["source"], r["job"], r["use_step"]),
        )
        tasks[k] = {"event": chosen, "model": digest(d / "cohort" / k / "model.smv")}
    require(len(tasks) == 73, "cohort changed")
    return tasks


def variables(code):
    domains = {"state": set(), "input": set()}
    active = None
    for line in code.splitlines():
        if not line.startswith(" "):
            active = {"FROZENVAR": "state", "VAR": "state", "IVAR": "input"}.get(line)
        elif active and line.strip():
            name, raw = line.strip()[:-1].split(" : ")
            if not re.fullmatch(r"\{\w+\}|(\d+)\.\.\1", raw):
                domains[active].add(name)
    return domains


def selected_stream(d, k, rec):
    for path, seq in transitions.bodies(d, k):
        if path == rec["source"]:
            return seq
    raise ValueError("missing evidence")


def full(seq, names, depth):
    state = {"state": {}, "input": {}}
    for i, (tag, n, delta) in enumerate(seq):
        require(
            tag == ("state", "input")[i % 2] and n == (i + 1) // 2 + 1, "step order"
        )
        values = state[tag]
        values.update((k, v) for k, v in delta.items() if k in names[tag])
        require(names[tag] == values.keys(), "partial frame " + tag)
        yield tag, n, values.copy()
        if i == 2 * depth:
            return
    raise ValueError("early end")


def modified(seq, rec, site, negative):
    j = rec["job"]
    k = rec["executed_at"]
    choice = site["choice"]
    old = rec["choice"] == "read"
    first, last = site["shared_read"], site["shared_not_read"]
    if not old:
        first, last = last, first
    for i, (tag, n, values) in enumerate(seq):
        if i == 2 * k - 2:
            require(
                values[f"pc_j{j}"] == "s" + str(rec["use_step"])
                and values[first] == values[last] == "FALSE",
                "prestate",
            )
        if i == 2 * k - 1:
            require(
                values["actor"] == str(j + 1) and values[choice] == str(old).upper(),
                "old selection",
            )
            values[choice] = str(not old).upper()
        if i == 2 * k:
            require(values[first] == "TRUE" and values[last] == "FALSE", "wrong target")
            values = {first: "TRUE" if negative else "FALSE", last: "TRUE"}
        yield tag, n, values


def save_trace(path, frames, depth):
    with path.open("x") as f:
        f.write(
            '<?xml version="1.0" encoding="UTF-8"?>\n<counter-example type="0" id="1" desc="sameprefix">\n'
        )
        for tag, n, values in frames:
            if tag == "state":
                f.write("<node>\n")
            f.write(f'<{tag} id="{n}">\n')
            for name, v in values.items():
                require(
                    re.fullmatch(r"[a-zA-Z_0-9]+", name)
                    and re.fullmatch(r"[a-zA-Z_0-9-]+", v),
                    "invalid symbol",
                )
                f.write(f'<value variable="{name}">{v}</value>\n')
            f.write(f"</{tag}>\n")
            if tag == "input" or n == depth + 1:
                f.write("</node>\n")
        f.write("<loops></loops></counter-example>\n")


def build(root, k, t, d, negative):
    src = root / "cohort" / k
    require(digest(src / "model.smv") == t["model"], k)
    m = read(src / "model.smv.map.json")
    r = t["event"]
    [site] = [
        s
        for s in m["opaque_reads"]["sites"]
        if (s["job"], s["step"]) == (r["job"], r["use_step"])
    ]
    depth = r["executed_at"]
    names = variables((src / "model.smv").read_text())
    seq = full(selected_stream(root, k, r), names, depth)
    save_trace(d / "probe.xml", modified(seq, r, site, negative), depth)
    (d / "model.smv").symlink_to((src / "model.smv").resolve())


def run(root, k, t, d, negative, timeout):
    d.mkdir(parents=True)
    build(root, k, t, d, negative)
    commands = d / "commands"
    commands.write_text(
        "read_model -i model.smv\ngo_bmc\necho START22\nread_trace probe.xml\nexecute_partial_traces -v -r -e sat\necho RESULT22\nshow_traces -v -d 2\necho END22\nquit -x\n"
    )
    log = d / "result.log"
    r = named.run_process(["NuSMV", "-int"], d, log, commands, timeout)
    r.update(
        key=k,
        case=t,
        negative=negative,
        model=digest(d / "model.smv"),
        xml=digest(d / "probe.xml"),
        commands=digest(commands),
    )
    write(d / "trial.json", r)
    print(k, r["exit"], r["elapsed_ms"], flush=True)


def main(a):
    if not a.pin:
        write(a.out, design(a.root, a.evidence))
        print(digest(a.out))
        return
    require(digest(a.plan) == a.pin, "plan")
    tasks = read(a.plan)
    require(tasks == design(a.root, a.evidence), "different cases")
    a.out.mkdir()
    for k in a.only or sorted(
        tasks, key=lambda x: (a.root / "cohort" / x / "model.smv").stat().st_size
    ):
        run(a.root, k, tasks[k], a.out / k, a.negative, a.timeout)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for f in ("root", "evidence", "out"):
        p.add_argument(f, type=Path)
    p.add_argument("--plan", type=Path)
    p.add_argument("--pin")
    p.add_argument("--only", nargs="+")
    p.add_argument("--negative", action="store_true")
    p.add_argument("--timeout", type=int, default=90)
    main(p.parse_args())
