"""Reconstruct just receipt, scheduler, PC and use flags. Keep only accepted full traces."""

import argparse
import functools
import operator
import re
from collections import Counter, defaultdict
from pathlib import Path
from xml.etree import ElementTree

from cohort import read, require, write
from history import FAILURE, PENDING, SUCCESS


def xml(path):
    for _, node in ElementTree.iterparse(path):
        if node.tag != "node":
            continue
        for block in node:
            yield (
                block.tag,
                int(block.get("id")),
                {x.get("variable"): x.text for x in block},
            )
        node.clear()


def frames(body):
    parts = re.split(r"-> (State|Input): (\d+)\.(\d+) <-", body)
    require(len(parts) > 1 and len(set(parts[2::4])) == 1, "trace")
    for i in range(1, len(parts), 4):
        tag, _, n, part = parts[i : i + 4]
        values = re.findall(r"^ +(\w+) = ([\w-]+) *$", part, re.MULTILINE)
        require(len(values) == len(dict(values)), "duplicate")
        yield tag.lower(), int(n), dict(values)


def scan(m, stream):
    receipts = defaultdict(list)
    sites = defaultdict(list)
    for r in m["object_receipts"]:
        receipts[r["job"], r["step"]].append(r["received"])
    for r in m["opaque_reads"]["sites"]:
        sites[r["job"], r["step"]].append(r)
    fields = set(functools.reduce(operator.iadd, receipts.values(), []))
    for (j, s), group in sites.items():
        fields.add(f"outcome_j{j}_s{s}")
        for r in group:
            fields.update([r["shared_read"], r["shared_not_read"]])
    before = {}
    decisions = {}
    seen = {}
    hits = []
    for i, (tag, n, changes) in enumerate(stream):
        require(tag == ("state", "input")[i % 2] and n == (i + 1) // 2 + 1, "order")
        if i == 0:
            require(
                fields <= changes.keys()
                and all(
                    changes[k] == (PENDING if k.startswith("outcome_") else "FALSE")
                    for k in fields
                ),
                "initial",
            )
            before.update(changes)
            continue
        if tag == "input":
            decisions.update(changes)
            continue
        j = int(decisions["actor"]) - 1
        if j >= 0 and (match := re.fullmatch(r"s(\d+)", before.get(f"pc_j{j}", ""))):
            s = int(match[1])
            role = f"outcome_j{j}_s{s}"
            after = changes.get(role, before.get(role))
            if sites.get((j, s)) and after in (SUCCESS, FAILURE) and j in seen:
                require(before[role] == PENDING and seen[j][0] < s, "step reused")
                for r in sites[j, s]:
                    select = decisions[r["choice"]]
                    bits = [
                        changes.get(f, before[f])
                        for f in [r["shared_read"], r["shared_not_read"]]
                    ]
                    require(
                        bits
                        in (["TRUE", "FALSE"], ["FALSE", "TRUE"], ["FALSE", "FALSE"]),
                        "choice",
                    )
                    result = (
                        "read"
                        if bits[0] == "TRUE"
                        else "decline"
                        if bits[1] == "TRUE"
                        else "missing"
                    )
                    if result != "missing":
                        require((select == "TRUE") == (result == "read"), "selector")
                    ops = m["ir"]["jobs"][j]["steps"][s]["operations"]
                    kind = (
                        "with_unsupported"
                        if any(x["kind"] == "Unsupported" for x in ops)
                        else "opaque_only"
                    )
                    hits.append(
                        {
                            "job": j,
                            "received": seen[j][0],
                            "received_at": seen[j][1],
                            "use_step": s,
                            "executed_at": n - 1,
                            "success": after == SUCCESS,
                            "choice": result,
                            "shape": kind,
                        }
                    )
            if any(
                before[r] == "FALSE" and changes.get(r) == "TRUE"
                for r in receipts.get((j, s), [])
            ):
                seen.setdefault(j, (s, n - 1))
        before.update(changes)
    return hits


def bodies(d, key):
    src = d / "sat32" / key
    raw = read(src / "final.json")
    for q, v in raw["answers"].items():
        if q != "initial" and v == "reach":
            text = (src / "result.log").read_text()
            yield (
                "sat32/" + q,
                frames(
                    text.split("BEGIN_" + q + "_V16")[1].split("END_" + q + "_V16")[0]
                ),
            )
    for p in ["pre-cohort", "ranks", "direct"]:
        src = d / p / key
        if not (src / "record.json").exists():
            continue
        for i, r in enumerate(read(src / "record.json")["attempts"]):
            for q, v in r["depths"].items():
                if v is not None:
                    text = (src / str(i) / "result.log").read_text()
                    yield (
                        f"{p}/{i}/{q}",
                        frames(
                            text.split("FROM_" + q + "_18")[1].split("TO_" + q + "_18")[
                                0
                            ]
                        ),
                    )
    for p in ["core-proof", "big-clean"]:
        src = d / p / key
        if not (src / "record.json").exists():
            continue
        for r in read(src / "record.json")["trials"]:
            if r.get("replay", {}).get("accepted"):
                path = src / str(r["rank"]) / r["goal"] / "trace.xml"
                yield p + "/" + r["goal"], xml(path)


def report(d, index):
    rows = {}
    for key, answers in index.items():
        m = read(d / "cohort" / key / "model.smv.map.json")
        evidence = []
        for source, stream in bodies(d, key):
            for event in scan(m, stream):
                batch = source.split("/")[0]
                require(
                    any(batch in x["sources"] for x in answers.values()),
                    "no adopted result " + key + source,
                )
                require(
                    answers["receipt"]["answer"] != "unreachable", "receipt conflict"
                )
                if event["choice"] != "missing":
                    probe = {"read": "choice", "decline": "decline"}[event["choice"]]
                    require(
                        answers[probe]["answer"] != "unreachable", "access conflict"
                    )
                evidence.append({**event, "source": source})
        rows[key] = evidence
    return rows


def summarize(index, rows):
    out = {}
    for mode in ("free", "off"):
        tally = Counter()
        for key, items in rows.items():
            if not key.startswith(mode + "/"):
                continue
            v = index[key]
            tally["total"] += 1
            tally[
                "executed"
                if items
                else "no_receipt"
                if v["receipt"]["answer"] == "unreachable"
                else "unknown"
            ] += 1
            if any(e["success"] for e in items):
                tally["observed_success"] += 1
            for obs in ("read", "decline", "missing"):
                if any(e["choice"] == obs for e in items):
                    tally[obs] += 1
            shape = {e["shape"] for e in items}
            for group in shape:
                tally[group] += 1
            if len(shape) > 1:
                tally["both_shapes"] += 1
            if items and all(e["choice"] == "missing" for e in items):
                absent = all(
                    v[probe]["answer"] == "unreachable"
                    for probe in ("choice", "decline")
                    if probe in v
                )
                tally["only_missing_proven" if absent else "only_missing_sampled"] += 1
        out[mode] = tally
    return out


def main(a):
    index = read(a.verified / "availability.json")
    require(len(index) == 184, "denominator")
    a.output.mkdir()
    data = report(a.root, index)
    write(a.output / "events.json", data)
    table = summarize(index, data)
    print(table)
    write(a.output / "summary.json", table)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for f in ("root", "verified", "output"):
        p.add_argument(f, type=Path)
    main(p.parse_args())
