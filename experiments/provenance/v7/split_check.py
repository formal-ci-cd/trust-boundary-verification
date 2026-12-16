"""Require a modeled producer and reader before measuring an individual transfer."""

import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from contracts import check, read, sha

# isort: split
from study import run_process, solve


def run(binary, folder, text, expect):
    folder.mkdir()
    (folder / "small.yml").write_text(text)
    opt = {
        "runs": [{"run": "run0", "event": "push", "base_branch": "main", "default_branch": "main"}],
        "operation_outcome": True,
        "cache_inventory_complete": True,
    }
    (folder / "opts.json").write_text(json.dumps(opt))
    p = run_process(
        [
            binary,
            "compile",
            "small.yml",
            "--scenario",
            "opts.json",
            "--trace-uses",
            "--trace-object-receipts",
            "--trace-member-receipts",
            "--output",
            "model.smv",
        ],
        folder,
        folder / "compile.log",
    )
    check(p["exit"] == 0, "compile")
    m = read(folder / "model.smv.map.json")
    row = {"input": sha(folder / "small.yml"), "model": sha(folder / "model.smv")}
    if any(d["code"] == "action-contract" for d in m["ir"]["diagnostics"]):
        return dict(**row, status="unsupported")
    jobs = {j["id"]: n for n, j in enumerate(m["ir"]["jobs"])}
    i, j = jobs["store"], jobs["fetch"]
    [save] = m["objects"]
    check(save["job"] == i and save["step"] == 1 and save["cache"] and not save["post"], "store")
    check(
        any(
            x["kind"] == "Cache" and x["restore"] and not x["save"]
            for x in m["ir"]["jobs"][j]["steps"][0]["operations"]
        ),
        "fetch",
    )
    [site] = [x for x in m["use_sites"] if x["job"] == j and x["kind"] == "file-read"]
    target = f"file_j{j}_v" + b"/workspace/out/item.txt".hex()
    check(target in m["variables"], "file")
    q = {
        "complete": f"pc_j{i} = done & pc_j{j} in {{done, failed}} & !cancelled_j{i} & !cancelled_j{j} & outcome_j{j}_s0 = v73756363657373",
        "save": save["id"],
        "receive": f"pc_j{j} = s1 & {target} & {target}_shared",
    }
    q["read"] = (
        f"test_complete & test_save & {site['content_flag']} & {site['content_value']} = v616d6265720a"
    )
    expected = {
        "complete": True,
        "save": expect["save"],
        "receive": expect["receive"],
        "read": expect["receive"],
    }
    text = (
        (folder / "model.smv").read_text()
        + "\nDEFINE\n"
        + "".join("  test_" + k + " := " + v + ";\n" for k, v in q.items())
    )
    (folder / "test.smv").write_text(text)
    answers = {engine: solve(folder, engine, list(q)) for engine in ["bdd", "sat"]}
    return dict(
        **row,
        status="match" if all(x.get("answers") == expected for x in answers.values()) else "check",
        answers=answers,
    )


def main(binary, index, d):
    check(
        sha(index) == "1ead19f0253459c57d6f3ca1b11650231b155ceda5d9ef0444a151ca2034a378", "design"
    )
    cases = read(index)
    d.mkdir()

    def classify(k):
        wd = d / k
        wd.mkdir()
        a, b = [run(binary, wd / tag, cases[k][tag], cases[k]) for tag in ["reference", "text"]]
        check(a["status"] == "match", "oracle control " + k)
        return {"key": k, "reference": a, "actual": b, "identical": a["model"] == b["model"]}

    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(classify, cases))
    (d / "results.json").write_text(json.dumps(rows, indent=2))
    print(Counter((x["actual"]["status"], x["identical"]) for x in rows))


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), *map(Path, sys.argv[2:]))
