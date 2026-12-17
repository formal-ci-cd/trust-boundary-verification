"""Prove absence only when a stronger invariant holds without new assumptions."""

import argparse
import re
from collections import defaultdict
from pathlib import Path

import availability
import named
from cohort import digest, read, require, write


def either(items):
    return "(" + " | ".join(sorted(set(items))) + ")" if items else "FALSE"


def stronger(m, mode, goal):
    terms = availability.questions(m, mode)
    target = (
        ["receipt"]
        if goal == "receipt"
        else [k for k in ("choice", "decline") if k in terms]
    )
    if goal == "explicit":
        target = ["explicit"]
    require(target, "no target")
    bad = either([terms[k] for k in target])
    if goal == "receipt":
        faults = []
        for o in m["objects"]:
            if "job" not in o or o["job"] is None:
                continue
            j, s = o["job"], o["step"]
            flags = [o["id"]]
            armed = o["id"] + "_armed"
            if armed in m["variables"]:
                flags.append(armed)
            faults.append(
                "(" + either(flags) + f" & !(outcome_j{j}_s{s} = v73756363657373))"
            )
        aux = either(faults)
    else:
        shared = defaultdict(list)
        for field in m["variables"]:
            match = re.fullmatch(r"file_j(\d+)_v[0-9a-f]+_shared", field)
            if match:
                shared[int(match[1])].append(field)
        if goal == "explicit":
            paths = {
                f"file_j{s['job']}_v" + s["file"].encode().hex() + "_shared"
                for s in m["use_sites"]
                if s["kind"] == "file-read"
            }
            require(paths and paths <= m["variables"].keys(), "unmapped file")
            aux = either(paths)
        elif goal == "blocked":
            # 固定標本 dev-352 の追加証明専用．保存できない先行物と，
            # その取得に成功しないまま有効な後続保存へ進む状態も禁止目標に含める．
            require(
                len(m["ir"]["jobs"]) == 16 and len(m["ir"]["jobs"][15]["steps"]) == 15,
                "case",
            )
            late = "(pc_j15 in {s9, s10, s11, s12, s13, s14} & !had_failure_j15 & !cancelled_j15)"
            aux = either(
                [
                    "object_3",
                    "object_14",
                    late,
                    *[field for fields in shared.values() for field in fields],
                ]
            )
        elif goal == "live":
            aux = either([field for fields in shared.values() for field in fields])
        elif goal == "previous":
            received = defaultdict(list)
            for r in m["object_receipts"]:
                received[r["job"]].append(r["received"])
            aux = either(
                [
                    f"({either(fields)} & !{either(received[j])})"
                    for j, fields in shared.items()
                ]
            )
        else:
            raise ValueError(goal)
    return {"initial": "TRUE", "strengthened": f"({bad} | {aux})"}, target


def trial(a, key, index):
    mode = key.split("/")[0]
    src = a.root / key
    info = index[key]
    require(
        digest(src / "model.smv") == info["model"]
        and digest(src / "model.smv.map.json") == info["mapping"],
        key,
    )
    target = read(src / "model.smv.map.json")
    terms, subjects = stronger(target, mode, a.goal)
    dest = a.output / key
    dest.mkdir(parents=True)
    result = named.check(
        dest, src / "model.smv", terms, "sat", a.bound, a.timeout, a.fast_exit
    )
    proven = result["answers"]["strengthened"] == "unreachable"
    row = {
        "proven": subjects if proven else [],
        "key": key,
        "goal": a.goal,
        "base": info["model"],
    }
    write(dest / "check.json", result)
    write(dest / "record.json", row)
    print(key, row["proven"], result["elapsed_ms"], flush=True)
    return row


def main(a):
    index = {mode + "/" + r["key"]: r for mode, r in availability.tasks(a.root)}
    a.output.mkdir()
    write(
        a.output / "plan.json",
        {"keys": a.keys, "goal": a.goal, "bound": a.bound, "timeout": a.timeout},
    )
    rows = [trial(a, k, index) for k in a.keys]
    write(a.output / "records.json", rows)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument(
        "goal", choices=["receipt", "live", "previous", "blocked", "explicit"]
    )
    p.add_argument("keys", nargs="+")
    p.add_argument("--timeout", type=int, default=50)
    p.add_argument("--bound", type=int, default=6)
    p.add_argument("--fast-exit", action="store_true")
    main(p.parse_args())
