"""Reconstruct answers from raw logs and score them only after checking evidence."""

import json
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path

from panel import V, commands, dump, inputs, load_index, model, need, query, read, sha
from trace165 import witness


def answer_logs(text, bdd, spec):
    for log in [text, bdd]:
        need(
            not re.search(
                r"\b(?:error|aborting|fatal|undefined|unknown command)\b",
                log,
                re.IGNORECASE,
            ),
            "diagnostic",
        )
    need("No deadlock state exists" in text, "totality")
    names = ["initial", *spec]
    sections = re.split(r"(?m)^-- specification ", text)[1:]
    need(len(sections) == len(names), "ctl count")
    values = {}
    blocks = {}
    for section in sections:
        header, _, body = section.partition("\n")
        hit = re.fullmatch(r"AG !req165_(\w+)\s+is (true|false)\s*", header)
        need(hit and hit[1] in names and hit[1] not in values, "ctl identity")
        values[hit[1]] = hit[2] == "false"
        blocks[hit[1]] = body
    lines = [x.strip().removeprefix("NuSMV > ").strip() for x in bdd.splitlines()]
    tokens = [
        " ".join(x.split())
        for x in lines
        if x.startswith(("START_", "-- invariant ", "DONE165"))
    ]
    need(len(tokens) == 2 * len(names) + 1 and tokens[-1] == "DONE165", "bdd count")
    for i, name in enumerate(names):
        need(tokens[2 * i] == "START_" + name, "bdd order")
        need(
            tokens[2 * i + 1]
            == "-- invariant !req165_"
            + name
            + " is "
            + ("false" if values[name] else "true"),
            "bdd disagreement or invalid answer",
        )
    need(values.pop("initial"), "empty initial")
    return values, blocks


def inspect(z, files, r):
    need(z.testzip() is None and len(set(z.namelist())) == len(z.namelist()), "archive")
    for n, f in files.items():
        need(z.read(n) == f, n)
    run = read(z.read("runs.json"))
    if run["build"]["code"] != 0:
        return {"unknown": "build"}
    if any(run[x]["code"] != 0 for x in ("ctl", "bdd")):
        return {"unknown": "solver"}
    m = read(z.read("pair.smv.map.json"))
    spec = query(m, r)
    need(
        z.read("query.smv").decode() == model(z.read("pair.smv").decode(), r, spec),
        "probe",
    )
    need(z.read("commands") == commands(spec), "commands")
    a, blocks = answer_logs(
        z.read("ctl.log").decode(), z.read("bdd.log").decode(), spec
    )
    result = {
        "answers": a,
        "traces": {},
        "diagnostics": sorted({x["code"] for x in m["ir"]["diagnostics"]}),
    }
    if r["question"] == "external_pr":
        for n, yes in a.items():
            if yes and (n in ("p2", "write") or n.startswith("path_")):
                result["traces"][n] = witness(blocks[n], m, n)
        need(
            a["p2"] == any(v for k, v in a.items() if k.startswith("path_")),
            "history union",
        )
        need(not a["write"] or a["p2"], "no p2")
    return result


def project(a, family):
    if family == "cache":
        return a
    out = {key: a[key] for key in ("p2", "write")}
    paths = {n[5:]: v for n, v in a.items() if n.startswith("path_")}
    if family == "two_writers":
        out.update({k: paths["receive_" + k] for k in "ab"})
    if family == "two_readers":
        out.update({t: paths[t + "_send"] for t in ("report", "review")})
    if family == "three_writers":
        out["routes"] = sorted(t for t, v in paths.items() if v)
    return out


def score(src, d, save):
    idx = load_index(src)
    lines = (d / "archive.jsonl").read_bytes().splitlines()
    archive = dict(map(read, lines))
    need(
        len(lines) == len(archive) == 1000
        and archive.keys() == idx.keys() == {p.stem for p in d.glob("*.zip")},
        "registry",
    )
    rows = {}
    for k, h in archive.items():
        path = d / (k + ".zip")
        need(sha(path.read_bytes()) == h, k)
        with zipfile.ZipFile(path) as z:
            try:
                rows[k] = inspect(z, inputs(src, k, idx[k]), idx[k])
            except (KeyError, ValueError) as err:
                rows[k] = {"unknown": "evidence: " + str(err)}
    labels = read((src / "author.json").read_bytes())
    pin = read((V / "v163/summary.json").read_bytes())
    need(
        sha(json.dumps(labels, sort_keys=True, separators=(",", ":")).encode())
        == pin["expectations"]
        and labels.keys() == idx.keys(),
        "labels",
    )
    groups = {}
    unknown = Counter()
    mismatch = []
    for k, r in rows.items():
        f = idx[k]["family"]
        c = groups.setdefault("controls" if idx[k]["control"] else f, Counter())
        c["n"] += 1
        if "unknown" in r:
            c["unknown"] += 1
            unknown[r["unknown"]] += 1
            continue
        actual = project(r["answers"], f)
        expected = labels[k]["label"]
        if actual != expected:
            mismatch.append(k)
            c["mismatch"] += 1
        c["paired_answers"] += 1 + len(r["answers"])
        c["traces"] += len(r["traces"])
        for n, v in actual.items():
            if type(v) is bool:
                c[n] += v
                c["expected_" + n] += expected[n]
    result = {
        "meta": read((d / "meta.json").read_bytes()),
        "groups": groups,
        "unknown": unknown,
        "mismatch": mismatch,
    }
    print(result)
    for p, value in ((d / "audited.json", rows), (d / "summary.json", result)):
        if save:
            dump(p, value)
        else:
            need(read(p.read_bytes()) == value, p)


if __name__ == "__main__":
    score(Path(sys.argv[1]), Path(sys.argv[2]), "--publish" in sys.argv)
