"""Evaluate the frozen plan. No generated workflow or payload is executed."""

import argparse, sys, shutil, json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from design import store, sha

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v18"))
import named, assess, recipes

PIN = "082030cc43e601af2dc1e85f8a6a93e0157db19a97de96e508423aa64819e7cb"
FOLLOW = "cfa7fdcce26cf916aa115f5083cb2a85bc94a836836bfe13aff2dc53a0459e72"
SOLVER = "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f"


def require(v, msg):
    if not v:
        raise ValueError(msg)


def read(p):
    return json.loads(p.read_bytes())


def trial(a, key):
    spec = a.plan[key]
    c = spec["spec"]
    d = a.out / key
    src = a.src / (key + ".yml")
    if not a.audit:
        d.mkdir()
        shutil.copyfile(src, d / "input.yml")
    require(sha(d / "input.yml") == sha(src) == spec["sha"], "input mismatch")
    flags = [
        "compile",
        "input.yml",
        "--operation-outcome",
        "true",
        "--assume-upload-input",
        "--trace-write-scope",
        "contents",
        "--opaque-flow",
        "per-output",
        "--run",
        "run0",
        "--fork",
        "false",
    ]
    if not c["allow"]:
        flags += ["--no-opaque-reads"]
    if spec["symbolic"]:
        flags += ["--path-model", "external" if c["source"] == "action" else "producer"]

    def build(label, extra):
        args = flags + ["--output", label + ".smv", *extra]
        log = d / (label + ".log")
        if not a.audit:
            r = named.run_process([a.binary, *args], d, log, None, 90)
            store(d / (label + ".json"), dict(args=args, proc=r))
        rec = read(d / (label + ".json"))
        require(rec["args"] == args and sha(log) == rec["proc"]["log"], "compile audit")
        if rec["proc"]["exit"] or rec["proc"]["timeout"]:
            return None
        return read(d / (label + ".smv.map.json"))

    m = build("coverage", ["--trace-object-receipts", "--trace-member-receipts"])
    if m is None:
        return dict(status="compile-error")
    jobs = m["ir"]["jobs"]
    require(sorted(j["id"] for j in jobs) == ["consume", "produce"], "job identities")
    p = next(i for i, j in enumerate(jobs) if j["id"] == "produce")
    b = 1 - p
    s = 2 + int(c["indirect"])
    produce = jobs[p]["steps"][1]
    consume = jobs[b]["steps"][0]
    medium = ["Cache", "Cache"] if c["cache"] else ["Upload", "Download"]
    structure = [
        produce["operations"][0]["kind"],
        consume["operations"][0]["kind"],
    ] == medium
    if not structure or len(m["objects"]) != 1:
        return dict(status="operations-missing")
    obj = m["objects"][0]
    require(
        obj["id"] == "object_0"
        and obj["job"] == p
        and obj["step"] == 1
        and obj["cache"] == c["cache"],
        "source",
    )
    require(
        jobs[b]["needs"] == ["produce"]
        and len(jobs[b]["steps"]) == s + 1 + int(a.follow),
        "consumer",
    )
    # Structural checks concern identity, never reachability. The static variant must not
    # acquire invented labels, and the dynamic one must refer back to the producer.
    tokens = [t for t in produce.get("path_inputs", []) if t["kind"] == "Symbolic"]
    require(bool(tokens) == spec["symbolic"], "token mode")
    if tokens:
        require(
            all(
                t["step"] == 0
                and t["owner"] == p
                and t["origin"] == "output"
                and t["external"] == (c["source"] == "action")
                for t in tokens
            ),
            "origin",
        )
        if not c["cache"]:
            refs = consume.get("path_inputs", [])
            if c["relation"] == "fixed":
                require(not refs, "literal selector")
            else:
                label = "y" if c["relation"] == "independent" else "x"
                require(
                    len(refs) == 1
                    and refs[0]["key"] == label
                    and any(t == refs[0] for t in tokens),
                    "consumer reference",
                )
    selected = [
        r
        for r in m.get("member_receipts", [])
        if r["relative_path"] == "item.txt"
        and r["job"] == b
        and r["step"] == 0
        and r["object"] == "object_0"
    ]
    require(len(selected) <= 1, "multiple target members")
    label = "coverage"
    terms = {"initial": "TRUE", "saved": "object_0", "transfer": "transfer"}
    if selected:
        tag = build(
            "target",
            [
                "--trace-lineage",
                "object_0:item.txt",
                "--lineage-receipt",
                f"{b}:0",
                "--l2-site",
                f"{b}:{s}",
            ],
        )
        if tag is None:
            return dict(status="target-error")
        label = "target"
        [receipt] = [
            r
            for r in tag["member_receipts"]
            if r["relative_path"] == "item.txt"
            and r["job"] == b
            and r["step"] == 0
            and r["object"] == "object_0"
        ]
        [rd] = [
            r
            for r in tag["received_reads"]["explicit"]
            if r["site"] == tag["l2_target"]["site"]
        ]
        [site] = [u for u in tag["use_sites"] if u["symbol"] == rd["site"]]
        require(
            site["job"] == b
            and site["step"] == s
            and receipt["destination"] == selected[0]["destination"],
            "binding changed",
        )
        require(
            tag["primary_property"] == "no_l2_target"
            and tag["properties"]["no_l2_target"] == "AG !l2_target"
            and tag["lineage"]["require_untrusted"]
            and not tag["l2_target"]["initial_inventory"]
            and tag["l2_target"]["opaque_reads_allowed"] == c["allow"],
            "primary",
        )
        require(tag["l2_target"]["scope"] == "contents", "wrong scope")
        terms.update(
            received=receipt["received"],
            dirty=receipt["untrusted"],
            l1=receipt["scoped_write"]["contents"],
            used=rd["member_read"],
            l2="l2_target",
            failed_use=f"(l2_target & pc_j{b} = failed)",
            normal_use=f"(l2_target & pc_j{b} = done)",
        )
        terms["broken_chain"] = (
            f"(l2_target & (!{receipt['untrusted']} | !{rd['member_read']} | !{receipt['scoped_write']['contents']}))"
        )
    if a.follow:
        terms["tail_executed"] = (
            f"(outcome_j{b}_s{s + 1} = v73756363657373 | outcome_j{b}_s{s + 1} = v6661696c757265)"
        )
    if tokens:
        terms["without_binding"] = "(object_0 & !path_ready_j" + str(p) + "_s1)"
    model = d / (label + ".smv")
    result = dict(
        status=label,
        model=sha(model),
        mapping=sha(d / (label + ".smv.map.json")),
        index=sha(d / "coverage.smv.map.json"),
    )
    for method in ["sat", "backward"]:
        t = d / method
        if not a.audit:
            t.mkdir()
            store(t / "row.json", named.check(t, model, terms, method, 32, 90, True))
        recipes.parse(
            (t / "commands").read_text(),
            terms.keys(),
            32 if method == "sat" else 0,
            True,
        )
        reply = assess.verify_direct(t, model, terms, True)
        row = read(t / "row.json")
        require(reply.keys() == terms.keys(), "missing answer")
        result[method] = reply
        if row["exit"] or row["timeout"] or reply["initial"] != "reach":
            result["status"] = "unknown"
    return result


def main(a):
    require(
        sha(a.src / "plan.json") == (FOLLOW if a.follow else PIN)
        and sha(Path(shutil.which("NuSMV"))) == SOLVER,
        "pin",
    )
    a.binary = a.binary.resolve()
    a.plan = read(a.src / "plan.json")
    if a.pilot:
        a.plan = {
            k: r
            for k, r in a.plan.items()
            if r["x"] == "blue"
            and r["spec"]["event"] == "pr"
            and r["spec"]["right"] == "contents"
            and not r["spec"]["fail"]
            and not r["spec"]["overwrite"]
        }
    if not a.audit:
        a.out.mkdir()
    unique = {}
    owners = {}
    for k, r in sorted(a.plan.items()):
        identity = (r["sha"], r["spec"]["allow"], r["symbolic"])
        owners[k] = unique.setdefault(identity, k)
        require(sha(a.src / (k + ".yml")) == r["sha"], "variant source")
    keys = list(unique.values())
    rows = {}
    with ThreadPoolExecutor(a.workers) as pool:
        for k, row in zip(keys, pool.map(lambda k: trial(a, k), keys), strict=True):
            rows[k] = row
            if len(rows) % 100 == 0:
                print(len(rows), flush=True)
    result = dict(
        plan=FOLLOW if a.follow else PIN,
        binary=sha(a.binary),
        solver=SOLVER,
        owners=owners,
        rows=rows,
    )
    if not a.audit:
        store(a.out / "results.json", result)
    require(result == read(a.out / "results.json"), "audit")
    print(
        len(a.plan), len(rows), Counter(r["status"] for r in rows.values()), flush=True
    )
    print("differences", sum(r.get("sat") != r.get("backward") for r in rows.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ("binary", "src", "out"):
        p.add_argument(name, type=Path)
    p.add_argument("--pilot", action="store_true")
    p.add_argument("--follow", action="store_true")
    p.add_argument("--audit", action="store_true")
    p.add_argument("--workers", type=int, default=10)
    main(p.parse_args())
