"""Keep allocation errors, unanswered comparisons and timeouts distinct."""

import re
import sys
from collections import Counter
from pathlib import Path

P = Path(__file__).parent
V = P.parent
sys.path[:0] = [str(V / "v216"), str(V / "v213")]
from timing import read, record, require, sha, solve
from wider import larger, plan

sets = {"v216": ("plain", "grouped"), "v217": ("dynamic", "dynamic_coi")}


def original():
    full = read(V / "v212/rows.json") | read(V / "v213/rows.json")
    return {k: v for k, v in full.items() if int(k[:2]) >= 10}


def recount(raw, group):
    expected = original()
    obs = read(raw / "results.json")
    require(obs.keys() == expected.keys(), "population")
    for k, r in obs.items():
        d = raw / k
        data = (d / "queries.smv").read_bytes()
        require(r["probe"] == sha(data) == expected[k]["probes"]["queries"], "probe")
        labels = re.findall(r"^CTLSPEC (.+);$", data.decode(), re.MULTILINE)
        require(len(labels) == 9 and labels[0] == "FALSE", "binding")
        new = (d / "byjob.ord").read_bytes()
        old = (d / "old.ord").read_bytes()
        require(
            sha(old) == r["old"]
            and (d / "new.ord").read_bytes() == new
            and new != old
            and len(old.splitlines()) == len(set(old.splitlines())) == r["bits"]
            and sorted(old.splitlines()) == sorted(new.splitlines()),
            "permutation",
        )
        # The v216 timing dictionary used the same key for the order hash
        # and the grouped timing. Recover the order hash from its own file.
        if group == "v217" and "order_hash" not in r:
            r["order_hash"] = r.pop("grouped")
        if "order_hash" in r:
            require(sha(new) == r["order_hash"], "order")
        r["order_hash"] = sha(new)
        for mode in sets[group]:
            trial = solve(d, mode, labels, True, None)
            require(trial == r[mode], "record")
            body = (d / (mode + ".log")).read_text(errors="replace")
            lines = re.findall(r"(?m)^.*Out of memory allocating [0-9]+ bytes.*$", body)
            if lines:
                require(
                    r[mode]["status"] == "invalid"
                    and r[mode]["exit"] != 0
                    and not r[mode]["timeout"],
                    "oom",
                )
                r[mode]["allocation_message"] = lines[0].strip()
    return obs


def classify(row):
    if row.get("allocation_message"):
        require(
            row["status"] == "invalid"
            and row["exit"] != 0
            and not row["timeout"]
            and row["answers"] is None,
            "out-of-memory",
        )
        return "oom"
    if row["status"] == "ok":
        require(
            row["exit"] == 0 and not row["timeout"] and len(row["answers"]) == 8,
            "normal",
        )
    else:
        require(row["answers"] is None, "no partial credit")
    return row["status"]


def compare(data):
    prior = original()
    ref = plan() | larger()
    counts = {}
    complete = {}
    for group in data.values():
        require(group.keys() == prior.keys(), "population")
    for k, source in sorted(prior.items()):
        require(source["support"]["status"] == "ok", "support")
        t = {"all": source["all"], "coi": source["coi"]}
        for group, rows in data.items():
            require(rows[k]["probe"] == source["probes"]["queries"], "identity")
            if "v216" in data:
                require(rows[k]["order_hash"] == data["v216"][k]["order_hash"], "order")
            for m in sets[group]:
                t[m] = rows[k][m]
        success = []
        for method, run in t.items():
            status = classify(run)
            c = counts.setdefault(method, Counter())
            c[status] += 1
            if status == "ok":
                require(run["answers"] == ref[k]["expected"], "mismatch")
                success.append(method)
        complete[k] = success
    return {
        "counts": counts,
        "successful_methods": complete,
        "at_least_one": sum(bool(v) for v in complete.values()),
        "unresolved": [k for k, v in complete.items() if not v],
    }


def show(rows, modes):
    for k, r in sorted(rows.items()):
        values = [k]
        for m in modes:
            t = r[m]
            kind = classify(t)
            values.append(
                ("" if kind == "ok" else kind + " ")
                + f"{t['ms'] / 1000:.2f} ({t['rss'] / 2**20:.1f})"
            )
        print("|" + "|".join(values) + "|")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        group = sys.argv[1]
        require(group in sets, "group")
        if len(sys.argv) > 2:
            d = recount(Path(sys.argv[2]), group)
            compare({group: d})
            record(V / group / "timings.json", d, "--record" not in sys.argv)
        data = {group: read(V / group / "timings.json")}
        show(data[group], sets[group])
    else:
        data = {g: read(V / g / "timings.json") for g in sets}
    result = compare(data)
    print(result["counts"], result["at_least_one"], result["unresolved"])
