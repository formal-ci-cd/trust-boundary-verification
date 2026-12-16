"""Only evaluate the intended prefix of synthetic chains, without changing any YAML."""

import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from study import PIN, check, read, run_process, sha, solve


def blocked(name):
    word, cut, *_ = name.split("-")
    s = int(cut)
    return word.index("C", s) if s and "C" in word[s:] else None


def run(binary, d, files, pos, current):
    d.mkdir()
    for f, text in files.items():
        check(f in {"0.yml", "1.yml", "scenario.json"}, "input name")
        (d / f).write_text(text)
    cmd = [
        binary,
        "compile",
        "0.yml",
        "1.yml",
        "--scenario",
        "scenario.json",
        "--trace-lineage",
        "object_0:item.txt",
        "--trace-write-scope",
        "contents",
        "--output",
        "model.smv",
    ]
    if not current:
        cmd += ["--cache-policy", "github-historical-2025"]
    meta = run_process(cmd, d, d / "compile.log")
    check(meta["exit"] == 0, "compile")
    m = read(d / "model.smv.map.json")
    ids = {j["id"]: i for i, j in enumerate(m["ir"]["jobs"])}
    dest = ids[f"task{pos}"]
    check(m["ir"]["jobs"][dest]["run"] == 1, "wrong run")
    history = []
    for i in range(pos + 1):
        [obj] = [
            o
            for o in m["objects"]
            if o["job"] == ids[f"task{i}"] and o["name"] == "piece-" + str(i)
        ]
        [rec] = [
            r["received"]
            for r in m["member_receipts"]
            if r["object"] == obj["id"]
            and r["job"] == ids[f"task{i + 1}"]
            and r["destination"] == "/workspace/store/item.txt"
        ]
        if i < pos:
            history.extend([obj["id"], rec])
    check(obj["cache"] and len(history) == 2 * pos and obj["step"] == 1, "first restricted save")
    prefix = " & ".join(history + [f"outcome_j{dest}_s1 = v73756363657373"])
    q = {
        "prefix": prefix,
        "created": obj["id"],
        "received": rec,
        "through": "test_prefix & test_created & test_received",
    }
    model = (
        (d / "model.smv").read_text()
        + "\nDEFINE\n"
        + "".join("  test_" + k + " := " + v + ";\n" for k, v in q.items())
    )
    (d / "test.smv").write_text(model)
    answer = solve(d, "bdd", list(q))
    expected = {
        "prefix": True,
        "created": not current,
        "received": not current,
        "through": not current,
    }
    return {
        "input": {f: sha(d / f) for f in files},
        "compile": meta,
        "smv": sha(d / "model.smv"),
        "query": sha(d / "test.smv"),
        "solver": answer,
        "expected": expected,
        "status": "unknown"
        if "answers" not in answer
        else "match"
        if answer["answers"] == expected
        else "mismatch",
    }


def main(binary, design, d):
    check(sha(design) == PIN, "changed")
    inputs = read(design)
    cases = [key for key in inputs if blocked(key) is not None]
    check(len(cases) == 72, "count")
    d.mkdir()

    def one(key):
        place = d / key
        place.mkdir()
        results = {
            side + "-" + version: run(
                binary,
                place / (side + "-" + version),
                inputs[key][side],
                blocked(key),
                version == "current",
            )
            for side in ("a", "b")
            for version in ("current", "historical")
        }
        return {"key": key, "idx": blocked(key), "answers": results}

    with ThreadPoolExecutor(3) as pool, (d / "reports.jsonl").open("w") as out:
        for row in pool.map(one, cases):
            print(json.dumps(row), file=out, flush=True)
    print(
        Counter(
            (k, v["status"])
            for line in (d / "reports.jsonl").read_text().splitlines()
            for k, v in json.loads(line)["answers"].items()
        )
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]), Path(sys.argv[3]))
