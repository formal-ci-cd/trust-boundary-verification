"""Aggregate fixed long models. Old and current rows are separate, including controls."""

import sys, statistics, re
from pathlib import Path
from collections import Counter

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v126")]
from compare126 import inputs, check_solver, digest, read, require, emit, BINARY
from trial121 import design99

sys.path.insert(0, str(V / "v139"))
from long139 import phase as read_phase


def stats(r):
    times = [x["ms"] / 1000 for x in r]
    return dict(
        n=len(r),
        states=Counter(
            x.get("status", "timeout" if x.get("timeout") else "answered") for x in r
        ),
        min_s=round(min(times), 3),
        median_s=round(statistics.median(times), 3),
        max_s=round(max(times), 3),
        max_rss_MiB=round(max(v["rss"] for v in r) / (1 << 20), 2),
    )


def table(rows, plan, early):
    require(rows.keys() == plan.keys(), "members")
    done = {
        k: x
        for k, x in rows.items()
        if len(x["answer"]) == 4 and set(x["answer"]) <= {"reach", "unreachable"}
    }
    return dict(
        **stats(rows.values()),
        complete=len(done),
        unknown=sorted(set(rows) - set(done)),
        early_limit_s=early,
        by_early=sum(x["ms"] <= early * 1000 for x in done.values()),
        reached=[
            sum(x["answer"][i] == "reach" for x in done.values()) for i in range(4)
        ],
        mismatch=[k for k, x in done.items() if plan[k]["expected"] != x["answer"]],
    )


def compare(left, right):
    require(left.keys() == right.keys(), "paired")
    ids = [k for k in left if "unknown" not in left[k]["answer"] + right[k]["answer"]]
    return dict(
        paired=len(ids),
        mismatch=[k for k in ids if left[k]["answer"] != right[k]["answer"]],
    )


def with_rss(rows, root):
    out = {}
    for k, x in rows.items():
        r = read(root / k / "record.json")
        require(r["elapsed_ms"] == x["ms"] and r["check"] == x["log"], k)
        out[k] = dict(**x, rss=r["rss_bytes"])
    return out


def run(base, report):
    s = base / "stage121"
    t = base / "stage126"
    u = base / "stage133"
    e = base / "stage139"
    old = read(base / "stage129/rows.json")
    pins = read(V / "v129/summary.json")
    require(digest(base / "stage129/rows.json") == pins["records"], "totality")
    new = read(u / "models/rows.json")
    fixed = digest(u / "models/rows.json")
    require(
        fixed == "6f9947368883aa2833370d60b7cd9413d1141caa39a78874a5f1e4efc4340e11",
        "current",
    )
    out = base / "stage142"
    tables = {}
    for kind, early in [("four", 1200), ("two", 3000)]:
        plan, models = inputs(s, kind)
        files = read(models / "rows.json")
        for k in plan:
            require(
                files[k]["model"] == old[k]["original"]
                and new[k]["model"] == digest(u / "models" / k / "pair.smv")
                and new[k]["mapping"] == digest(u / "models" / k / "pair.smv.map.json"),
                k,
            )
        checks = s / (kind + "-check")
        raw = (
            with_rss(read(checks / "rows.json"), checks)
            if (checks / "rows.json").exists()
            else None
        )
        if raw is None and report == "preview":
            continue
        require(raw is not None, "waiting for " + kind)
        row = dict(prior=table(raw, plan, early), records=digest(checks / "rows.json"))
        changed = {k for k in plan if not new[k]["identical"]}
        row["model_changes"] = sorted(changed)
        reference = raw.copy()
        proof = {k: old[k] for k in plan}
        if changed:
            if not (u / "current/rows.json").exists() and report == "preview":
                continue
            delta = with_rss(read(u / "delta/rows.json"), u / "delta")
            require(set(delta) == changed, "delta")
            row["delta"] = table(delta, {k: plan[k] for k in changed}, early)
            row["changed_before_after"] = compare({k: raw[k] for k in changed}, delta)
            reference.update(delta)
            proof.update(delta)
            row["delta_records"] = digest(u / "delta/rows.json")
        row["totality"] = Counter(x["idle"]["status"] for x in proof.values())
        row["blocked_control"] = Counter(
            x["negative"]["status"] for x in proof.values()
        )
        row["current"] = table(reference, plan, early)
        pared = t / "coi/rows.json" if kind == "four" else u / "current/rows.json"
        coi = read(pared)
        row["coi"] = table(coi, plan, 1200)
        row["coi_records"] = digest(pared)
        row["coi_vs_current"] = compare(coi, reference)
        if kind == "four" and ((t / "ctl/rows.json").exists() or report != "preview"):
            ctl = read(t / "ctl/rows.json")
            row["ctl"] = table(ctl, plan, 1200)
            row["ctl_records"] = digest(t / "ctl/rows.json")
            row["ctl_vs_current"] = compare(ctl, reference)
            row["lengths"] = {}
            for pair in sorted({tuple(x["jobs"][2:]) for x in plan.values()}):
                keys = [k for k, x in plan.items() if tuple(x["jobs"][2:]) == pair]
                row["lengths"][str(pair)] = {
                    arm: table(
                        {k: arr[k] for k in keys}, {k: plan[k] for k in keys}, early
                    )
                    for arm, arr in [("ctl", ctl), ("staged", reference), ("coi", coi)]
                }
            if (e / "rows.json").exists() or report == "full":
                extended = read(e / "rows.json")
                by_id = {
                    k: x
                    for k, (_, x) in design99()
                    if len(set(x["store"] + x["take"])) == 1
                }
                require(
                    set(extended)
                    == {
                        k + "-" + n
                        for k, x in by_id.items()
                        for n in ["ctl", "phase"]
                        if n == "ctl" or x["index"] == 0
                    },
                    "extension",
                )
                require(
                    all(
                        x["model"] == files[k.split("-")[0]]["model"]
                        for k, x in extended.items()
                    ),
                    "same",
                )
                reclassified = {}
                for key, entry in extended.items():
                    if entry["arm"] != "phase":
                        continue
                    alt = read_phase(
                        models / key.split("-")[0] / "pair.smv", e / key, True
                    )
                    require(
                        all(alt[n] == entry[n] for n in ("last", "log", "ms", "rss")),
                        key,
                    )
                    if entry["answer"] != alt["answer"]:
                        require(
                            entry["answer"] == "unknown"
                            and entry["status"] == "unknown",
                            key,
                        )
                        reclassified[key] = dict(
                            before=entry["answer"], after=alt["answer"]
                        )
                    entry.update(alt)
                long = {k: extended[k + "-ctl"] for k in by_id}
                phase = {
                    k: extended[k + "-phase"] for k in by_id if k + "-phase" in extended
                }
                sample = {k: plan[k] for k in by_id}
                short = {k: ctl[k] for k in by_id}
                row["extended"] = dict(
                    interactive_reader_changes=reclassified,
                    records=digest(e / "rows.json"),
                    initial=table(short, sample, 1200),
                    end=table(long, sample, 1200),
                    vs_short=compare(short, long),
                    vs_current=compare({k: reference[k] for k in by_id}, long),
                    phase=stats(phase.values()),
                    last=Counter(x["last"] for x in phase.values()),
                    phase_mismatches=[
                        k
                        for k, x in phase.items()
                        if x["answer"] != "unknown"
                        and x["answer"] != sample[k]["expected"][2]
                    ],
                    details={
                        k: dict(
                            arm=x["arm"],
                            answer=x["answer"],
                            seconds=round(x["ms"] / 1000, 3),
                            MiB=round(x["rss"] / (1 << 20), 2),
                            status=x["status"],
                            last=x.get("last"),
                        )
                        for k, x in extended.items()
                    },
                )
        tables[kind] = row
        print(kind, row["current"], row["coi_vs_current"], flush=True)
    if report != "preview":
        emit(out / (report + ".json"), tables)


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2])
