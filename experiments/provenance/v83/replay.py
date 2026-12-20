"""Schedule-guided trace search and independent full-transition replay on frozen models."""

import re, sys, argparse
from pathlib import Path
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from xml.etree import ElementTree as ET

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v82"))
from distance import DESIGN, MODELS, named, read, require, validate, emit, digest
import certify


def domains(model):
    fields = {"state": set(), "input": set()}
    kind = None
    for line in model.read_text().splitlines():
        if not line.startswith(" "):
            kind = {"VAR": "state", "FROZENVAR": "state", "IVAR": "input"}.get(line)
        elif kind and line.strip():
            key, value = line.strip()[:-1].split(" : ", 1)
            if not re.fullmatch(r"\{\w+\}|(\d+)\.\.\1", value):
                fields[kind].add(key)
    require(
        "actor" in fields["input"] and "run_pair_placed_0" in fields["state"],
        "declarations",
    )
    return fields


def inspect(path, model, m, n0, n1):
    [p] = m["run_pair"]["placements"]
    [member] = m["members"]
    [o] = m["objects"]
    f = p["file"]
    last = n0 + n1
    fields = domains(model)
    n = 0
    witness = None
    for _, node in ET.iterparse(path):
        if node.tag != "node":
            continue
        states = node.findall("state")
        inputs = node.findall("input")
        require(len(states) == 1 and len(inputs) == int(n < last), "frames")
        for block in states + inputs:
            require(
                int(block.get("id")) == n + 1 + int(block.tag == "input"), "sequence"
            )
            values = {v.get("variable"): v.text for v in block}
            require(
                len(values) == len(block) and fields[block.tag] <= values.keys(),
                "missing values",
            )
            if block.tag == "input":
                require(
                    values["actor"] == ("1" if n < n0 else "2")
                    and values["cancel_job"] == "0",
                    "schedule",
                )
                continue

            def flag(q):
                require(values[q] in ("TRUE", "FALSE"), "boolean")
                return values[q] == "TRUE"

            require(flag(o["id"]) == flag(member["presence"]) == (n >= n0), "saved")
            require(flag(member["source_file"]) == (n >= n0 - 1), "generated")
            hit = flag(p["placed"])
            require(
                hit
                == flag(p["member_receipt"])
                == flag(f)
                == flag(f + "_shared")
                == flag("run_pair_placement"),
                "same member",
            )
            if n < last:
                require(not hit, "early")
            else:
                witness = hit
        n += 1
        node.clear()
    require(n == last + 1 and witness is not None, "truncated")
    return witness


def execute(d, key, cmd, limit, audit):
    script = d / (key + ".cmd")
    log = d / (key + ".log")
    status = d / (key + ".json")
    if not audit:
        script.write_text(cmd)
        row = named.run_process(["NuSMV", "-int"], d, log, script, limit)
        emit(status, row)
    info = read(status)
    require(script.read_text() == cmd and digest(log) == info["log"], "commands")
    return log.read_text(errors="replace"), info


def run(a):
    validate(a.binary)
    base = a.inputs
    require(
        digest(base / "models.json") == MODELS
        and digest(base / "design.json") == DESIGN,
        "archive",
    )
    cases = read(base / "design.json")
    meta = read(base / "models.json")
    keys = [k for k in cases if not a.pilot or cases[k]["n"] in (0, 4)]
    keys.sort(key=lambda k: -cases[k]["n"])
    name = "sample" if a.pilot else "grid"
    if a.choice is not None:
        name += f"-choice-{a.choice}"
        keys = [k for k in keys if k.endswith("-artifact-1")]
    out = a.root / name
    if not a.audit:
        out.mkdir()

    def process(k):
        model = base / "models" / k / "pair.smv"
        mapping = model.with_suffix(".smv.map.json")
        require(
            digest(model) == meta[k]["model"] and digest(mapping) == meta[k]["mapping"],
            "identity",
        )
        d = out / k
        if not a.audit:
            d.mkdir()
        m = read(mapping)
        r = cases[k]
        n0, n1 = [len(j["steps"]) for j in m["ir"]["jobs"]]
        n0 += 1
        require(n0 + n1 == r["n"] + 5, "length")
        pick = (
            f' -c "version_j0_s{n0 - 2} = version_j1_s{n1 - 2}"'
            if m["objects"][0]["cache"]
            else ""
        )
        start = f"read_model -i {model.resolve()}\ngo_bmc\n"
        select = (
            ""
            if a.choice is None
            else f" & (pc_j1 = s{n1 - 2} -> choice_j1_s{n1 - 2} = {a.choice})"
        )
        cmd = (
            start
            + f'bmc_pick_state{pick}\nbmc_inc_simulate -k {n0} -t "actor = 1 & cancel_job = 0"\nbmc_inc_simulate -k {n1} -t "actor = 2 & cancel_job = 0{select}"\nshow_traces -o trace.xml -p 4\nquit -x\n'
        )
        text, sim = execute(d, "simulate", cmd, a.limit, a.audit)
        row = dict(simulation=sim, model=digest(model), status="unknown")
        if sim["timeout"] or sim["exit"]:
            return row
        require(
            not re.search(r"(?im)\b(error|undefined|aborting|unknown command)\b", text),
            "simulation",
        )
        xml = d / "trace.xml"
        row["xml"] = digest(xml)
        hit = inspect(xml, model, m, n0, n1)
        replay = (
            start
            + "echo BEGIN\nread_trace trace.xml\nexecute_traces -v -e sat\necho COMPLETE\nquit -x\n"
        )
        log, rep = execute(d, "execute", replay, a.limit, a.audit)
        row["replay"] = rep
        if rep["timeout"] or rep["exit"]:
            return row
        require(certify.accepts(log, rep, n0 + n1), "invalid witness")
        # One simulation need not reach an existentially reachable state.
        require(not hit or r["expected"] == "reach", "unexpected placement")
        if a.choice is not None:
            require(hit == bool(a.choice), "choice control")
        status = "control-trace-only" if r["expected"] != "reach" else "not-observed"
        row.update(status="witness" if hit else status, depth=n0 + n1)
        return row

    rows = {}
    with ThreadPoolExecutor(a.workers) as pool:
        work = {pool.submit(process, k): k for k in keys}
        for i, f in enumerate(as_completed(work), 1):
            k = work[f]
            rows[k] = f.result()
            if i % 12 == 0:
                print(i, Counter(r["status"] for r in rows.values()), flush=True)
    emit(out / "rows.json", rows)
    print(len(rows), Counter(r["status"] for r in rows.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ("binary", "inputs", "root"):
        p.add_argument(name, type=Path)
    p.add_argument("--workers", type=int, default=6)
    p.add_argument("--pilot", action="store_true")
    p.add_argument("--audit", action="store_true")
    p.add_argument("--choice", type=int, choices=(0, 1))
    p.add_argument("--limit", type=int, default=900)
    run(p.parse_args())
