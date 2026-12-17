"""Recount positive examples from successful traces. No negative conclusion from silence."""

import argparse
import re
from collections import Counter, defaultdict
from pathlib import Path

import assess
from cohort import read, require, write

SUCCESS = "v73756363657373"
FAILURE = "v6661696c757265"
PENDING = "v70656e64696e67"


def events(meta, body):
    steps = defaultdict(list)
    receipts = {}
    fields = set()
    for r in meta["object_receipts"]:
        receipts[r["received"]] = (r["job"], r["step"])
        fields.add(r["received"])
    for s in meta["opaque_reads"]["sites"]:
        outcome = f"outcome_j{s['job']}_s{s['step']}"
        steps[outcome].append(s)
        fields.update([outcome, s["shared_read"], s["shared_not_read"]])
    parts = re.split(r"-> State: (\d+)\.(\d+) <-", body)
    require(len(parts) > 1 and len(set(parts[1::3])) == 1, "expected one trace")
    state = {}
    hits = []
    prior = {}
    for i, (n, block) in enumerate(zip(parts[2::3], parts[3::3], strict=True)):
        require(int(n) == i + 1, "order")
        changes = {
            k: v
            for k, v in re.findall(
                r"^ +(\w+) = (\w+) *$", block.split("-> Input:")[0], re.MULTILINE
            )
            if k in fields
        }
        if i == 0:
            require(
                changes.keys() == fields
                and all(
                    v == (PENDING if k in steps else "FALSE")
                    for k, v in changes.items()
                ),
                "initial",
            )
        active = [
            k
            for k, v in changes.items()
            if k in steps and v in (SUCCESS, FAILURE) and state.get(k) == PENDING
        ]
        state.update(changes)
        for k in active:
            for s in steps[k]:
                j = s["job"]
                if j not in prior or prior[j][0] >= s["step"]:
                    continue
                read_now = state[s["shared_read"]] == "TRUE"
                decline = state[s["shared_not_read"]] == "TRUE"
                require(not (read_now and decline), "choice clash")
                hits.append(
                    {
                        "job": j,
                        "receipt_step": prior[j][0],
                        "receipt_transition": prior[j][1],
                        "step": s["step"],
                        "transition": i,
                        "success": state[k] == SUCCESS,
                        "result": "read"
                        if read_now
                        else "decline"
                        if decline
                        else "missing",
                    }
                )
        for k, v in changes.items():
            if k in receipts and v == "TRUE":
                j, step = receipts[k]
                prior.setdefault(j, (step, i))
    return hits


def collect(a):
    rows, _ = assess.collect(a.cohort, False, [a.direct], [a.prefixes], False)
    out = {}
    for key in rows:
        direct = a.direct / key
        meta = read(a.cohort / key / "model.smv.map.json")
        records = []

        def include(answers, path, start, end, meta=meta, records=records):
            text = path.read_text(errors="replace")
            for name, v in answers.items():
                if not v or name == "initial":
                    continue
                body = text.split(start.format(name))[1].split(end.format(name))[0]
                for e in events(meta, body):
                    records.append({**e, "method": start.split("_")[0], "query": name})

        raw = read(direct / "final.json")
        include(
            {k: v == "reach" for k, v in raw["answers"].items()},
            direct / "result.log",
            "BEGIN_{}_V16",
            "END_{}_V16",
        )
        prefix = a.prefixes / key / "record.json"
        if prefix.exists():
            for i, trial in enumerate(read(prefix)["attempts"]):
                include(
                    trial["depths"],
                    prefix.parent / str(i) / "result.log",
                    "FROM_{}_18",
                    "TO_{}_18",
                )
        out[key] = records
    return out


def stats(group):
    def shape(e):
        flags = {r["result"] for r in e}
        return "+".join(sorted(flags)) if flags else "unseen"

    return {
        "inputs": len(group),
        "observed": sum(bool(e) for e in group),
        "success": sum(any(r["success"] for r in e) for e in group),
        "any_read": sum(any(r["result"] == "read" for r in e) for e in group),
        "any_decline": sum(any(r["result"] == "decline" for r in e) for e in group),
        "any_missing": sum(any(r["result"] == "missing" for r in e) for e in group),
        "patterns": Counter(map(shape, group)),
    }


def main(a):
    require((a.prefixes / "records.json").is_file(), "wait for prefix completion")
    a.output.mkdir()
    out = collect(a)
    results = {
        k: stats([v for key, v in out.items() if key.startswith(k + "/")])
        for k in ("free", "off")
    }
    require(results["off"]["any_read"] == 0, "disabling failed")
    print(results)
    write(a.output / "records.json", out)
    write(a.output / "summary.json", results)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for f in ["cohort", "direct", "prefixes", "output"]:
        p.add_argument(f, type=Path)
    main(p.parse_args())
