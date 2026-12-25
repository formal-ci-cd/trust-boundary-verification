"""Aggregate the latest fixed translation cohort by role and missing translation mechanism."""

import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / v) for v in ("v270", "v378")]
from shapes378 import sites
from strata import best, calculate, check, digest, read


def root_reason(msg):
    for token, tag in (
        ("matrix生成Shellの有限候補", "matrix shell domain"),
        ("matrix生成Shellでの局所変数", "matrix shell language"),
        ("matrixを生成するrun step", "matrix producer"),
        ("matrixを生成するjob output", "matrix output"),
        ("matrix生成outputは直接", "matrix output expression"),
        ("matrix式の括弧", "matrix syntax"),
        ("matrix式はfromJSON", "matrix selector"),
        ("matrixを生成するoutput候補", "matrix empty output"),
        ("matrix生成outputの値", "matrix output literal"),
        ("matrix JSONの選択式", "matrix selection grammar"),
        ("matrixのjob output参照", "matrix malformed source"),
        ("matrixの各軸", "matrix axis"),
        ("matrix生成変数", "matrix local value"),
        ("matrixのキーに", "matrix key"),
        ("matrixの呼出しinput", "matrix caller"),
        ("matrix生成outputの表記", "matrix syntax"),
        ("matrix/env", "matrix value"),
        ("matrix.", "matrix field shape"),
        ("matrix", "matrix other"),
        ("外部再利用workflow", "external workflow"),
        ("jobs mapping", "jobs"),
        ("出力", "outputs"),
        ("再利用", "reusable"),
        ("上限", "limit"),
        ("不正", "invalid"),
        ("未対応", "unsupported"),
        ("未登録", "unregistered"),
        ("衝突", "conflict"),
        ("必須", "missing required"),
        ("条件式", "guard"),
        ("workflow_call", "workflow call"),
        ("permission", "permission syntax"),
        ("構文", "syntax"),
    ):
        if token in msg:
            return tag
    return "other"


def panels():
    return {
        "coverage": Counter(),
        "locations": Counter(),
        "refused_roots": Counter(),
        "refused_with_artifact": Counter(),
        "role_and_coverage": Counter(),
        "combinations": Counter(),
        "gap_and_coverage": Counter(),
        "known_roles": Counter(),
        "no_ref_gap_and_coverage": Counter(),
    }


def aggregate(store, root):
    root = root.resolve()
    persisted = read(D.parent / "v404/totals.json")
    validated = calculate(store, root)
    check(
        validated["strata"]["total"] == persisted["total"]
        and validated["binary"] == persisted["current"]
        and validated["solver"] == persisted["solver"],
        "frozen frame",
    )
    with (store / "index.csv").open() as f:
        meta = {row["key"]: row for row in csv.DictReader(f)}
    graph = read(store / "resolved.json")
    trials = read(root / "results.json")
    check(meta.keys() == graph.keys() == trials.keys(), "cohort")
    observed = defaultdict(list)
    for k, _, kind, reason in sites(graph, trials, root):
        observed[k].append((kind, reason))
    stats = {g: panels() for g in ("dev", "confirm", "all")}
    for k, group in trials.items():
        gaps = any(int(meta[k][n]) for n in ("action_gaps", "workflow_gaps"))
        arm = best(group)
        rejected = group[arm]["status"] != "flat"
        if rejected:
            d = root / k / arm
            log = d / "compile.log"
            check(digest(log) == read(d / "trial.json")["compiler_log"], "log")
            reason = root_reason(log.read_text().partition("\n")[0])
        for sel in (k.partition("-")[0], "all"):
            panel = stats[sel]
            panel["coverage"]["root"] += 1
            if rejected:
                panel["refused_roots"][reason] += 1
                panel["coverage"]["refused in all"] += 1
            if k not in observed:
                continue
            panel["coverage"]["with Artifact"] += 1
            roles = set()
            misses = Counter()
            for kind, category in observed[k]:
                roles.add("receive" if kind == "Download" else "save")
                panel["locations"][category] += 1
                if category != "mapped":
                    misses[category] += 1
            if rejected:
                panel["refused_with_artifact"][reason] += 1
                label = "refused"
            elif not misses:
                label = "complete"
            elif sum(misses.values()) == len(observed[k]):
                label = "missing"
            else:
                label = "partial"
            panel["coverage"][label] += 1
            role = "+".join(sorted(roles))
            panel["role_and_coverage"][role + "/" + label] += 1
            panel["known_roles"][role] += 1
            panel["gap_and_coverage" if gaps else "no_ref_gap_and_coverage"][label] += 1
            if misses:
                panel["combinations"][" + ".join(sorted(misses))] += 1
    return {
        "compiler": validated["binary"],
        "solver": validated["solver"],
        "counts": stats,
    }


if __name__ == "__main__":
    print(
        json.dumps(
            aggregate(Path(sys.argv[1]), Path(sys.argv[2])), sort_keys=True, indent=2
        )
    )
