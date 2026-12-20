"""Check the exact PR property window and member on each synthetic CTL witness."""

from pathlib import Path
from collections import Counter
from copy import deepcopy
import re, sys

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v92"))
from joint import read, emit, digest, require, SYMBOLS
from trace79 import atom


def window(text, sym):
    [m] = re.finditer(
        r"^-- specification AG !" + re.escape(sym) + r"\s+is false\s*$", text, re.M
    )
    body = text[m.end() :].split("\n-- specification ")[0].split("\n-- invariant ")[0]
    chunks = re.split(r"-> State: ([0-9]+)\.([0-9]+) <-", body)
    require(len(chunks) > 4 and len(set(chunks[1::3])) == 1, "single trace")
    s = {}
    states = []
    for n, (i, part) in enumerate(zip(chunks[2::3], chunks[3::3], strict=True), 1):
        require(int(i) == n, "state index")
        kv = re.findall(r"^\s+(\w+) = (\S+)\s*$", part.split("-> Input:")[0], re.M)
        require(len(dict(kv)) == len(kv), "delta")
        s.update(kv)
        states.append(s.copy())
    return states


def examine(m, s, goal):
    [p] = [
        r
        for r in m["run_pair"]["placements"]
        if r["receipt"]["relative_path"] == "sample.txt"
    ]
    require(m["run_pair"].get("selected", p["placed"]) == p["placed"], "target")
    [obj] = [o for o in m["objects"] if o["id"] == p["receipt"]["object"]]
    [member] = [
        v
        for v in m["members"]
        if v["object"] == obj["id"] and v["relative_path"] == "sample.txt"
    ]
    [r] = [r for r in m["member_receipts"] if r["received"] == p["member_receipt"]]
    require(all(r[a] == v for a, v in p["receipt"].items()), "binding")
    require((obj["job"], r["job"]) == (0, 1) and not obj["cache"], "roles")
    require(
        all(
            t["event_r0"] == atom("pull_request")
            and t["fork_r0"] == "TRUE"
            and t["event_r1"] == atom("workflow_run")
            and t["pr_placement_context"] == "TRUE"
            for t in s
        ),
        "events",
    )
    loc = obj["id"]
    held = [loc, member["presence"], member["origin"]]
    at = next(i for i, q in enumerate(s) if q[loc] == "TRUE")
    require(
        0 < at < len(s) - 1 and s[at - 1]["pc_j0"] == "s" + str(obj["step"]), "source"
    )
    require(all(row[k] == "TRUE" for row in s[at:] for k in held), "held")
    require(
        s[-2]["pc_j1"] == "s" + str(r["step"])
        and s[-1]["outcome_j1_s" + str(r["step"])] == atom("success"),
        "receipt",
    )
    file = p["file"]
    facts = {
        p["placed"],
        p["pr_placed"],
        r["received"],
        r["untrusted"],
        file,
        file + "_shared",
        file + "_untrusted",
        "pr_placement",
        goal,
    }
    require(
        all(s[-1][k] == "TRUE" for k in facts)
        and all(row[k] == "FALSE" for row in s[:-1] for k in facts),
        "simultaneous",
    )
    right = s[-1][r["scoped_write"]["contents"]]
    require(
        right == s[-1]["pr_placement_contents_write"] and right in ("TRUE", "FALSE"),
        "scope",
    )
    return dict(
        saved=at,
        placed=len(s) - 1,
        termination=s[-1]["pc_j0"],
        right=right == "TRUE",
        target=p["receipt"],
        timeline=[
            dict(
                source=v["pc_j0"],
                receiver=v["pc_j1"],
                member=v[member["presence"]],
                external=v[p["pr_placed"]],
                write=v["pr_placement_contents_write"],
            )
            for v in s
        ],
    )


def tamper(m, s):
    p = m["run_pair"]["placements"][0]
    member = m["members"][0]
    changes = [
        (0, "fork_r0"),
        (-2, member["presence"]),
        (-2, member["origin"]),
        (-1, p["file"]),
        (-1, p["placed"]),
        (-1, p["pr_placed"]),
        (-1, p["member_receipt"]),
        (-1, "pr_placement_contents_write"),
    ]
    for i, k in changes:
        clone = deepcopy(s)
        require(clone[i][k] == "TRUE", "mutation target")
        clone[i][k] = "FALSE"
        try:
            examine(m, clone, "pr_placement_contents_write")
        except (ValueError, RuntimeError, AssertionError):
            continue
        raise ValueError("mutation undetected")
    return len(changes)


def main(s, d):
    ref = read(V / "v92/summary.json")
    require(digest(s / "grid/rows.json") == ref["rows"], "archive")
    rows = read(s / "grid/rows.json")
    records = {}
    count = Counter()
    tested = 0
    for k, r in rows.items():
        if "reach" not in r["ctl"][1:]:
            continue
        path = s / "grid" / k
        meta = path / "any/pair.smv.map.json"
        log = path / "ctl/verify.log"
        record = read(path / "ctl/record.json")
        require(
            digest(log) == record["check"]
            and digest(meta) == record["map"]
            and r["model"] == record["base"] == digest(path / "any/pair.smv"),
            "digest",
        )
        m = read(meta)
        text = log.read_text()
        for i, sym in enumerate(SYMBOLS.values(), 1):
            if r["ctl"][i] != "reach":
                continue
            states = window(text, sym)
            data = examine(m, states, sym)
            if not tested and k.startswith("case") and i == 2:
                tested = tamper(m, states)
            records[k + "/" + sym] = dict(**data, log=digest(log), map=digest(meta))
            count[sym + "/" + data["termination"]] += 1
    require(len(records) == 96 and tested == 8, "coverage")
    d.mkdir(exist_ok=True)
    emit(d / "events.json", records)
    example = next(
        k
        for k, v in records.items()
        if k.endswith("contents_write") and v["termination"] == "failed"
    )
    emit(
        d / "summary.json",
        dict(
            base=ref["rows"],
            rows=digest(d / "events.json"),
            conditions=len(set(k.split("/")[0] for k in records)),
            witnesses=len(records),
            outcomes=count,
            tamper=tested,
            example=example,
            trace=records[example],
        ),
    )
    print(count, example)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
