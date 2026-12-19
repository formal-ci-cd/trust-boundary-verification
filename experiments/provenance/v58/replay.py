"""Audit positive traces of the two synthetic grids using independent delta expansion."""

import argparse
import collections
import hashlib
import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def read(p):
    return json.loads(p.read_bytes())


def write(p, v):
    with p.open("x") as f:
        json.dump(v, f, indent=2, sort_keys=True)
        f.write("\n")


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def require(test, msg):
    if not test:
        raise ValueError(msg)


def steps(log):
    [body] = re.findall(
        r"^-- specification AG !l2_target +is false\s*(.*?)(?=^-- (?:specification|invariant) |\Z)",
        log,
        re.M | re.S,
    )
    fields = re.split(r"^\s*(-> (?:State|Input): \d+\.\d+ <-)\s*$", body, flags=re.M)
    sequence = []
    old, inputs = {}, {}
    for label, block in zip(fields[1::2], fields[2::2], strict=True):
        delta = dict(re.findall(r"^\s*(\S+) = (.+)$", block, re.M))
        if "State:" in label:
            old = {**old, **delta}
            sequence.append(dict(values=old, changes=delta, label=label, inputs={}))
        else:
            inputs = {**inputs, **delta}
            sequence[-1]["inputs"] = inputs
    return sequence


def first(seq, name):
    return next(i for i, x in enumerate(seq) if x["values"].get(name) == "TRUE")


def causal(seq, m):
    [obj] = m["objects"]
    [member] = m["members"]
    [rec] = m["member_receipts"]
    target = m["l2_target"]
    [use] = [u for u in m["use_sites"] if u["symbol"] == target["site"]]
    producer, consumer = obj["job"], use["job"]
    require(
        m["ir"]["jobs"][producer]["id"] == "produce"
        and m["ir"]["jobs"][consumer]["id"] == "consume",
        "jobs",
    )
    require(
        obj["id"] == rec["object"] == member["object"] == "object_0"
        and rec["relative_path"] == member["relative_path"],
        "identity",
    )
    require(rec["job"] == consumer and rec["step"] == 0 and obj["step"] == 1, "indices")
    save, get, hit = map(
        lambda n: first(seq, n), [obj["id"], rec["received"], "l2_target"]
    )
    require(0 < save < get < hit == len(seq) - 1, "order")
    for i, j, s in [
        (save, producer, 1),
        (get, consumer, 0),
        (hit, consumer, use["step"]),
    ]:
        prev = seq[i - 1]
        require(
            prev["inputs"]["actor"] == str(j + 1)
            and prev["values"][f"pc_j{j}"] == f"s{s}",
            "actor and pc",
        )
    a, b, c = [seq[i]["values"] for i in (save, get, hit)]
    require(a[member["presence"]] == a[member["origin"]] == "TRUE", "origin")
    require(b[rec["untrusted"]] == "TRUE", "received origin")

    def tag(path):
        return "lineage_file_j" + str(consumer) + "_v" + path.encode().hex() + "_shared"

    require(b[tag(rec["destination"])] == "TRUE", "restore")
    require(seq[hit - 1]["values"][tag(use["file"])] == "TRUE", "input tag")
    if use["step"] == 3:
        require(
            get < first(seq, "received_opaque_member_read") < hit
            and use["file"] == "/workspace/answer.txt",
            "opaque",
        )
    else:
        require(use["step"] == 2 and use["file"] == rec["destination"], "direct")
    proof = [
        m["lineage"]["reads"][use["symbol"]],
        use["symbol"],
        use["scoped_write"]["contents"],
        m["lineage"]["rights"][str(consumer)]["contents"],
        rec["untrusted"],
    ]
    require(
        all(c[s] == "TRUE" for s in proof) and first(seq, use["symbol"]) == hit,
        "use and write",
    )
    kind = rec.get("cache_kind_condition")
    if kind:
        require(all(s["values"][kind] == "TRUE" for s in seq), "kind")
    return dict(
        save=save + 1,
        receipt=get + 1,
        read=hit + 1,
        terminal=c["pc_j" + str(consumer)],
        medium="cache" if obj["cache"] else "artifact",
        access="opaque" if use["step"] == 3 else "direct",
        assumed=bool(kind),
    )


def audit_trace(d, m):
    log = (d / "solver.log").read_text()
    seq = steps(log)
    answer = read(d / "answer.json")
    [w] = [x for x in answer["witnesses"] if x["property"] == "AG !l2_target"]
    for x, y in zip(seq, w["states"], strict=True):
        require(all(y[k] == v for k, v in x.items()), "trace decoding")
    state = w["states"][-1]
    hits = [
        s["symbol"] for s in state["use_sites"] if s["symbol"] == m["l2_target"]["site"]
    ]
    kind = m["l2_target"]["receipt"].get("cache_kind_condition")
    present = (
        not kind
        or w["observed_model_assumptions"].get("object_0.cache_regular_file") == "true"
    )
    return causal(seq, m), len(hits), present


def one(a, h):
    src = a.src / a.keys[h][0]
    old = a.src / "ctl" / h
    require(
        sha(src / "model.smv") == h
        and sha(old / "solver.log") == a.rows[h]["log"]
        and sha(old / "answer.json") == a.rows[h]["data"],
        "integrity",
    )
    m = read(src / "model.smv.map.json")
    left, n, ok = audit_trace(old, m)
    d = a.dest / h
    if not a.audit:
        d.mkdir()
        with (d / "answer.json").open("xb") as data, (d / "stderr").open("xb") as err:
            r = subprocess.run(
                [
                    a.binary,
                    "verify",
                    (src / "model.smv").resolve(),
                    "--dynamic-reordering",
                    "--timeout",
                    "180",
                    "--log",
                    "solver.log",
                ],
                cwd=d,
                stdout=data,
                stderr=err,
                timeout=215,
            )
        write(d / "exit.json", r.returncode)
    answer = read(d / "answer.json")
    require(
        read(d / "exit.json") == 0
        and answer["status"].startswith("completed-")
        and answer["initial_states_nonempty"] is True,
        "verified",
    )

    def table(p):
        return sorted((v["expression"], v["value"]) for v in p["properties"])

    require(table(answer) == table(read(old / "answer.json")), "property set")
    right, count, complete = audit_trace(d, m)
    require(count == 1 and complete, "detail")
    return dict(
        old=left,
        new=right,
        duplicate=n > 1,
        missing=not ok,
        after_duplicate=count > 1,
        after_missing=not complete,
        log=sha(d / "solver.log"),
        data=sha(d / "answer.json"),
    )


def main(a):
    a.rows = read(a.src / "ctl/ledger.json")
    a.keys = read(a.src / "ctl/membership.json")
    pos = [h for h, r in a.rows.items() if r["primary"] == "reach"]
    require(len(pos) == 52 and len(a.rows) == 4352, "set")
    if not a.audit:
        a.dest.mkdir()
    with ThreadPoolExecutor(6) as pool:
        records = dict(zip(pos, pool.map(lambda h: one(a, h), pos), strict=True))
    diag = collections.Counter()
    example = collections.Counter()
    for h in a.rows:
        m = read(a.src / a.keys[h][0] / "model.smv.map.json")
        codes = {i["code"] for i in m["ir"]["diagnostics"]}
        require(codes, "coverage")
        diag.update(codes)
        if h in records:
            example.update(codes)
    result = dict(
        binary=sha(a.binary),
        count=len(records),
        before_duplicate=sum(r["duplicate"] for r in records.values()),
        before_missing=sum(r["missing"] for r in records.values()),
        after_duplicate=sum(r["after_duplicate"] for r in records.values()),
        after_missing=sum(r["after_missing"] for r in records.values()),
        assumptions=sum(r["new"]["assumed"] for r in records.values()),
        terminal=collections.Counter(r["new"]["terminal"] for r in records.values()),
        routes=collections.Counter(
            r["new"]["medium"] + "/" + r["new"]["access"] for r in records.values()
        ),
        shape=collections.Counter(str(r["new"]["read"]) for r in records.values()),
        all_diagnostics=diag,
        positive_diagnostics=example,
    )
    for name, obj in [("audit", records), ("summary", result)]:
        p = a.dest / (name + ".json")
        if not a.audit:
            write(p, obj)
        require(read(p) == obj, "audit")
    print(result)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for n in ("binary", "src", "dest"):
        p.add_argument(n, type=Path)
    p.add_argument("--audit", action="store_true")
    a = p.parse_args()
    a.binary = a.binary.resolve()
    main(a)
