"""Explore how the optional dependency rule affects neutral file-read observations."""

import argparse
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v18"))
import assess
import availability
import certify
import named
import prefix
import recipes
import replay_audit
import strengthen
from cohort import compile_one, digest, read, require, write

SMALL = "confirm-106"
LARGE = "dev-238"
FLOWS = ["all", "per-output"]
MODES = ["free", "off"]


def prepare(a, source):
    a.out.mkdir()
    write(a.out / "run.json", {"binary": digest(a.binary)})
    for scenario in ["prior", *FLOWS]:
        root = a.out / scenario
        root.mkdir()
        index = {}
        for k in [SMALL, LARGE]:
            for mode in MODES:
                key = mode + "/" + k
                src = a.root / "cohort" / key
                parent = root / mode
                parent.mkdir(exist_ok=True)
                options = ["--trace-received-reads"]
                if scenario != "prior":
                    options += ["--opaque-flow", scenario]
                if mode == "off":
                    options.append("--no-opaque-reads")
                row = compile_one(
                    a.binary.resolve(), parent, src / "input.yml", k, options
                )
                require(
                    row.get("flat")
                    and row["explicit"] > 0
                    and row["input"] == source[key]["input"],
                    "model",
                )
                if scenario == "prior":
                    require(
                        row["mapping"] == source[key]["mapping"]
                        and row["model"] == source[key]["model"],
                        "default drift",
                    )
                else:
                    require(row["model"] != source[key]["model"], "unchanged")
                index[key] = row
                print(scenario, key, row["bytes"], flush=True)
        write(root / "index.json", index)


def audit_attempt(d, src, key, m, terms):
    r = read(d / "record.json")
    [trial] = r["trials"]
    require(trial["goal"] == "explicit" and trial["rank"] == 0, "goal")
    path = d / "0/explicit"
    depth, order = prefix.schedules(m, (src / "model.smv").read_text(), None)[0]
    require(read(d / "0/terms.json") == {"order": list(order), "terms": terms}, "order")
    require(
        (path / "commands").read_text()
        == certify.stop(prefix.request(["explicit"], depth), True),
        "command",
    )
    require(read(path / "attempt.json") == trial, "trial")
    for name, col in [
        ("prefix.smv", "model"),
        ("commands", "commands"),
        ("search.log", "log"),
    ]:
        require(digest(path / name) == trial[col], name)
    found = prefix.decode(
        (path / "search.log").read_text(errors="replace"),
        ["explicit"],
        depth,
        not trial["timeout"] and not trial["exit"],
    )["explicit"]
    require(found == trial["depth"] and bool(found) == ("replay" in trial), "depth")
    result = replay_audit.evidence(d, src / "model.smv", key, m, None, terms)
    row = trial.get("replay", {})
    return {
        "answer": result.get("explicit", "unknown"),
        "bound": depth,
        "prefix_depth": found,
        "search_ms": trial["elapsed_ms"],
        "search_rss": trial["rss_bytes"],
        "search_exit": trial["exit"],
        "replay_ms": row.get("elapsed_ms"),
        "replay_rss": row.get("rss_bytes"),
        "replay_exit": row.get("exit"),
    }


def trial(a, flow, k, mode):
    root = a.out / flow
    index = read(root / "index.json")
    key = mode + "/" + k
    spec = SimpleNamespace(
        root=root,
        index=index,
        named=False,
        limit=1,
        goals=["explicit"],
        timeout=1500,
        replay_timeout=4500,
        fast_exit=True,
    )
    src, m, _, terms = prefix.base_data(spec, key)
    require(
        m["opaque_reads"]["flow"] == flow
        and m["opaque_reads"]["disabled"] == (mode == "off"),
        "policy",
    )
    d = a.out / "evidence" / flow / key
    if k == LARGE and mode == "free":
        if not a.audit:
            certify.one(spec, key, d)
        return audit_attempt(d, src, key, m, terms)
    if k == LARGE:
        q, _ = strengthen.stronger(m, mode, "explicit")
        method = "sat"
        bound = 3
        probe = "strengthened"
    else:
        method = "backward"
        bound = 0
        probe = "explicit"
        q = {"initial": "TRUE", "explicit": terms["explicit"]}
    if not a.audit:
        d.mkdir(parents=True)
        row = named.check(
            d, src / "model.smv", q, method, bound, 1300 if k == LARGE else 200, True
        )
        write(d / "row.json", row)
    row = read(d / "row.json")
    recipes.parse((d / "commands").read_text(), q.keys(), bound, True)
    answer = assess.verify_direct(d, src / "model.smv", q, True)[probe]
    if k == LARGE and answer == "reach":
        answer = "unknown"
    return {
        "answer": answer,
        "method": method,
        "ms": row["elapsed_ms"],
        "rss": row["rss_bytes"],
        "exit": row["exit"],
    }


def main(a):
    source = {
        mode + "/" + x["key"]: x
        for mode, x in availability.tasks(a.root / "cohort")
        if x["explicit"]
    }
    require(
        set(source) == {mode + "/" + k for mode in MODES for k in [SMALL, LARGE]},
        "sample",
    )
    if a.prepare:
        prepare(a, source)
        return
    require(read(a.out / "run.json") == {"binary": digest(a.binary)}, "binary")
    out = {}
    for size, k in [("small", SMALL), ("large", LARGE)]:
        if a.size and a.size != size:
            continue
        for mode in MODES:
            for flow in FLOWS:
                if a.flow and flow != a.flow or a.mode and mode != a.mode:
                    continue
                label = flow + "/" + mode + "/" + k
                row = trial(a, flow, k, mode)
                print(label, row, flush=True)
                out[label] = row
    if a.audit and a.summary:
        require(len(out) == 8, "denominator")
        write(a.summary, out)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ("binary", "root", "out"):
        p.add_argument(name, type=Path)
    p.add_argument("--prepare", action="store_true")
    p.add_argument("--audit", action="store_true")
    p.add_argument("--summary", type=Path)
    p.add_argument("--flow", choices=FLOWS)
    p.add_argument("--mode", choices=MODES)
    p.add_argument("--size", choices=["small", "large"])
    main(p.parse_args())
