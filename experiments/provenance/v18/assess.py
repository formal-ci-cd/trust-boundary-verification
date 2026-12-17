"""Reconstruct accepted observations from raw checks. Never infer absence from prefix search."""

import argparse
import re
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import availability
import named
import order
import prefix
import replay_audit
import strengthen
from cohort import digest, read, require, write


def update(record, values, label):
    for k, answer in values.items():
        if k == "initial" or answer == "unknown":
            continue
        require(k in record and answer in ("reach", "unreachable"), label)
        cell = record[k]
        require(cell["answer"] in ("unknown", answer), f"conflict {label} {k}")
        cell["answer"] = answer
        require(label not in cell["sources"], "duplicate")
        cell["sources"].append(label)


def verify_direct(d, base, terms, is_named, details=None):
    r = read(d / (details or ("row.json" if is_named else "final.json")))
    require(
        digest(d / "q.smv") == r["model"]
        and digest(d / "result.log") == r["log"]
        and digest(base) == r["base"],
        "direct hash",
    )
    code = base.read_text().split("\nCTLSPEC ")[0]
    if not is_named and not r.get("single"):
        code += "\n"
    keys = re.findall(
        r"^echo BEGIN_(\w+)_V16$", (d / "commands").read_text(), re.MULTILINE
    )
    require(
        keys and keys[0] == "initial" and len(set(keys)) == len(keys), "direct windows"
    )
    expected = (
        code + "\nDEFINE\n" + "".join(f"  v16_{k} := {terms[k]};\n" for k in keys)
    )
    require(expected == (d / "q.smv").read_text(), "direct model drift " + str(d))
    text = (d / "result.log").read_text(errors="replace")
    status = r["exit"] or r["timeout"] if is_named else r["status"]
    if is_named or r.get("single"):
        require(digest(d / "commands") == r["commands"], "direct commands")
    answer = named.decode(text, keys, status)
    require(answer == r["answers"], "direct answer")
    if any(v != "unknown" for v in answer.values()):
        require(
            answer["initial"] == "reach"
            and not re.search(
                "not well typed|unknown command|cannot assign", text, re.IGNORECASE
            ),
            "diagnostic",
        )
        for name, v in answer.items():
            if v == "reach":
                body = text.split(f"BEGIN_{name}_V16")[1].split(f"END_{name}_V16")[0]
                require("-> State:" in body, "no trace")
    return answer


def verify_prefix(d, base, terms, key, m, case):
    row = read(d / "record.json")
    require(row["key"] == key and row["base"] == digest(base), key)
    code = base.read_text()
    options = (
        [(row["horizon"], ())]
        if row.get("horizon")
        else prefix.schedules(m, code, case)
    )
    require(len(options) == row["schedules"], "schedule count")
    depths = dict.fromkeys(terms, None)
    for i, attempt in enumerate(row["attempts"]):
        q = d / str(i)
        require(read(q / "result.json") == attempt, "record drift")
        k, order = options[i]
        require(attempt["bound"] == k and tuple(attempt["order"]) == order, "order")
        for path, field in [
            ("prefix.smv", "model"),
            ("result.log", "log"),
            ("commands", "commands"),
        ]:
            require(digest(q / path) == attempt[field], "prefix hash")
        need = {n: v for n, v in terms.items() if depths[n] is None}
        require(
            (q / "prefix.smv").read_text() == prefix.compose(code, need, order)
            and (q / "commands").read_text() == prefix.request(need, k),
            "trial changed",
        )
        ans = prefix.decode(
            (q / "result.log").read_text(errors="replace"),
            need,
            k,
            not attempt["exit"] and not attempt["timeout"],
        )
        require(ans == attempt["depths"], "witness parsing")
        depths.update(ans)
    require(depths == row["results"], "prefix aggregation")
    return {
        n: "reach" if depth is not None else "unknown" for n, depth in depths.items()
    }


def collect(root, is_named, raw, prefixes, partial, replays=(), proofs=()):
    a = SimpleNamespace(named=is_named, root=root)
    if is_named:
        keys = read(root / "plan.json")
        require(len(keys) == 177, "named denominator")
    else:
        a.index = {mode + "/" + r["key"]: r for mode, r in availability.tasks(root)}
        keys = a.index
    out = {}
    rejected = []
    for key in keys:
        if is_named:
            f = root / key / "row.json"
            if partial and not f.exists():
                continue
            r = read(f)
            require(r["case"] == keys[key] and r["key"] == key, "case")
            if r["status"] == "rejected":
                rejected.append(key)
                continue
        src, m, case, terms = prefix.base_data(a, key)
        terms.pop("initial", None)
        info = {q: {"answer": "unknown", "sources": []} for q in terms}
        for batch in raw:
            d = batch / key
            if not (d / ("row.json" if is_named else "final.json")).exists():
                continue
            direct = verify_direct(
                d, src / "model.smv", {"initial": "TRUE", **terms}, is_named
            )
            update(info, direct, batch.name)
        for folder in prefixes:
            d = folder / key
            if not (d / "record.json").exists():
                continue
            extra = verify_prefix(d, src / "model.smv", terms, key, m, case)
            update(info, extra, folder.name)
        for folder in replays:
            d = folder / key
            if not (d / "record.json").exists():
                continue
            proved = replay_audit.evidence(d, src / "model.smv", key, m, case, terms)
            update(info, proved, folder.name)
        for folder in proofs:
            d = folder / key
            if not (d / "record.json").exists():
                continue
            if is_named:
                result = read(d / "record.json")
                evidence = read(d / "check.json")
                expr, targets = order.construct(m, case, result["goal"])
                check = verify_direct(
                    d, src / "model.smv", expr, True, details="check.json"
                )
                require(
                    result["key"] == key
                    and result["goal"] in ("self-order", "absent")
                    and result["base"] == evidence["base"]
                    and evidence["terms"] == expr,
                    "order inputs",
                )
                expected = (
                    targets if check["earlier_or_observation"] == "unreachable" else []
                )
                require(result["proven"] == expected, "order conclusion")
                update(info, dict.fromkeys(expected, "unreachable"), folder.name)
                continue
            result = read(d / "record.json")
            evidence = read(d / "check.json")
            plan = read(folder / "plan.json")
            goal = result["goal"]
            require(
                goal == plan["goal"] and result["key"] == key and key in plan["keys"],
                key,
            )
            expr, targets = strengthen.stronger(m, key.split("/")[0], goal)
            check = verify_direct(
                d, src / "model.smv", expr, True, details="check.json"
            )
            require(
                evidence["terms"] == expr and result["base"] == evidence["base"],
                "proof drift",
            )
            expected = targets if check["strengthened"] == "unreachable" else []
            require(result["proven"] == expected, "unsupported proof")
            update(info, dict.fromkeys(expected, "unreachable"), folder.name)
        out[key] = info
    return out, rejected


def counts(group):
    return {
        q: Counter(r[q]["answer"] if q in r else "unexpressed" for r in group)
        for q in sorted({q for r in group for q in r})
    }


def main(a):
    rows, refused = collect(
        a.root, a.named, a.raw, a.prefixes, a.partial, a.replays, a.proofs
    )
    a.dest.mkdir()
    write(a.dest / "cells.json", rows)
    if a.named:
        plan = read(a.root / "plan.json")
        groups = {
            g: [r for key, r in rows.items() if plan[key]["folder"].startswith(g)]
            for g in ("original", "typed")
        }
    else:
        groups = {
            mode: [r for key, r in rows.items() if key.startswith(mode + "/")]
            for mode in ("free", "off")
        }
    stats = {
        "total": len(rows),
        "rejected": len(refused),
        "counts": {k: counts(v) for k, v in groups.items()},
    }
    write(a.dest / "summary.json", stats)
    print(stats)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("dest", type=Path)
    p.add_argument("--named", action="store_true")
    p.add_argument("--proofs", type=Path, nargs="+", default=[])
    p.add_argument("--replays", type=Path, nargs="+", default=[])
    p.add_argument("--partial", action="store_true")
    p.add_argument("--raw", type=Path, nargs="+", required=True)
    p.add_argument("--prefixes", type=Path, nargs="+", default=[])
    main(p.parse_args())
