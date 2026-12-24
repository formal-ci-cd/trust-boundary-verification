"""Check pre-registered YAML pairs; derive probe identities from the input before looking at answers."""

import re
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v310"), str(V / "v301")]
from check301 import SYMBOLS, dump, measure, need, read, sha
from check310 import LOCK, check
from panel310 import data, encode, registry


def slots(raw):
    # Specific to the declared grammar of this panel. No location depends on predicted reachability.
    jobs = re.split(r"(?m)^  ([a-z]+):\n", raw.decode().split("\njobs:\n", 1)[1])[1:]
    pairs = {}
    for key, body in zip(jobs[::2], jobs[1::2], strict=True):
        [name] = re.findall(r"(?m)^          name: ([a-z]+)$", body)
        need(key not in pairs, key)
        pairs[key] = name
    need(pairs, "jobs")
    return pairs


def candidates(files):
    a, b = (slots(files[f + ".yml"]) for f in ("source", "reader"))
    return {(i, j): v for i, v in a.items() for j, w in b.items() if v == w}


def probes(routes, m, smv):
    need(
        m["primary_property"] == "no_pr_artifact_boundary"
        and m["require_artifact_selection"]
        and m["disable_cancel_input"],
        "mode",
    )
    objects = {v["id"]: v for v in m["objects"]}
    jobs = m["ir"]["jobs"]
    observed = {}
    for rec in m["object_receipts"]:
        obj = objects[rec["object"]]
        a, b = jobs[obj["job"]], jobs[rec["job"]]
        key = (a["id"], b["id"])
        need(
            (a["run"], obj["step"], b["run"], rec["step"]) == (0, 1, 1, 0)
            and not obj["cache"]
            and key not in observed
            and routes.get(key) == obj["name"],
            "binding",
        )
        observed[key] = rec["received"]
    need(
        observed.keys() == routes.keys() and len(set(observed.values())) == len(routes),
        "missing or duplicate receipts",
    )
    props = {s: m["properties"]["no_" + s] for s in SYMBOLS}
    props.update({i + "-" + j: "AG !" + observed[i, j] for i, j in sorted(routes)})
    core, sep, tail = smv.partition(b"CTLSPEC NAME ")
    need(
        sep and all(line.startswith(sep) for line in (sep + tail).splitlines()),
        "queries",
    )
    return core + b"CTLSPEC FALSE;\n" + b"".join(
        f"CTLSPEC {p};\n".encode() for p in props.values()
    ), props


def one(d, b, audit, triple):
    k, f, r = triple
    opts = candidates(f)
    return measure(k, {"hashes": r["hashes"]}, d, b, audit, f, partial(probes, opts))


def score(split, rows):
    ref = registry(split)
    pin, n = LOCK[split]
    need(
        sha(encode(ref)) == pin
        and sorted(r[0] for r in rows) == sorted(ref)
        and len(rows) == n,
        "inputs",
    )
    sites = {k: sorted(candidates(f)) for k, f, _ in data(split)}
    diff = Counter()
    unknown = []
    bad = []
    totals = Counter()
    for k, bits, *_ in rows:
        if bits is None:
            unknown.append(k)
            continue
        need(len(bits) == 5 + len(sites[k]) and not set(bits) - set("01"), k)
        observed = [x == "1" for x in bits[:5]]
        edges = {v for v, x in zip(sites[k], bits[5:], strict=True) if x == "1"}
        totals.update(
            answers=len(bits),
            routes=len(sites[k]),
            delivered=len(edges),
            positive=observed[-1],
            evaluated=1,
        )
        for group, record in [("main", ref[k])] + (
            [("preserve", ref[k]["allow_preserve"])] if split == "sensitivity" else []
        ):
            expected = record["expected"]
            difference = set(map(tuple, record["routes"])) ^ edges
            questions = sum(a != b for a, b in zip(observed, expected, strict=True))
            if difference or questions:
                bad.append([k, group])
                diff[group + "_settings"] += 1
                diff[group + "_routes"] += len(difference)
                diff[group + "_stages"] += questions
            diff[group + "_upper"] += observed[-1] and not expected[-1]
            diff[group + "_lower"] += expected[-1] and not observed[-1]
    return {
        "count": dict(totals),
        "differences": dict(diff),
        "cases": bad,
        "unknown": unknown,
    }


def execute(d, b, split, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    if not audit:
        d.mkdir()

    def stamp():
        return [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))]

    version = stamp()
    with ThreadPoolExecutor(8) as pool:
        rows = list(pool.map(partial(one, d, b, audit), data(split)))
    need(
        stamp() == version
        and {p.stem for p in d.glob("*.zip")} == set(registry(split)),
        "execution",
    )
    record = {
        "split": split,
        "tools": version,
        "pin": LOCK[split][0],
        "rows": rows,
        "score": score(split, rows),
    }
    path = d / "results.json"
    if not audit:
        dump(path, record)
    need(read(path.read_bytes()) == record, "record")
    report(record)


def report(rec):
    split = rec["split"]
    summary = score(split, rec["rows"])
    need(summary == rec["score"] and rec["pin"] == LOCK[split][0], "recount")
    print(
        split,
        summary["count"],
        summary["differences"],
        "unknown",
        len(summary["unknown"]),
        summary["cases"][:3],
    )


if __name__ == "__main__":
    check()
    if len(sys.argv) == 1:
        for split in LOCK:
            r = read(Path(__file__).with_name(split + ".json").read_bytes())
            need(r["split"] == split, "split")
            report(r)
    else:
        execute(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
