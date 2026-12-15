"""Audit every denominator and the local traces. Export only aggregate research results."""

import gzip
import sys
from collections import Counter
from pathlib import Path

from batch_edge import summarize
from contrast import compare
from cohort_v3 import aggregate, digest, lines, load
from crosscheck import parse as read_sat
from deeper import classify
from edge import COMMAND, parse, sha
from levels import decode as answers
from levels import save
from relay import decode, queries
from structure_v2 import REQUEST, witness


def verify(ok, reason):
    if not ok:
        raise ValueError(reason)


def keyed(data, field):
    result = {r[field]: r for r in data}
    verify(len(result) == len(data) > 0, "duplicate or empty table")
    return result


def public(old, w):
    verify(
        digest(w / "calls/sources.json")
        == "60fe702a48629100af96b110bd27dedba2a03ce3fd8dfed4d39f9ef8bad4f7d8",
        "additional source changes",
    )
    verify(
        digest(w / "extra-calls/sources.json")
        == "8e2b5cd187cd10d80e59df63fc975990b4c9482cd161170a1f1335e6a4365325",
        "partial source changes",
    )
    raw = lines(w / "accepted/rows.jsonl")
    cohort = aggregate(raw)
    meta = load(w / "accepted/summary.json")
    verify(all(cohort[k] == meta[k] for k in cohort), "cohort count")
    verify(
        meta["request_sha"] == sha(REQUEST) and meta["compiler"] == digest(w / "release"), "binary"
    )
    previous = lines(old / "structure/rows.jsonl")
    compare_build = lines(w / "full2/rows.jsonl")
    controls = keyed(load(w / "call-only/records.json"), "id")
    verify(
        set(controls) == {r["id"] for r in raw if r.get("reason") == "external-workflow"},
        "external cohort",
    )
    for i, item in controls.items():
        output = (w / "call-only" / f"{i}.log").read_bytes()
        verify(
            item["status"] == "partial"
            and sha(output) == item["edge"]["log"]
            and parse(output.decode()) == item["edge"]["status"],
            "external call result",
        )
    for r, old_row, base in zip(raw, previous, compare_build, strict=True):
        verify(
            {k: v for k, v in r.items() if k != "log"}
            == {k: v for k, v in base.items() if k != "log"},
            "model drift",
        )
        if r.get("evidence") == "fresh":
            blob = gzip.decompress((w / "accepted" / f"{r['id']}.gz").read_bytes())
            verify(
                r["exit"] == 0 and sha(blob) == r["log"] and witness(blob.decode()) == r["witness"],
                "fresh witness",
            )
        if r.get("evidence") == "equal-hash":
            prior = old_row["extended"]
            verify(
                prior["log_sha"] == r["log"]
                and prior["sha"] == r["sha"]
                and prior["witness"] == r["witness"] == "one-step",
                "reused witness",
            )
    checks = lines(w / "edges/rows.jsonl")
    verify(
        {r["id"] for r in checks} == {r["id"] for r in raw if r["status"] == "converted"},
        "edge denominator",
    )
    for row in checks:
        verify(row["sha"] == raw[row["id"]]["sha"], "different SMV")
        verify(("original" in row) == (row["bytes"] <= 1024**2), "input size selection")
        for label in ["original", "slice"]:
            if label not in row:
                continue
            log = gzip.decompress((w / "edges" / f"{row['id']}.{label}.gz").read_bytes())
            task = row[label]
            verify(
                task["exit"] == 0
                and sha(log) == task["log"]
                and parse(log.decode()) == task["status"],
                "trace",
            )
    edge = summarize(checks)
    edge_meta = load(w / "edges/summary.json")
    verify(
        edge_meta["request"] == sha(COMMAND)
        and edge_meta["solver"] == meta["solver"]
        and all(edge_meta[k] == v for k, v in edge.items()),
        "edge mismatch",
    )
    follow = load(w / "longer/results.json")
    verify(
        set(follow) == {str(r["id"]) for r in checks if r["slice"]["status"] == "edge-only"},
        "depth selection",
    )
    for name, item in follow.items():
        data = gzip.decompress((w / "longer" / f"{name}.gz").read_bytes())
        verify(sha(data) == item["log"] and item["result"] == classify(data), "depth 8 trace")
    rest = load(w / "rest/summary.json")
    verify(
        {str(rest["id"])}
        == {k for k, x in follow.items() if x["result"] == "no-witness-through-8"},
        "remainder",
    )
    d = w / "rest"
    q = {
        l[10:]: rest["queries"][l[10:]]
        for l in (d / "request.txt").read_text().splitlines()
        if l.startswith("echo LEFT_")
    }
    verify(
        rest["sha"] == raw[rest["id"]]["sha"]
        and digest(d / "probe.out") == rest["log"]
        and answers((d / "probe.out").read_text(), (d / "probe.err").read_text(), q)
        == rest["answers"],
        "BDD check",
    )
    change = keyed(load(w / "change.json"), "id")
    verify(set(change) == {r["id"] for r in raw if r["change"] == "changed"}, "drift selection")
    verify(
        all(
            x["objects"][0] == x["objects"][1]
            and x["operations"]["different-operations"] == x["operations"]["Program->Opaque"]
            for x in change.values()
        ),
        "semantic drift",
    )
    grouped = dict(
        denominator=len(controls),
        introduced_calls=sum(x["abstract"] for x in controls.values()),
        first_step=dict(Counter(x["edge"]["status"] for x in controls.values())),
    )
    return dict(
        ordinary=cohort,
        structural=edge,
        control_only=grouped,
        additional_entry=sum(isinstance(r["result"], int) for r in follow.values()),
        bounded_remainder=rest["answers"],
        changed_operations=sum(r["operations"]["different-operations"] for r in change.values()),
        secondary_log_differences=sum(
            x.get("log") != y.get("log") for x, y in zip(raw, compare_build, strict=True)
        ),
        missing_after={k: n for k, n in cohort["reasons"].items() if k != "external-workflow"},
        entry_total=edge["slice"]["entered"]
        + sum(isinstance(r["result"], int) for r in follow.values()),
        compiler=meta["compiler"],
        solver=meta["solver"],
    )


def synthetic(old, w):
    oracle = load(w / "oracle.json")
    rebuilt = load(w / "confirmed.json")
    verify(
        rebuilt["compiler"] == digest(w / "release") and rebuilt["rebuilt"] == 168, "wrong release"
    )
    primary = keyed(lines(old / "r1/runs.jsonl"), "name")
    extra = load(w / "final-set/results.json")
    before = load(w / "before/results.json")
    sat = load(w / "final-sat/sat.json")
    verify(
        len(extra) == 24 and set(extra) == set(before) == set(sat["results"]),
        "missing synthetic models",
    )
    n = 0
    for name, row in extra.items():
        d = w / "final-set" / name
        q = queries(load(d / "model.smv.map.json"))
        entry = sat["results"][name]
        log = w / "final-sat" / (name + ".log")
        verify(
            sha(log.read_bytes()) == entry["log"] and digest(d / "probes.smv") == entry["model"],
            "solver input",
        )
        verify(
            before[name]["smv"] == row["smv"] == digest(d / "model.smv") and not row["differences"],
            "control drift",
        )
        verify(
            digest(d / "queries.json") == row["query"] and q == load(d / "queries.json"),
            "probe mapping",
        )
        expected = (
            (d / "model.smv").read_text()
            + "\nDEFINE\n"
            + "".join(f"  probe_{k} := {val};\n" for k, val in q.items())
        )
        verify((d / "probes.smv").read_text() == expected, "probe expressions")
        a = answers((d / "probe.out").read_text(), (d / "probe.err").read_text(), q)
        verify(
            a
            == entry["sat"]
            == read_sat(log.read_text(), list(q))
            == row["answers"]
            == before[name]["answers"],
            "answer drift",
        )
        verify(decode(a) == row["observed"], "decoded answer drift")
        n += len(a)
    verify(n == sat["summary"]["answers"], "SAT count")
    observed = {}
    pairs = {}
    for label, rows in [("primary", primary), ("extra", extra)]:
        verify(set(oracle[label]) == set(rows), "oracle population")
        tests = Counter()
        for name, row in rows.items():
            concrete = oracle[label][name]
            seen = row["observed"]
            for k in ("value", "called", "arg", "permitted"):
                tests[k] += int(concrete[k] == seen[k])
            result = seen["arg"] if seen["permitted"] else None
            tests["published"] += int(concrete["published"] == result)
            if label == "extra":
                medium, mode, value, right = name.split("-")
                pairs.setdefault("-".join([medium, mode, right]), {})[value] = dict(
                    result=result,
                    trace=seen["trace"],
                    affected=seen["affected"],
                    privileged_use=seen["use"],
                )
        observed[label] = dict(inputs=len(rows), matches=dict(tests))
        verify(all(v == len(rows) for v in tests.values()), "real file mismatch")
    alerts = compare(w / "controls")
    verify(alerts == load(w / "controls/comparison.json"), "analyzer output")
    match = 0
    for name, result in alerts.items():
        if "-flat-" in name:
            match += int(
                result
                == alerts[name.replace("-flat-", "-inverse-")]
                == alerts[name.replace("-flat-", "-clear-")]
            )
    verify(
        len(pairs) == 12 and all(set(row) == {"amber", "blue"} for row in pairs.values()),
        "pair definition",
    )
    return dict(
        concrete=observed,
        pairs=pairs,
        controls=alerts,
        unchanged_alert_triplets=match,
        bdd_sat_new=n,
        registry=digest(w / "controls/index.json"),
        concrete_sha=digest(w / "oracle.json"),
        published_changes=sum(x["amber"]["result"] != x["blue"]["result"] for x in pairs.values()),
    )


def audit(old, w):
    result = dict(coverage=public(old, w), comparison=synthetic(old, w))
    print(
        result["coverage"]["ordinary"]["deltas"],
        result["coverage"]["structural"]["slice"],
        result["coverage"]["entry_total"],
        result["comparison"]["concrete"],
        result["comparison"]["bdd_sat_new"],
    )
    return result


if __name__ == "__main__":
    result = audit(*map(Path, sys.argv[1:3]))
    if len(sys.argv) == 4:
        dest = Path(sys.argv[3])
        verify(not dest.exists(), "output exists")
        save(dest, result)
    else:
        verify(result == load(Path(__file__).with_name("results.json")), "different public summary")
