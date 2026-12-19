"""Count once per question, never use an inconclusive control as a valid negative."""

from collections import Counter
from pathlib import Path
import json
import statistics
import sys

D = Path(__file__).resolve().parent


def require(x, n):
    if not x:
        raise ValueError(n)


def load(host, tag):
    return json.loads((D / f"{host}-{tag}.json").read_bytes())


def reduce_rows(rows):
    by_kind = Counter()
    phase = Counter()
    for label, r in rows.items():
        model, method, term = label.split("/")
        expected = (
            "unreachable" if term == "target" and model.endswith("replace") else "reach"
        )
        require(
            r["expected"] == expected and r["status"] in ("timeout", "match"), label
        )
        if r["status"] == "match":
            require(not r["exit"] and r["answer"] == expected, "adoption")
            phase[term] += 1
        else:
            require(r["answer"] == "unknown", "timeout")
        if term == "target":
            regular = rows[f"{model}/{method}/control"]
            ok = r["status"] == regular["status"] == "match"
            by_kind[
                ("paired" if ok else "incomplete") + "/" + model.split("-")[-1]
            ] += 1
    times = [r["elapsed_ms"] for r in rows.values()]
    return dict(
        attempts=len(rows),
        answered=sum(phase.values()),
        unresolved=len(rows) - sum(phase.values()),
        terms=phase,
        pairs=by_kind,
        peak_process_mib=max(r["rss_bytes"] for r in rows.values()) / 2**20,
        median_elapsed_s_including_timeouts=round(statistics.median(times) / 1000, 4),
        max_elapsed_s=max(times) / 1000,
    )


def score(host, extended):
    base = load(host, "first")
    require(len(base["cases"]) == 32 and len(base["records"]) == 128, "size")

    def dataset(name):
        d = load(host, name)
        require(all(base[k] == d[k] for k in ("solver", "binary")), "binary")
        for k, r in d["records"].items():
            first = base["records"][k]
            require(
                r["model"] == first["model"]
                and (name == "static" or r["commands"] == first["commands"]),
                "question",
            )
        return d["records"]

    def subset(method):
        return {k: v for k, v in base["records"].items() if "/" + method + "/" in k}

    sat = subset("sat")
    bdd = subset("backward")
    static = dataset("static")
    dynamic = dataset("dynamic")
    require(
        set(static) == set(dynamic) == set(bdd) and len(sat) == len(bdd) == 64, "matrix"
    )
    groups = {"sat90": sat, "sift90": bdd, "startup90": dynamic, "static90": static}

    def extend(before, file, test=lambda _: True):
        rows = dataset(file)
        require(
            set(rows)
            == {k for k, r in before.items() if test(k) and r["status"] == "timeout"},
            "cohort " + file,
        )
        return {**before, **rows}

    groups["sat_final"] = extend(sat, "sat-large", lambda k: k.startswith("128-"))
    groups["startup_final"] = extend(dynamic, "dynamic-long")
    if extended:
        groups["sift_final"] = extend(
            bdd,
            "long",
            lambda k: (
                int(k[:3]) in (8, 16, 32) and (host == "xeon" or k.endswith("/target"))
            ),
        )
    result = {k: reduce_rows(rows) for k, rows in groups.items()}
    comparable = groups["sat_final"]
    require(all(v["status"] == "match" for v in comparable.values()), "SAT")
    sizes = {}
    for n in [1, 2, 4, 8, 16, 32, 64, 128]:
        part = {}
        for g in ("original", "group"):
            key = f"{n:03}-{g}-keep"
            meta = base["cases"][key]
            require(
                meta["paths"] == n + 4
                and meta["edges"] == (n + 4) * (5 if g == "group" else n + 4),
                "dependencies",
            )
            part[g] = {k: meta[k] for k in ("bits", "edges", "size")}
            part[g]["max_sat_seconds"] = (
                max(
                    r["elapsed_ms"]
                    for k, r in comparable.items()
                    if k.startswith(f"{n:03}-{g}-")
                )
                / 1000
            )
        sizes[n] = part
    return dict(groups=result, size=sizes)


def main():
    extended = "--partial" not in sys.argv
    summary = {host: score(host, extended) for host in ("xeon", "ml")}
    x, m = load("xeon", "first"), load("ml", "first")
    require(x["solver"] == m["solver"] and x["binary"] == m["binary"], "versions")
    for k, r in x["cases"].items():
        require(
            all(v == m["cases"][k][tag] for tag, v in r.items() if tag != "build_ms"),
            "host model",
        )
    for host, v in summary.items():
        print(
            host,
            [
                (
                    k,
                    r["answered"],
                    sum(
                        n for key, n in r["pairs"].items() if key.startswith("paired/")
                    ),
                )
                for k, r in v["groups"].items()
            ],
        )
    with Path(sys.argv[1]).open("x") as f:
        json.dump(summary, f, indent=2, sort_keys=True)
        f.write("\n")


if __name__ == "__main__":
    main()
