"""Compact report. The middle relation is evaluated by inclusion plus a direct control."""

import argparse
from collections import Counter
from pathlib import Path

from input_projection import verify
from results import aggregate, get, index, merge, records, solver
from scan import digest, require, write


def phase_report(root, mode):
    primary = root / (mode + "-sat")
    retry = root / (mode + "-retry")
    probes = {r["key"]: r for r in get(primary / "all.json")}
    second = {r["key"]: r for r in get(retry / "all.json")}
    sites = {k for k, r in index(root / mode).items() if r.get("upload_count")}
    require(
        len(sites) == len(get(primary / "all.json")) and sites == probes.keys(),
        "site set",
    )
    require(
        {k for k, r in probes.items() if "unknown" in r["answers"].values()}
        == second.keys()
        and len(second) == len(get(retry / "all.json")),
        "retry set",
    )
    answers = {}
    for k in sorted(probes):
        row = probes[k]
        ans = solver(primary / k)
        require(ans == row["answers"], k)
        if k in second:
            require(row["model"] == second[k]["model"], "changed retry")
            alt = solver(retry / k)
            require(alt == second[k]["answers"], "retry")
            for q in ans:
                if ans[q] == "unknown":
                    ans[q] = alt[q]
                else:
                    require(alt[q] in (ans[q], "unknown"), "probe contradiction")
        m = get(root / mode / k / "model.smv.map.json")
        if any(r["objects"] for r in m["upload_presence"]):
            answers[k] = ans
    return {
        "attempts": len(probes),
        "repeated": len(second),
        "with_resolved_candidates": len(answers),
        "results": {
            q: Counter(a[q] for a in answers.values())
            for q in next(iter(answers.values()))
        },
    }, answers


def intervals(root, raw, result):
    # If all the constraints of the stronger model hold, none of the
    # additional "filtered only" variables can violate an input constraint.
    projection = verify(raw)
    check = get(root / "released" / "result.json")
    require(
        check["excluded"] == 8
        and check["released"] == "replayed"
        and check["restricted"] == "invalid",
        "release experiment",
    )
    for label in ["released", "restricted"]:
        p = root / "released" / label
        log = (p / "run.log").read_text()
        if label == "released":
            require(
                log.count(" ... ok") == check["steps"]
                and "completed successfully" in log,
                "partial release trace",
            )
        else:
            require(
                digest(p / "model.smv") == check["model"]
                and "Trace execution failed!" in log
                and "completed successfully" not in log,
                "negative replay",
            )
    control = {("input", "dev-352"): {"result": "unknown", "evidence": {}}}
    merge(raw, control, "input-control", raw, records(raw / "input-control"), "trace")
    require(control["input", "dev-352"]["result"] == "reach", "missing input trace")
    predictions = {}
    for kind in ("objects", "members"):
        out = Counter()
        pairs = {(r["mode"], r["key"]): r["result"] for r in result[kind]["rows"]}
        for (mode, k), v in pairs.items():
            if mode != "watch":
                continue
            stronger = pairs["strict", k]
            require(
                not (v == "unreachable" and stronger == "reach"),
                "inclusion violation " + k,
            )
            if stronger == "reach":
                out["via_stronger"] += 1
            elif v == "unreachable":
                out["via_weaker"] += 1
            elif k == "dev-352" and kind == "objects":
                out["replayed_directly"] += 1
            else:
                out["unknown"] += 1
        predictions[kind] = out
    return {
        "projection": projection,
        "classification": predictions,
        "release": check,
        "direct_steps": get(raw / "input-control/all.json")[0]["steps"],
    }


def filter_controls(raw):
    directory = raw / "filters"
    design = directory / "design.json"
    meta = get(directory / "report.json")
    rows = get(design)
    require(
        meta["design"]
        == digest(design)
        == "ef6656428c12f2b10c37e7a317c1993a668f9cec2d8b8723ba92505ae7b475e8",
        "filter oracle",
    )
    require(len(rows) == len({r["key"] for r in rows}) == 24, "filters")
    checked = Counter()
    for case in rows:
        p = directory / case["key"]
        require(digest(p / "input.yml") == case["sha"], "filter input")
        for method in ["sat", "bdd"]:
            values = solver(p / method)
            answer = "".join(
                {"reach": "1", "unreachable": "0", "unknown": "?"}[values[q]]
                for q in ["attempted", "saved", "done"]
            )
            require(
                values["initial"] == "reach" and answer == case["prediction"],
                "filter answers",
            )
            checked[method] += 3
    require(meta["matched"] == checked, "filter totals")
    return meta


def supplement(root):
    path = root / "complement"
    rows = records(path) if get(path / "all.json") else {}
    result = {}
    for mode in ["watch", "strict"]:
        retry = root / (mode + "-retry")
        unknown = {
            r["key"]
            for r in get(retry / "all.json")
            if r["answers"]["saved"] == "unknown"
        }
        require(
            {k for (label, k) in rows if label == mode} == unknown,
            "incomplete post-hoc",
        )
        totals = Counter()
        for k in unknown:
            row = rows[mode, k]
            m = get(root / mode / k / "model.smv.map.json")
            if not any(t["objects"] for t in m["upload_presence"]):
                require(row["status"] == "outside", "excluded input")
                continue
            require(digest(retry / k / "q.smv") == row["model"], "new predicate")
            if row["status"] not in ("size-limit", "outside"):
                d = path / (mode + "-" + k)
                require(
                    digest(d / "q.smv") == row["model"]
                    and digest(d / "result.log") == row["log"],
                    "different evidence",
                )
                if row["status"] == "reach":
                    require(
                        row["exit"] == 0 and 0 < row["steps"] <= row["bound"],
                        "no witness",
                    )
            totals[row["status"]] += 1
        result[mode] = totals
    return result


def extended(root):
    path = root / "short"
    initial = get(root / "complement/all.json")
    cases = {
        (r["mode"], r["key"])
        for r in initial
        if r["status"] in ("unknown", "size-limit")
    }
    rows = get(path / "all.json")
    require(
        len(cases) == len(rows) and cases == {(r["mode"], r["key"]) for r in rows},
        "short targets",
    )
    totals = {"watch": Counter(), "strict": Counter()}
    for r in rows:
        mode, k = r["mode"], r["key"]
        d = path / (mode + "-" + k)
        require(get(d / "row.json") == r, "changed result")
        require(
            digest(root / (mode + "-retry") / k / "q.smv") == r["model"],
            "changed source",
        )
        for t in r["tries"]:
            f = d / str(t["depth"])
            require(
                digest(f / "solver.log") == t["log"]
                and digest(f / "q.smv") == r["model"],
                "short evidence",
            )
        if r["status"] == "reach":
            require(
                t["status"] == 0 and 0 < r["steps"] <= t["depth"], "incomplete trace"
            )
        totals[mode][r["status"]] += 1
    return totals


def impact_summary(raw):
    d = raw / "impact"
    rows = get(d / "all.json")
    measure = get(d / "impact.json")
    design = get(d / "design/design.json")
    require(
        digest(d / "design/design.json") == measure["original_design"], "design sha"
    )
    require(
        len(rows) == len({r["key"] for r in rows}) == len(design) == 288,
        "impact cohort",
    )
    for row in rows:
        for mode in ["watch", "input"]:
            wd = d / row["key"] / mode
            solver_report = get(wd / "solver.json")
            require(
                digest(wd / "bdd.log") == solver_report["log"]
                and solver_report["exit"] == 0
                and not solver_report["timeout"]
                and solver_report["answers"] == row[mode]
                and len(row[mode]) == 9,
                "impact result",
            )
    for name in rows[0]["watch"]:
        require(
            sum(r["watch"][name] != r["input"][name] for r in rows)
            == measure["flips"][name],
            "flip",
        )
        for mode in ["watch", "input"]:
            require(sum(r[mode][name] for r in rows) == measure[mode][name], "count")
    return measure


def combined_saves(root, mode, primary):
    # Match one narrow question: can at least one resolved upload save an
    # object? Other probes keep their original status.
    outcomes = {k: v["saved"] for k, v in primary.items()}
    methods = {k: ["initial"] for k, value in outcomes.items() if value != "unknown"}

    def add(k, value, method):
        if value == "unknown":
            return
        require(
            k in outcomes and outcomes[k] in (value, "unknown"),
            "conflicting answers " + k,
        )
        methods.setdefault(k, []).append(method)
        outcomes[k] = value

    for label in ["complement", "short"]:
        for row in get(root / label / "all.json"):
            if row["mode"] == mode and row["status"] == "reach":
                add(row["key"], "reach", label)
    ordered = root / "order-last"
    for row in get(ordered / "all.json"):
        k = row["key"]
        src = root / "strict" / k
        wd = ordered / k
        base = (src / "model.smv").read_bytes()
        query = (wd / "ordered.smv").read_bytes()
        require(
            digest(src / "model.smv") == row["model"]
            and query.startswith(base)
            and digest(wd / "ordered.smv") == row["query"]
            and digest(wd / "nu.log") == row["log"],
            "different order probe",
        )
        suffix = query[len(base) :].decode().strip().splitlines()
        require(
            len(suffix) == 3 and all(line.startswith("TRANS ") for line in suffix),
            "only additional constraints permitted",
        )
        ids = {
            x
            for site in get(src / "model.smv.map.json")["upload_presence"]
            for x in site["objects"]
        }
        require(row["observed"] in ids, "not an upload")
        if row["result"] == "reach":
            require(
                row["status"] == 0 and 0 < row["steps"] <= row["bound"],
                "incomplete order witness",
            )
            # A positive witness for a named object under stricter rules
            # establishes existence in W as well. Never lift absence backwards.
            add(
                k,
                "reach",
                "restricted-prefix" if mode == "strict" else "via-stricter-prefix",
            )
    for label in ["bdd", "bdd2"]:
        d = root / (mode + "-" + label)
        for row in get(d / "all.json"):
            k = row["key"]
            require(
                row["model"] == get(root / (mode + "-sat") / k / "row.json")["model"],
                "BDD query",
            )
            answers = solver(d / k)
            add(k, answers["saved"], label)
    return {
        "outcomes": Counter(outcomes.values()),
        "after_primary": {
            k: {"result": outcomes[k], "support": methods.get(k, [])}
            for k in sorted(primary)
            if primary[k]["saved"] == "unknown"
        },
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("raw", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    result = aggregate(args.root)
    result["filters"] = filter_controls(args.raw)
    result["downstream_schema"] = get(args.raw / "schema/downstream.json")
    require(
        result["downstream_schema"]["typed-strict"]["n"] == 28
        and result["downstream_schema"]["original-strict"]["n"] == 6,
        "schema subset",
    )
    result["additional_save_search"] = supplement(args.root)
    result["shorter_horizons"] = extended(args.root)
    result["paired_output"] = impact_summary(args.raw)
    typed_input = get(args.raw / "type-input/verified.json")
    types = {(r["mode"], r["key"]): r["result"] for r in result["typed"]["rows"]}
    require(len(typed_input) == 30, "type hypotheses")
    statuses = Counter()
    for k, projection in typed_input.items():
        a, b = types["layout", k], types["both", k]
        if projection == "projected":
            proof = get(args.raw / "type-input" / k / "checked.json")
            for mode in ["layout", "both"]:
                require(
                    digest(args.root / "equiv" / mode / k / "model.smv") == proof[mode],
                    "type model",
                )
            require(
                proof["input"] == digest(args.raw / "type-input" / k / "model.smv"),
                "type input",
            )
            require(not (a == "unreachable" and b == "reach"), "typed inclusion")
            status = (
                "reach"
                if b == "reach"
                else "unreachable"
                if a == "unreachable"
                else "unknown"
            )
        else:
            require(
                a == b == projection and projection in ["rejected", "unexpressed"],
                "excluded case",
            )
            status = projection
        statuses[status] += 1
    result["typed_input_by_inclusion"] = statuses
    result["before_selection"] = intervals(args.root, args.raw, result)
    probes = {}
    result["supplement"] = {}
    for mode in ["watch", "strict"]:
        result["supplement"][mode], probes[mode] = phase_report(args.root, mode)
    require(probes["watch"].keys() == probes["strict"].keys(), "key change")
    result["supplement"]["saved_after_additional_search"] = {
        mode: combined_saves(args.root, mode, answers)
        for mode, answers in probes.items()
    }
    result["supplement"]["comparisons"] = {
        q: Counter(
            probes["watch"][k][q] + " / " + probes["strict"][k][q]
            for k in probes["watch"]
        )
        for q in ["saved", "resolved_attempt", "empty_before", "unresolved_before"]
    }
    for label in ["objects", "members", "typed"]:
        print(label, result[label]["pairs"])
    print(result["before_selection"], result["supplement"]["comparisons"])
    write(args.out, result)


if __name__ == "__main__":
    main()
