"""Check published aggregate consistency, without running solvers or using private inputs."""

import json
from collections import Counter
from pathlib import Path

V = Path(__file__).resolve().parent


def read(name):
    return json.loads((V / name).read_bytes())


def check(ok, label):
    if not ok:
        raise ValueError(label)


def coverage():
    old = read("v41/summary.json")["total"]
    cur = read("v46/integrated.json")
    typed = read("v46/conditional.json")
    names = typed["counts"]
    check(cur["all"]["files"] == old["all"]["files"] == 316, "direct files")
    before, after = Counter(), Counter()
    for label, n in cur["positions"].items():
        x, y = label.split(" -> ")
        before[x] += n
        after[y] += n
    check(
        before == old["all"]["grades"] and after == cur["all"]["grades"],
        "operation count",
    )
    check(
        sum(after.values()) == 1028 and cur["positions"]["all -> all"] == before["all"],
        "retained",
    )
    check(
        sum(cur["reasons"].values()) == after["partial"] + after["none"], "diagnostics"
    )
    check(sum(cur["by_input"].values()) == cur["totals"]["n"] == 1000, "inputs")
    check(
        cur["totals"]["compiled"] == cur["totals"]["flat"] == names["compiled"] == 935,
        "translation",
    )
    check(names["receivers"] == cur["totals"]["receive"] == 93, "candidates")
    check(names["prior_named"] == cur["totals"]["named"] == 7, "names")
    check(
        sum(typed["groups"].values()) == 93 and typed["groups"]["complete/known"] == 6,
        "joint",
    )
    for group, key in [
        ("known", "prior_named"),
        ("conditional", "newly_named_only_if_regular"),
        ("unresolved", "unnamed"),
    ]:
        check(
            sum(n for g, n in typed["groups"].items() if g.endswith("/" + group))
            == names[key],
            group,
        )
    print(
        "All direct positions",
        after["all"],
        "of",
        sum(after.values()),
        "candidate inputs",
        names["receivers"],
    )


def stages():
    pairs = read("v44/pairs.json")
    check(pairs["models"] == 128 and pairs["queries"] == 1280, "paired")
    methods = pairs["methods"]
    check(
        methods["sat"] == methods["backward"] and not methods["sat"]["differences"],
        "methods",
    )
    check(
        methods["sat"]["scenarios"] == {"attempted": 48, "skipped": 64, "blocked": 16},
        "premises",
    )
    binaries = set()
    for host in ["xeon", "ml"]:
        a, b, c, d = [
            read(f"v48/{host}{suffix}.json")
            for suffix in ("", "-retry", "-dynamic", "-full")
        ]
        check(all(not a[m]["differences"] for m in ("sat", "bdd", "standard")), host)
        expect = {"reachable": 2, "unreachable": 126}
        check(a["sat"]["answers"] == a["bdd"]["answers"] == expect, host)
        raw = a["standard"]["answers"]
        check(
            sum(raw.values()) == 128 and raw["unknown"] == len(b["records"]), "retries"
        )
        left = {k: v for k, v in b["records"].items() if v["status"] == "timeout"}
        check(set(left) == set(c["results"]) == {"1111100", "1111101"}, "timeouts")
        check(
            d["models"] == 128 and d["prior_complete"] == 128 - len(left), "completed"
        )
        check(
            d["ctl"]
            == d["prior_ctl"] + sum(r["property_count"] for r in c["results"].values()),
            "CTL total",
        )
        adopted = Counter(raw)
        del adopted["unknown"]
        for key, item in b["records"].items():
            if key in left:
                previous = item
                item = c["results"][key]
                check(
                    previous["model"] == item["model"]
                    and item["totality_confirmed"]
                    and item["initial"],
                    "order change",
                )
            adopted[item["answer"]] += 1
        check(
            adopted == expect and d["reachable"] == 2 and c["binary"] == d["binary"],
            "all answers",
        )
        binaries.add(d["binary"])
        print(host, d["ctl"], "CTL answers;", d["prior_ctl"], "comparable")
    check(len(binaries) == 1, "binary")


if __name__ == "__main__":
    coverage()
    stages()
