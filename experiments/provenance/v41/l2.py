"""Check compiled receipt-qualified L2 against the frozen synthetic order controls."""

import argparse
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v35"))
import design35
from measure import PIN, assess, digest, named, paths, read, recipes, require, write


def supplemental(root, audit):
    for med in ["artifact", "cache", "cross"]:
        data = design35.render(med, "pull_request", "write", "blue", False, False)
        data[-1] = (
            data[-1].split("      - run: echo warm > note.txt")[0]
            + "      - run: make\n      - run: cat answer.txt\n"
        )
        folder = root / "indirect" / med
        if not audit:
            folder.mkdir(parents=True)
        items = []
        for i, body in enumerate(data):
            path = folder / f"{i}.yml"
            if not audit:
                path.write_text(body)
            require(path.read_text() == body, "indirect source")
            items.append(path)
        yield "indirect-" + med, items, 2, "indirect"


def one(a, entry):
    k, files, step, expected = entry
    result = {}
    for mode in ["free", "off"]:
        dest = a.dest / k / mode
        model = dest / "model.smv"
        if not a.audit:
            dest.mkdir(parents=True)
            cmd = [
                a.binary.resolve(),
                "compile",
                *[p.name for p in files],
                "--trace-lineage",
                "object_0:color.txt",
                "--lineage-receipt",
                "1:0",
                "--l2-site",
                f"1:{step}",
                "--trace-write-scope",
                "contents",
                "--opaque-flow",
                "per-output",
                "--output",
                model.resolve(),
            ]
            if mode == "off":
                cmd.append("--no-opaque-reads")
            with (dest / "compile.log").open("xb") as f:
                subprocess.run(cmd, cwd=files[0].parent, stdout=f, stderr=f, check=True)
        mapping = dest / "model.smv.map.json"
        m = read(mapping)
        t = m["l2_target"]
        require(
            m["primary_property"] == "no_l2_target"
            and m["properties"]["no_l2_target"] == "AG !l2_target"
            and m["lineage"]["require_untrusted"]
            and t["opaque_reads_allowed"] == (mode == "free"),
            "policy",
        )
        [e] = m["member_receipts"]
        [reader] = m["received_reads"]["explicit"]
        [site] = [u for u in m["use_sites"] if u["symbol"] == t["site"]]
        require(
            e["step"] == 0
            and e["job"] == site["job"] == 1
            and e["relative_path"] == "color.txt"
            and site["step"] == step
            and t["scope"] == "contents"
            and not t["initial_inventory"],
            "location",
        )
        live = f"({e['received']} & outcome_j1_s{step} = v73756363657373)"
        reference = f"({e['untrusted']} & {reader['member_privileged_untrusted_read']} & {site['scoped_write']['contents']})"
        q = {
            "initial": "TRUE",
            "live": live,
            "l2": "l2_target",
            "different": f"(l2_target xor {reference})",
        }
        answers = {}
        for method in ["sat", "backward"]:
            d = dest / method
            if not a.audit:
                d.mkdir()
                write(d / "row.json", named.check(d, model, q, method, 24, 120, True))
            recipes.parse(
                (d / "commands").read_text(),
                q.keys(),
                24 if method == "sat" else 0,
                True,
            )
            answers[method] = assess.verify_direct(d, model, q, True)
        result[mode] = {
            "answers": answers,
            "model": digest(model),
            "mapping": digest(mapping),
        }
    verdict = []
    for mode in ["free", "off"]:
        sat, bdd = [result[mode]["answers"][m] for m in ["sat", "backward"]]
        require(
            sat == bdd
            and sat["initial"] == sat["live"] == "reach"
            and sat["different"] == "unreachable",
            "prerequisites " + k,
        )
        verdict.append(sat["l2"])
    verdict = {
        ("reach", "reach"): "independent",
        ("reach", "unreachable"): "indirect",
        ("unreachable", "unreachable"): "absent",
    }.get(tuple(verdict), "unknown")
    print(k, verdict, flush=True)
    return {"result": verdict, "expected": expected, "rows": result}


def main(a):
    if not a.audit:
        a.dest.mkdir()
        design35.main(a.root)
    require(digest(a.root / "plan.json") == PIN, "protocol")
    work = [
        (
            k,
            paths(a, r),
            1 if r["inline"] else 2,
            "independent" if r["expect"]["l2"] == "reach" else "absent",
        )
        for k, r in read(a.root / "plan.json").items()
    ]
    work += list(supplemental(a.root, a.audit))
    require(len(work) == 99, "size")
    with ThreadPoolExecutor(2) as pool:
        rows = dict(
            zip(
                [r[0] for r in work],
                pool.map(lambda row: one(a, row), work),
                strict=True,
            )
        )
    totals = {
        "sources": len(rows),
        "models": 2 * len(rows),
        "queries_per_method": 8 * len(rows),
        "results": Counter(r["result"] for r in rows.values()),
        "differences": [k for k, r in rows.items() if r["result"] != r["expected"]],
    }
    for name, body in [("rows", rows), ("summary", totals)]:
        filename = a.dest / (name + ".json")
        if not a.audit:
            write(filename, body)
        require(read(filename) == body, "audit")
    print(totals)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for arg in ["binary", "root", "dest"]:
        p.add_argument(arg, type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
