"""Cross-check public summary tables without fetching workflows or running a solver."""

import hashlib, json
from pathlib import Path
from collections import Counter

BASE = Path(__file__).resolve().parents[1]


def read(n, stem="summary"):
    return json.loads((BASE / f"v{n}" / f"{stem}.json").read_text())


def check(cond, label):
    if not cond:
        raise ValueError(label)


def main():
    old = read(78, "units")["external"]
    check(
        old["runs_per_input"] == {"1": 971}
        and old["candidates"]["other_run"] == 0
        and sum(v for k, v in old["input_answers"].items() if k.endswith("/reach"))
        == 97,
        "single-run scope",
    )
    b = read(86)
    changed = sum(x["counts"]["some"] for x in b.values())
    groups = sum(x["counts"]["models"] for x in b.values())
    check((changed, groups) == (472, 1920), "finite sender set")
    raw = read(101)
    rows = raw["groups"]
    stages = (
        "pr_placement_context",
        "pr_member_available",
        "pr_placement",
        "pr_placement_contents_write",
    )
    total = [rows["all"][s] for s in ("n", *stages)]
    check(
        total == [7200, 3024, 1136, 240, 120] and raw["unique_file_sets"] == 4960,
        "headline counts",
    )
    q = read(113)["groups"]
    prior = read(109)["groups"]
    combined = Counter()
    for k in ("base", "jobs", "revision"):
        group = rows[k]
        x = prior[k]
        t = q[k]
        combined.update(group)
        check(
            [group[s] for s in ("n", *stages)]
            == [t[s] for s in ("agree", "origin", "saved", "placed", "write")],
            k + " staged result",
        )
        check(
            t["agree"] == t["targets"] == x["n"] == x["placed"] + x["vacuous"]
            and t["placed"] == x["placed"]
            and t["write"] == x["write"],
            k + " nonvacuity",
        )
        check(
            not any(x[n] for n in ["missing", "wrong_right", "unlinked"]),
            k + " history",
        )
    check(combined == Counter(rows["all"]), "sections")
    for k in ("all", "base", "jobs", "revision"):
        g = rows[k]
        check(
            [g[s] for s in ("n", *stages)]
            == [
                sum(g.get(f"stopped_at_{j}", 0) for j in range(i, 5)) for i in range(5)
            ],
            k + " partition",
        )
    w = read(95)["buckets"]["all"]
    check(
        w["loose_variants"] == w["wrong_job"] + w["scoped_variants"] == 42
        and w["wrong_job"] == 12,
        "scope",
    )
    rev = read(100)["counts"]
    check(
        rev["pr"] == rev["old"] + rev["new"] - rev["either_generation"] == 100
        and rev["both"] == 0,
        "generation",
    )
    h = read(103)
    g = h["groups"]["before"]
    check(
        g["n"] == 160
        and g["enabled"] == g["attempt"] + g["blocked_attempt"] == 80
        and g["initial_misses"] == len(h["misses"]) == 8,
        "assumption",
    )
    check(
        all(h["changed"][k] == 0 for k in ("saved", "placed", "scoped"))
        and read(104)["union"] == 120,
        "sensitivity",
    )
    f = read(106)
    check(
        f["groups"] == read(102)["groups"]
        and len(read(102)["timeouts"]) == f["groups"]["all"]["full_timeout"],
        "timing",
    )
    s = read(112)
    check(
        all(s["pins"][k] == f["pins"][k] for k in ("ctl", "coi"))
        and s["pins"]["idle"] == read(111)["archive"],
        "table identities",
    )
    a = f["groups"]["all"]
    check(
        a["full_completed"] == 31
        and a["full_timeout"] == 65
        and a["coi_completed"] == a["bdd_reach"] + a["bdd_unreachable"] == 96,
        "time budget",
    )
    check(
        s["counts"]["jointly_checked"] == q["long"]["agree"] == 92
        and q["long"]["timeout"] == 4,
        "4-stage budget",
    )
    retry = read(113, "retry-results")
    check(
        len(retry) == q["long"]["timeout"]
        and all(
            r["answer"] == ["reach"] * 4
            and r["match"]
            and r["status"] == "completed-safety-only"
            for r in retry.values()
        )
        and q["long"]["placed"] + len(retry) == a["placed"]
        and q["long"]["agree"] + len(retry) == a["n"],
        "extended stage budget",
    )
    two = read(115)
    cert = read(115, "certificates")
    traces = read(115, "replay")
    check(
        cert["base"] == two["rows"]
        and cert["replay"]
        == hashlib.sha256((BASE / "v115/replay.json").read_bytes()).hexdigest()
        and cert["evidence"].keys() == two["undecided"].keys() == traces.keys()
        and two["stats"]["all"]["agree"] + len(traces) == 36
        and two["stats"]["all"]["placed"] + len(traces) == 12
        and two["stats"]["all"]["write"] + sum(t["write"] for t in traces.values())
        == 6,
        "long two-job evidence",
    )
    reduced = read(115, "coi")
    check(reduced.keys() == traces.keys(), "COI membership")
    for key, event in cert["evidence"].items():
        trace = traces[key]
        check(
            reduced[key]["exit"] == 0
            and not reduced[key]["timeout"]
            and reduced[key]["answer"]
            == dict(
                initial="reach",
                origin="reach",
                saved="reach",
                placed="reach",
                write="reach" if trace["write"] else "unreachable",
            ),
            key + " COI",
        )
        check(
            trace["valid"]
            and trace["pr"]
            and event["xml"] == trace["xml"]
            and 0 < event["saved"] < event["placed"] == trace["depth"]
            and (
                trace["write"] or (event["proof"] == "replay+sat" and event["sat_log"])
            ),
            key,
        )
    check(
        read(112)["counts"]["also_ctl"] + read(112)["counts"]["after_ctl_timeout"]
        == 92,
        "improvement",
    )
    baseline = hashlib.sha256((BASE / "v110/selected.json").read_bytes()).hexdigest()
    mac = read(114)
    release = read(116)
    check(
        baseline == mac["baseline"] == release["baseline"] == read(110)["new"]
        and mac["cases"] == release["cases"] == 96,
        "portable",
    )
    check(
        mac["host"] != release["host"]
        and release["controls"] == mac["controls"]
        and release["binary"] == read(113)["binary"],
        "isolation",
    )
    print("Small synthetic targets / PR / saved / restored / writable:", *total)
    print(
        "Long CTL / stage BDD / single property BDD:",
        a["full_completed"],
        q["long"]["agree"],
        a["n"],
    )
    print("Portable synthetic targets:", mac["cases"])


if __name__ == "__main__":
    main()
