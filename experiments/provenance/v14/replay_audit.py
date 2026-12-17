"""Verify XML prefixes, solver transcripts and identities without relying on JSON verdicts."""

import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from resolve import V9, V11, V12, check, data, read, sha


def files(d):
    pins = {}
    for s in (d / "SHA256SUMS").read_text().splitlines():
        h, label = s.split("  ")
        check(
            re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", label)
            and label not in pins
            and sha(d / label) == h,
            "file manifest",
        )
        pins[label] = h
    ids = list(map(int, (d / "order").read_text().split()))
    check(
        len(set(ids)) == len(ids) > 0
        and set(pins) == {"order", *(f"{i}.{ext}" for i in ids for ext in ("xml", "smv", "in"))},
        "input coverage",
    )
    return ids


def xml_read(path, kind):
    tree = ET.parse(path)
    root = tree.getroot()
    check(root.tag == "counter-example" and not root.findtext("loops"), "cyclic")
    nodes = root.findall("node")
    check(len(nodes) >= 2, "empty")
    shape = {}
    pattern = re.compile(
        {"save": r"object_\d+", "object": r"object_receipt_\d+", "member": r"member_receipt_\d+"}[
            kind
        ]
    )
    hits = set()
    for pos, node in enumerate(nodes, 1):
        final = pos == len(nodes)
        check(
            [v.tag for v in node] == (["state"] if final else ["state", "input"]), "missing input"
        )
        for part in node:
            check(int(part.attrib["id"]) == pos + int(part.tag == "input"), "step")
            mapping = {v.attrib["variable"]: v.text for v in part}
            check(len(part) == len(mapping) and all(mapping.values()), "not unique or blank")
            check(shape.setdefault(part.tag, set(mapping)) == mapping.keys(), "variable drift")
            if part.tag == "state":
                if pos == 1:
                    hits = {k for k in mapping if pattern.fullmatch(k)}
                    check(hits, "missing latch")
                check(any(mapping[v] == "TRUE" for v in hits) == final, "wrong point")
    return len(nodes) - 1


def confirm(raw, code, depth):
    t = raw.decode().replace("NuSMV > ", "")
    check(
        code == 0
        and not re.search(
            "error|failed|aborting|undefined|incomplete|unknown command|not well typed|missing value",
            t,
            re.IGNORECASE,
        ),
        "diagnostic",
    )
    check(re.findall("^(BEGIN|COMPLETE) *$", t, re.MULTILINE) == ["BEGIN", "COMPLETE"], "cut off")
    body = t.split("BEGIN")[1].split("COMPLETE")[0]
    check(
        body.count("Trace is stored at 1 index") == 1
        and body.count("Trace 1 execution completed successfully.") == 1,
        "not completed",
    )
    check(
        re.findall(r"^(\d+) steps? performed\.", body, re.MULTILINE) == [str(depth)], "step total"
    )
    check(
        [int(x) for x in re.findall(r"^-- executing step (\d+) \.\.\. ok *$", body, re.MULTILINE)]
        == list(range(1, depth + 1)),
        "gap",
    )


def assess(out):
    table = {}
    for key, folder, kind in [
        ("dev", V9 / "original/dev", ""),
        ("confirm", V9 / "original/confirm", ""),
        ("more", V12 / "replay", "object"),
        ("changed", V12 / "delta-replay", "save"),
        ("members", V11 / "original", "member"),
    ]:
        ids = files(folder)
        expected = {}
        if kind == "":
            for n, v in enumerate(read(folder / "verified.json")):
                expected[n] = [v["kind"], v["model"], v["depth"], v["raw"]]
        elif key == "more":
            for n, v in enumerate(read(V12 / "answers.json")):
                if "verification" in v:
                    expected[n] = [kind, v["original"], v["depth"], v["verification"]]
        elif key == "changed":
            for n, v in enumerate(read(V12 / "delta.json")):
                if "replay" in v:
                    expected[n] = [kind, v["base"], v["depth"], v["replay"]]
        else:
            source = read(V11 / "main/index.json")
            for n, v in read(V11 / "extra.json").items():
                if "verification" in v:
                    expected[int(n)] = [
                        kind,
                        source[int(n)]["model"],
                        v["depth"],
                        v["verification"],
                    ]
        check(set(ids) == expected.keys(), "missing replay")
        stats = Counter()
        for i, raw, item in data(folder, ids):
            query, base, k, h = expected[i]
            check(sha(folder / f"{i}.smv") == base and item["raw"] == h, "identity")
            check(
                (folder / f"{i}.in").read_text().splitlines()
                == [
                    "read_model -i model.smv",
                    "go_bmc",
                    "echo BEGIN",
                    f"read_trace /input/{i}.xml",
                    "execute_traces -v -e sat",
                    "echo COMPLETE",
                    "quit",
                ],
                "not complete replay",
            )
            depth = xml_read(folder / f"{i}.xml", query)
            check(depth == k, "frame count")
            confirm(raw, item["exit"], depth)
            stats.update(accepted=1, transitions=depth)
        table[key] = dict(**stats, pins=sha(folder / "SHA256SUMS"), logs=sha(folder / "traces.tgz"))
        print(key, stats, flush=True)
    out.write_text(json.dumps(table, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    assess(Path(sys.argv[1]))
