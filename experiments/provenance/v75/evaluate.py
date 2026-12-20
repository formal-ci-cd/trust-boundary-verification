"""Recount planned rows, actual invocations and observation gaps separately."""

from collections import Counter, defaultdict
from pathlib import Path
import re, sys
from check import PIN, FOLLOW, SOLVER, read, require, store, sha
from disjoint import CONTROL
from checker16 import decode


def emit(p, o):
    if not p.exists():
        store(p, o)
    require(read(p) == o, "summary " + p.name)


def old(d, k, binary):
    base = d / ("grid" + k)
    info = read(base / "summary.json")
    require(info["binary"] == binary, "executable")
    rows = read(base / "rows.json")
    counts = Counter()
    total = 0
    for key, row in rows.items():
        sa, bb = row["sat"], row["backward"]
        require(not any(r["timeout"] or r["exit"] for r in [sa, bb]), "unknown")
        q = sa["answers"]
        require(
            q == bb["answers"]
            and q["initial"] == "reach"
            and set(q.values()) <= {"reach", "unreachable"},
            "methods",
        )
        total += len(q)
        counts[key.rsplit("/", 1)[0]] += q["l2"] == "reach"
    if k == "49":
        require(
            info["plan"] == sha(d / "input49/plan.json")
            and len(rows) == 4096
            and all(
                not item["mismatches"]
                for v in info["variants"].values()
                for item in v.values()
            ),
            "grid49",
        )
    else:
        require(
            info["solver"] == SOLVER and not info["mismatch"] and len(rows) == 2048,
            "grid56",
        )
    return dict(
        inputs=len(rows),
        distinct_smv=len(set(r["model"] for r in rows.values())),
        predicates_per_method=total,
        l2=counts,
        table=sha(base / "rows.json"),
        summary=sha(base / "summary.json"),
    )


def paired(d):
    folder = d / "policy"
    pairs = read(folder / "records.json")
    seen = {}
    totals = Counter()
    for record in pairs:
        p = folder / record["key"]
        require(sha(p / "model.smv") == record["model"], "pair")
        for method in ["bdd", "sat"]:
            q = p / method
            meta = read(q / "result.json")
            for field, path in [
                ("log", "result.log"),
                ("commands", "commands"),
                ("model", "q.smv"),
            ]:
                require(sha(q / path) == meta[field], "pair evidence")
            names = re.findall(
                r"^echo BEGIN_(\w+)_V16$", (q / "commands").read_text(), re.M
            )
            ans = decode(
                (q / "result.log").read_text(errors="replace"), names, meta["status"]
            )
            require(
                not meta["status"]
                and set(ans.values()) <= {"reach", "unreachable"}
                and ans == meta["answers"] == record["sat"] == record["bdd"],
                "pair decode",
            )
        key = tuple(
            tuple(
                sorted(
                    (f.name, sha(f))
                    for f in (p / label).iterdir()
                    if f.suffix == ".yml" or f.name == "scenario.json"
                )
            )
            for label in ("a", "b")
        )
        require(
            ans["initial"] == ans["complete"] == "reach"
            and record["reference_difference"] == (ans["effect"] == "reach"),
            "nonvacuity",
        )
        if key in seen:
            require(seen[key] == ans, "duplicate")
            continue
        seen[key] = ans
        totals.update(name for name, v in ans.items() if v == "reach")
    require(len(seen) == 92 and len(pairs) == 96, "deduplication")
    return dict(
        pairs=len(pairs),
        unique=len(seen),
        positive=totals,
        table=sha(folder / "records.json"),
    )


def new(d, src, name, pin, binary):
    trial = d / name
    plan = read(d / src / "plan.json")
    results = read(trial / "results.json")
    require(
        results["solver"] == SOLVER
        and results["binary"] == binary
        and results["plan"] == pin == sha(d / src / "plan.json"),
        "pin",
    )
    owners = results["owners"]
    rows = results["rows"]
    require(
        plan.keys() == owners.keys() and set(owners.values()) == rows.keys(), "cohort"
    )
    selected = defaultdict(Counter)
    score = Counter()
    groups = defaultdict(list)
    terms = Counter()
    differences = []
    details = {}
    for row in rows.values():
        require(
            row["status"] in ("target", "coverage")
            and row["sat"] == row["backward"]
            and set(row["sat"].values()) <= {"reach", "unreachable"},
            "answers",
        )
        terms.update(row["sat"].keys())
    for key, spec in plan.items():
        row = rows[owners[key]]
        a = row["sat"]
        require(
            a["initial"] == "reach"
            and a.get("broken_chain", "unreachable")
            == a.get("without_binding", "unreachable")
            == a.get("tail_executed", "unreachable")
            == "unreachable",
            "invariants",
        )
        if "l2" in a:
            require(
                a["received"] == a["transfer"], "member vs whole in one-member case"
            )
        c = spec["spec"]
        group = spec["family"] + "/" + ("sym" if spec["symbolic"] else "concrete")
        if name == "disjoint":
            group = (
                key.split("-")[0]
                + "/"
                + key.split("-")[-1]
                + "/"
                + group.split("/")[-1]
            )
        z = selected[group]
        z["rows"] += 1
        z[row["status"]] += 1
        z["transfer"] += a["transfer"] == "reach"
        z["l2"] += a.get("l2") == "reach"
        expected = dict(spec["expected"], transfer=spec["expected"]["received"])
        mismatches = [
            t for t, v in expected.items() if t in a and (a[t] == "reach") != v
        ]
        if mismatches:
            differences.append(dict(key=key, terms=mismatches))
            z["different_rows"] += 1
        score["unexpressible_l2"] += int("l2" not in a)
        score["expected_positive_without_l2"] += int("l2" not in a and expected["l2"])
        score["different_terms"] += len(mismatches)
        score["checked_terms"] += sum(t in a for t in expected)
        groups[(spec["sha"], c["allow"], spec["symbolic"])].append((key, expected, a))
        details[key] = a
    # Several concrete valuations can be the same input after abstraction.
    for group in groups.values():
        first = group[0][2]
        require(
            all(r[2] == first for r in group), "different answers for identical input"
        )
        if any(i["transfer"] for _, i, _ in group) != (first["transfer"] == "reach"):
            score["existential_transfer_differences"] += 1
        if "l2" in first and any(i["l2"] for _, i, _ in group) != (
            first["l2"] == "reach"
        ):
            score["existential_l2_differences"] += 1
    score["different_rows"] = len(differences)
    return dict(
        conditions=len(plan),
        files=len(set(p["sha"] for p in plan.values())),
        flagged_inputs=len(groups),
        invocations=len(rows),
        distinct_checked_smv=len(set(r["model"] for r in rows.values())),
        solver_answers_per_method=sum(terms.values()),
        table=sha(trial / "results.json"),
        groups=selected,
        terms=terms,
        comparison=score,
        differences=differences,
    ), details


def contrast(d, base, extra):
    summary = Counter()
    p = read(d / "follow/plan.json")
    for k, q in extra.items():
        earlier = base[k]
        require(
            (d / "follow" / (k + ".yml"))
            .read_bytes()
            .startswith((d / "input75" / (k + ".yml")).read_bytes()),
            "tail source",
        )
        require(
            q["tail_executed"] == "unreachable"
            and all(q[t] == v for t, v in earlier.items()),
            "shared answers",
        )
        summary["shared_queries"] += len(earlier)
        if "l2" not in earlier:
            summary["new_l2_binding"] += 1
            summary["new_l2_reach"] += q["l2"] == "reach"
            if q["l2"] == "reach":
                require(p[k]["spec"]["allow"], "unknown read prohibited")
        else:
            summary["retained_l2_binding"] += 1
    return summary


def witness(d):
    key = "cache-step-fixed-pr-contents-keep-direct-ok-blue-red-sym-prefix"
    root = d / "disjoint" / key
    names = [
        "pc_j1",
        "pc_j0",
        "path_ready_j1_s1",
        "object_0",
        "member_receipt_0",
        "member_receipt_0_untrusted",
        "received_member_explicit_privileged_2",
        "observed_use_2_write_contents",
        "l2_target",
    ]
    # The l2-only cone omits the raw receipt flag. Ask for all fields in one state.
    from check import named, assess, recipes

    terms = {"initial": "TRUE", "joint": "(" + " & ".join(names[2:]) + ")"}
    for method in ["backward", "sat"]:
        dest = d / ("witness-" + method)
        if not dest.exists():
            dest.mkdir()
            store(
                dest / "row.json",
                named.check(dest, root / "target.smv", terms, method, 32, 90, True),
            )
        recipes.parse(
            (dest / "commands").read_text(),
            terms.keys(),
            32 if method == "sat" else 0,
            True,
        )
        reply = assess.verify_direct(dest, root / "target.smv", terms, True)
        require(reply == {"initial": "reach", "joint": "reach"}, "joint proof")
    log = d / "witness-backward/result.log"
    w = log.read_text().split("BEGIN_joint_V16")[1].split("END_joint_V16")[0]
    states = []
    last = {}
    for text in re.split(r"-> State: [0-9.]+ <-", w)[1:]:
        delta = {
            k: v for k, v in re.findall(r"^\s*(\w+) = (\S+)", text, re.M) if k in names
        }
        states.append(delta)
        last.update(delta)
    require(all(last[k] == "TRUE" for k in names[2:]), "trace fields")
    return dict(
        key=key,
        log=sha(log),
        model=sha(root / "target.smv"),
        deltas=states,
    )


def main(d):
    binary = read(d / "grid75/results.json")["binary"]
    base, answers = new(d, "input75", "grid75", PIN, binary)
    follow, extra = new(d, "follow", "extended", FOLLOW, binary)
    control, _ = new(d, "negative", "disjoint", CONTROL, binary)
    data = dict(
        binary=binary,
        solver=SOLVER,
        prior49=old(d, "49", binary),
        prior56=old(d, "56", binary),
        pair=paired(d),
        base=base,
        observer=follow,
        observer_delta=contrast(d, answers, extra),
        disjoint=control,
    )
    emit(d / "summary.json", data)
    emit(d / "witness.json", witness(d))
    for x in [base, follow, control]:
        print(x["conditions"], x["invocations"], x["comparison"])
    print(data["observer_delta"])


if __name__ == "__main__":
    main(Path(sys.argv[1]))
