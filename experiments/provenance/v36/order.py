"""Compare two deliveries of one inert value. Never execute the workflow."""

import argparse
import subprocess
import sys
from collections import Counter
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v18"))
import assess
import named
import recipes
from cohort import digest, read, require, write

PIN = "a5b05591e1d5dd51e93236715b6603ef42638c35ee9f6edf67e740c6a0f6b020"


def design(root):
    root.mkdir()
    plan = {}
    for kind, event, right, first_read in product(
        ("cache", "same", "left", "right"),
        ("push", "pull_request"),
        ("read", "write"),
        (True, False),
    ):
        ident = f"{kind}-{event}-{right}-{int(first_read)}"
        save = (
            "actions/cache/save@v4" if kind == "cache" else "actions/upload-artifact@v4"
        )
        load = (
            "actions/cache/restore@v4"
            if kind == "cache"
            else "actions/download-artifact@v4"
        )
        key = "key" if kind == "cache" else "name"
        source = "store" if kind == "cache" else "store/color.txt"
        later = "extra" if kind in ("left", "right") else "store"
        target = "extra" if kind == "right" else "store"
        earlier = "extra" if target == "extra" and first_read else "store"
        if earlier == "extra":
            later = "store"
        body = f"""on: {event}
jobs:
  a:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - run: |
          mkdir -p store
          echo blue > store/color.txt
      - uses: {save}
        with: {{{key}: color, path: {source}}}
  b:
    needs: a
    runs-on: ubuntu-latest
    permissions:
      contents: {right}
    steps:
"""
        seq = [("receive", earlier), ("receive", later)]
        seq.insert(1 if first_read else 2, ("read", target))
        ws = {}
        receipts = []
        for step, (op, path) in enumerate(seq):
            if op == "read":
                last = ws[path]
                body += f"      - run: cat {path}/color.txt\n"
            else:
                ws[path] = step
                receipts.append(step)
                body += f"      - uses: {load}\n        with: {{{key}: color, path: {path}}}\n"
        p = root / (ident + ".yml")
        p.write_text(body)
        expected = {}
        for route in ["any", *map(str, receipts)]:
            origin = event == "pull_request" and route in ("any", str(last))
            expected[route] = {
                "initial": True,
                "both": True,
                "live": True,
                "origin": origin,
                "l2": origin and right == "write",
            }
        plan[ident] = {"sha": digest(p), "last": last, "expected": expected}
    require(
        len(plan) == len({c["sha"] for c in plan.values()}) == 32, "duplicate input"
    )
    write(root / "plan.json", plan)
    print(digest(root / "plan.json"))


def check_projection(model, other):
    """Only clear the seed on a direct delivery at the other location."""
    plain = model.parent.parent / "any/model.smv"
    tag = "lineage_object_0_member_v636f6c6f722e747874_present"
    state = "lineage_file_j1_v" + other["destination"].encode().hex() + "_shared"
    label = f"pc_j1 = s{other['step']})"
    active = False
    changes = 0
    for before, after in zip(
        plain.read_text().splitlines(), model.read_text().splitlines(), strict=True
    ):
        if before.startswith("  next("):
            active = before == f"  next({state}) := case"
        if before == "  esac;":
            active = False
        if before != after:
            require(
                active
                and label in before
                and before.endswith(" : " + tag + ";")
                and after == before.removesuffix(tag + ";") + "FALSE;",
                "projection changed",
            )
            changes += 1
    require(changes > 0, "no route change")


def evaluate(a, key, case, route):
    src = a.root / (key + ".yml")
    d = a.out / key / route
    model = d / "model.smv"
    if not a.audit:
        d.mkdir(parents=True)
        cmd = [
            a.binary.resolve(),
            "compile",
            src.name,
            "--output",
            model.resolve(),
            "--track-received-paths",
            "--trace-lineage",
            "object_0:color.txt",
            "--lineage-require-untrusted",
            "--trace-write-scope",
            "contents",
        ]
        if route != "any":
            cmd += ["--lineage-receipt", "1:" + route]
        with (d / "compile.log").open("xb") as log:
            subprocess.run(cmd, cwd=a.root, stdout=log, stderr=log, check=True)
    m = read(d / "model.smv.map.json")
    entries = m["member_receipts"]
    require(
        len(entries) == 2
        and {str(e["step"]) for e in entries} == set(case["expected"]) - {"any"}
        and all(
            e["object"] == "object_0"
            and e["job"] == 1
            and e["relative_path"] == "color.txt"
            for e in entries
        ),
        "receipts",
    )
    via = m["lineage"].get("via_receipt")
    if route == "any":
        require(via is None, "unexpected via")
    else:
        [chosen] = [e for e in entries if str(e["step"]) == route]
        [other] = [e for e in entries if str(e["step"]) != route]
        check_projection(model, other)
        require(
            via
            and set(via) == {"job", "step", "object", "relative_path", "destination"}
            and all(v == chosen[k] for k, v in via.items()),
            "selected receipt",
        )
    [r] = m["received_reads"]["explicit"]
    [s] = [v for v in m["use_sites"] if v["symbol"] == r["site"]]
    require(
        s["job"] == 1
        and not m["received_reads"]["opaque"]
        and m["lineage"]["require_untrusted"],
        "reader",
    )
    both = "(" + " & ".join(e["received"] for e in entries) + ")"
    live = f"({both} & pc_j1 = done & outcome_j1_s{s['step']} = v73756363657373)"
    terms = {
        "initial": "TRUE",
        "both": both,
        "live": live,
        "origin": f"({live} & {r['member_read']})",
        "l2": f"({live} & {r['member_privileged_untrusted_read']} & {s['scoped_write']['contents']})",
    }
    row = {
        "model": digest(model),
        "map": digest(d / "model.smv.map.json"),
        "diagnostics": sorted({x["code"] for x in m["ir"]["diagnostics"]}),
    }
    for method in ("sat", "backward"):
        path = d / method
        if not a.audit:
            path.mkdir()
            write(
                path / "row.json",
                named.check(path, model, terms, method, 24, 120, True),
            )
        recipes.parse(
            (path / "commands").read_text(),
            terms.keys(),
            24 if method == "sat" else 0,
            True,
        )
        row[method] = assess.verify_direct(path, model, terms, True)
    return row


def main(a):
    if not a.binary:
        return design(a.root)
    require(digest(a.root / "plan.json") == PIN, "plan")
    if not a.audit:
        a.out.mkdir()
    hits = Counter()
    rows = {}
    diffs = []
    for k, c in read(a.root / "plan.json").items():
        require(digest(a.root / (k + ".yml")) == c["sha"], "source")
        for index, route in enumerate(["any", *sorted(set(c["expected"]) - {"any"})]):
            if a.original and route != "any":
                continue
            item = evaluate(a, k, c, route)
            rows[k + "/" + route] = item
            for prop, val in c["expected"][route].items():
                expected = "reach" if val else "unreachable"
                for solver in ("sat", "backward"):
                    if item[solver][prop] != expected:
                        diffs.append(
                            [k, route, prop, solver, expected, item[solver][prop]]
                        )
                if item["sat"][prop] == item["backward"][prop] == "reach":
                    hits[f"{index}_{prop}"] += 1
        print(k, flush=True)
    if not a.audit:
        write(a.out / "rows.json", rows)
    require(rows == read(a.out / "rows.json"), "rows")
    if a.previous:
        prev = read(a.previous / "rows.json")
        require(
            len(prev) == 32
            and prev == {k: r for k, r in rows.items() if k.endswith("/any")},
            "unfiltered reference",
        )
    result = {
        "design": PIN,
        "models": len(rows),
        "answers_per_solver": len(rows) * 5,
        "reached": hits,
        "differences": diffs,
        "previous_compared": 32 if a.previous else 0,
    }
    if not a.audit:
        write(a.out / "results.json", result)
    require(result == read(a.out / "results.json"), "totals")
    print(result)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    for x in ("binary", "out", "previous"):
        p.add_argument("--" + x, type=Path)
    p.add_argument("--original", action="store_true")
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
