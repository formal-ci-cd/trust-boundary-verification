"""Replay each pinned question, including witness, binary and log integrity checks."""

import sys
from collections import Counter
from pathlib import Path

from probe import PIN, decode, digest, load, probes, require


def audit(fixtures, out):
    require(digest(fixtures / "index.json") == PIN, "inputs")
    index = load(fixtures / "index.json")
    meta = load(out / "result.json")
    rows = meta["rows"]
    require(set(rows) == set(index) == {d.name for d in out.iterdir() if d.is_dir()}, "keys")
    count = Counter()
    rejected = []
    for k, v in rows.items():
        d = out / k
        for file, h in [
            ("main.yml", index[k]["yaml"]),
            ("scenario.json", index[k]["scenario"]),
            ("model.smv", v["model"]),
            ("test.smv", v["query"]),
            ("request", v["command"]),
            ("answer.log", v["log"]),
        ]:
            require(digest(d / file) == h, file)
        m = load(d / "model.smv.map.json")
        expected = index[k]["expected"]
        facts, q = probes(m, expected, meta["placement"])
        smv = (
            (d / "model.smv").read_text()
            + "\nDEFINE\n"
            + "".join("  test_" + key + " := (" + p + ");\n" for key, p in q.items())
        )
        require(smv == (d / "test.smv").read_text(), "formula")
        inv = "check_invar" if meta["method"] == "bdd" else "check_invar_bmc_inc -a zigzag -k 24"
        require(
            [a for a in (d / "request").read_text().splitlines() if a.startswith("check")]
            == [inv + ' -p "' + p + '"' for p in ["FALSE"] + ["!test_" + key for key in q]],
            "command",
        )
        data = (d / "answer.log").read_bytes()
        ans = {**facts, **decode(data, list(q))}
        require(
            expected == v["expected"] and ans == v["answers"] and v["ok"] == (ans == expected),
            "verdict",
        )
        missing = set(expected) - ans.keys()
        mismatch = {key for key in ans if ans[key] != expected[key]}
        require(missing == set(v["missing"]) and mismatch == set(v["diff"]), "counts")
        unsupported = any(
            x["code"] in ("action-contract", "workspace-path") for x in m["ir"]["diagnostics"]
        )
        count.update(
            {
                "inputs": 1,
                "solver": len(q),
                "structural": len(facts),
                "missing": len(missing),
                "different": len(mismatch),
                "all_match": int(v["ok"]),
                "eligible_match": int(v["ok"] and not unsupported),
                "unsupported": int(unsupported),
            }
        )
        if not v["ok"] or unsupported:
            rejected.append(k)

    def corrupt(b):
        try:
            decode(b, list(q))
        except ValueError:
            return
        raise ValueError("log corruption accepted")

    corrupt(data + b"\nTYPE ERROR\n")
    corrupt(data.replace(b"ENDV4", b""))
    corrupt(data.replace(b"test_build", b"test_other"))
    corrupt(data.replace(b"-> State:", b"no witness"))
    corrupt(data + data)
    return meta, count, rejected


def compare(fixtures, *dirs):
    reports = [audit(fixtures, d) for d in dirs]
    for d, (m, c, r) in zip(dirs, reports, strict=True):
        print(d.name, dict(c))
    a, b = reports[-2][0], reports[-1][0]
    require(
        [a["method"], b["method"]] == ["bdd", "sat"] and a["placement"] and b["placement"],
        "methods",
    )
    require(a["binary"] == b["binary"] and a["nusmv"] == b["nusmv"], "tools")
    for k, row in a["rows"].items():
        other = b["rows"][k]
        require(all(row[v] == other[v] for v in ("model", "query", "answers")), k)
    require(not reports[-1][2], "incomplete")
    print("Two methods agree, five log controls rejected per run set.")


if __name__ == "__main__":
    compare(*map(Path, sys.argv[1:]))
