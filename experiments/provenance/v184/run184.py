"""Counterfactual controls on the closed two-sender and same-job models."""

import re
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from design184 import V, digest, dump, inputs, need, registry

sys.path.insert(0, str(V / "v165"))
from panel import model, read, run
from trace165 import decode, witness

PIN = "a61ffe34364131e2fad3c0b7e468d8aaae2f389100173172b64a6bf78ccedafe"


def probe(text, m, r):
    controls = []
    specs = {"p2": "pr_object_restored", "write": "pr_object_restored_contents_write"}
    ids = {}
    lock = r["lock"]
    scheduling = r["mode"] == "schedule"
    jobs = m["ir"]["jobs"]
    if scheduling:
        need(
            [x["id"] for x in jobs] == ["a", "b", "receive"]
            and "artifact_delete_" not in text,
            "no delete",
        )
        if lock in ("ab", "ba"):
            x, y = map("ab".index, lock)
            controls.append(f"(actor = {y + 1} & pc_j{y} = s1) -> pc_j{x} = done")
        if lock == "ready":
            controls.extend(
                [
                    "actor = 2 -> (pc_j0 in {s1, done, failed})",
                    "(actor = 1 & pc_j0 = s1) -> (pc_j1 in {s1, done, failed})",
                ]
            )
        specs["ready"] = "(pc_j0 = s1 & pc_j1 = s1 & pc_j2 = waiting)"
        specs["later"] = (
            "(((pc_j0 = done & pc_j1 = s1) | (pc_j1 = done & pc_j0 = s1)) & pc_j2 = waiting)"
        )
    else:
        need("  artifact_delete_j0_s3 : boolean;" in text, "delete")
        controls.append("artifact_delete_j0_s3 = " + str(bool(lock)).upper())
        specs["ready"] = "(pc_j0 = s2 & pc_j1 = waiting)"
        specs["later"] = "((pc_j0 = done | pc_j0 = failed) & pc_j1 = waiting)"
    for o in m["objects"]:
        name = jobs[o["job"]]["id"] if scheduling else {1: "a", 3: "b"}[o["step"]]
        [recv] = [x for x in m["object_receipts"] if x["object"] == o["id"]]
        need(
            recv["job"] == len(jobs) - 1 and recv["step"] == 0 and name not in ids, name
        )
        specs[name] = m["run_pair"]["object_restorations"][recv["received"]]
        ids[name] = o["id"]
    need(len(ids) == 2 and specs["a"] != specs["b"], "generation")
    specs["both"] = f"({specs['a']} & {specs['b']})"
    core = model(text, {"no_cancel": True}, specs)
    ctl = core + "".join("TRANS " + x + "\n" for x in controls)
    for point in ["ready", "later"]:
        ctl += f"CTLSPEC AG !(req165_{point} & (EF req165_a) & (EF req165_b));\n"
    return ctl, ids, specs


def check(body, ids, specs, m, r):
    need(
        "No deadlock state exists" in body
        and not re.search(r"\b(error|undefined|aborting|fatal)\b", body, re.IGNORECASE),
        "solver",
    )
    sections = re.split(r"(?m)^-- specification ", body)[1:]
    names = {"AG !req165_" + n: n for n in ["initial", *specs]}
    for n, p in [("branch", "ready"), ("late", "later")]:
        names[f"AG !((req165_{p} & EF req165_a) & EF req165_b)"] = n
    need(len(sections) == len(names), "count")
    answers = {}
    paths = {}
    for part in sections:
        expr, _, block = part.partition("\n")
        tag, val = expr.rsplit(" is ", 1)
        key = names.pop(tag.strip())
        need(val in ["false", "true"], key)
        answers[key] = val == "false"
        if key not in ["a", "b"] or val == "true":
            continue
        [hit] = witness(block, m, key)
        need(hit[1] == ids[key], "generation")
        states, actions = decode(block)
        if r["mode"] == "schedule":
            order = [
                (j, t)
                for t, x in enumerate(actions)
                for j in (0, 1)
                if x["actor"] == str(j + 1) and states[t]["pc_j" + str(j)] == "s1"
            ]
            need(len(order) == 2 and "ab"[order[0][0]] == key, "winner")
            if r["lock"] == "ready":
                point = states[order[0][1]]
                need(point["req165_ready"] == "TRUE", "first")
                values = {
                    n: point[n]
                    for n, x in m["variables"].items()
                    if x["kind"] in ["VAR", "FROZENVAR"]
                }
                paths[key] = values
    need(not names and answers.pop("initial"), "initial domain")
    return answers, paths


def trial(b, d, r, audit):
    blobs = inputs(r["mode"], r["args"])
    if not audit:
        d.mkdir()
        for name, data in blobs.items():
            (d / name).write_bytes(data)
        dump(
            d / "build.json",
            run(
                [
                    b,
                    "compile",
                    "source.yml",
                    "reader.yml",
                    "--scenario",
                    "settings.json",
                    "--trace-run-pair",
                    "0:1",
                    "--trace-pr-placement",
                    "objects",
                    "--output",
                    "pair.smv",
                ],
                d,
                "build",
            ),
        )
    need(all(digest((d / n).read_bytes()) == v for n, v in r["files"].items()), "file")
    need(read((d / "build.json").read_bytes())["code"] == 0, "compile")
    m = read((d / "pair.smv.map.json").read_bytes())
    text, ids, specs = probe((d / "pair.smv").read_text(), m, r)
    if not audit:
        (d / "test.smv").write_text(text)
        dump(d / "ctl.json", run(["NuSMV", "-ctt", "-dynamic", "test.smv"], d, "ctl"))
    need(
        (d / "test.smv").read_text() == text
        and read((d / "ctl.json").read_bytes())["code"] == 0,
        "run",
    )
    body = (d / "ctl.log").read_text()
    a, p = check(body, ids, specs, m, r)
    return {
        "answers": a,
        "matching": p["a"] == p["b"] if len(p) == 2 else None,
        "sha": digest(text.encode()),
        "log": digest(body.encode()),
    }


def main(d, b, audit):
    blob = (d / "plan.json").read_bytes()
    need(digest(blob) == PIN and read(blob) == registry(), "pin")
    cases = read(blob)
    root = d / "runs"
    if not audit:
        root.mkdir()

    def worker(k):
        try:
            return trial(b, root / k, cases[k], audit)
        except (KeyError, ValueError) as exc:
            return {"unknown": str(exc)}

    with ThreadPoolExecutor(4) as pool:
        rows = dict(zip(cases, pool.map(worker, cases), strict=True))
    missing = {}
    diffs = []
    groups = {}
    for k, r in rows.items():
        if "unknown" in r:
            missing[k] = r["unknown"]
            continue
        a = r["answers"]
        c = groups.setdefault(str(cases[k]["lock"]), Counter())
        c["n"] += 1
        for n in a:
            c[n] += a[n]
        c["separate"] += a["a"] and a["b"]
        c["same_state"] += r["matching"] is True
        if a != cases[k]["expected"]:
            diffs.append(k)
    result = {"pin": PIN, "groups": groups, "mismatch": diffs, "unknown": missing}
    for name, x in [("results", result), ("rows", rows)]:
        p = d / (name + ".json")
        if not audit:
            dump(p, x)
        need(read(p.read_bytes()) == x, "recount")
    print(Counter(missing.values()), diffs, groups)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]).resolve(), "--audit" in sys.argv)
