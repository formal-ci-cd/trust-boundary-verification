"""Synthetic mutation tests for the v554 and v556 projection checks."""

import gzip
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v554"))
from check554 import atom, cohort, compile_case, ensure, fixture, sha, spec, verify

sys.path.insert(0, str(D.parent / "v556"))
from temporal556 import generate


def graph_test(compiler, solver, directory):
    [c] = [c for c in cohort() if c.name() == "parallel-success-11110"]
    raw, _ = compile_case(compiler, directory, c, fixture(c, {}))
    extra, expected, counts = spec(c)
    # Require each edge somewhere, in addition to v554's obligations at every source.
    weak = [
        f"EF ({a} & EX {b})"
        for a, b in re.findall(r"AG \((ref\d+) -> EX (ref\d+)\)", extra.decode())
    ]
    ensure(len(weak) == len(set(weak)) == counts["edges"], counts["edges"])
    extra += "".join(
        f"CTLSPEC NAME weak_{i} := {q};\n" for i, q in enumerate(weak)
    ).encode()
    expected.update(dict.fromkeys(weak, True))
    probes = {}
    for mode in ("normal", "hidden"):
        mutation = (
            b""
            if mode == "normal"
            else b"""
VAR hidden : boolean;
ASSIGN init(hidden) := FALSE;
       next(hidden) := {FALSE, TRUE};
TRANS hidden & pc_j0 = waiting & pc_j1 = waiting -> actor != 1
"""
        )
        probe, values = verify(solver, directory, raw, mutation + extra, mode)
        ensure(set(values) == set(expected), mode)
        diff = [q for q in expected if expected[q] != values[q]]
        probes[mode] = {"probe": probe, "changed": diff}
    return {"model": sha(raw), "v554": counts["queries"], "weak": len(weak), **probes}


FILES = ("a.txt", "b.txt")
MEMBER = ["object_0_member_" + atom(f) + "_present" for f in FILES]


def swap_reader(raw):
    # Change the references inside receiver updates, leaving sender and reads intact.
    pattern = (
        r"  next\((?:member_receipt_\d|file_j1_\w+)(?:_untrusted)?\) := case.*?  esac;"
    )

    def swap(match):
        return re.sub(
            "|".join(MEMBER), lambda m: MEMBER[1 - MEMBER.index(m[0])], match[0]
        )

    swapped = re.sub(pattern, swap, raw.decode(), flags=re.DOTALL).encode()
    ensure(swapped != raw, "no receiver edits")
    return swapped


def receiver_test(compiler, solver, directory):
    directory.mkdir()
    for name in ("generation.yml", "settings.json"):
        shutil.copyfile(D.parent / "v556" / name, directory / name)
    subprocess.run(
        [
            compiler,
            "compile",
            "generation.yml",
            "--scenario",
            "settings.json",
            "--output",
            "pair.smv",
        ],
        cwd=directory,
        check=True,
        stdout=subprocess.DEVNULL,
    )
    raw = (directory / "pair.smv").read_bytes()
    state, q = generate(json.loads((directory / "pair.smv.map.json").read_bytes()))
    before = json.loads((D.parent / "v556/before.json").read_bytes())
    ensure(q == before["queries"] and state == before["definitions"], "v556 changed")
    original = "DEFINE\n" + "".join(f"  {k} := {v};\n" for k, v in state.items())
    original += "CTLSPEC FALSE;\n" + "".join(f"CTLSPEC {v};\n" for v in q.values())
    defs = {"finished": "pc_j0 = done & pc_j1 = done"}
    queries = {}
    for i, (x, y) in enumerate((("a", "b"), ("b", "a"))):
        a, b = FILES[i], FILES[1 - i]
        defs["prem_" + x] = " & ".join(
            [
                "base_branch_r0 = " + atom("observe-generation-556"),
                "default_branch_r0 = " + atom("main"),
                "pc_j0 = s2",
                "outcome_j0_s1 = " + atom("success"),
                "file_j0_" + atom("/workspace/out/" + a),
                "!file_j0_" + atom("/workspace/out/" + b),
            ]
        )
        dst = "file_j1_" + atom("/workspace/recv/" + a)
        defs["got_" + x] = " & ".join(
            [
                "finished",
                "object_receipt_0",
                f"member_receipt_{i}",
                f"!member_receipt_{1 - i}",
                dst,
                dst + "_shared",
                "!file_j1_" + atom("/workspace/recv/" + b),
                f"outcome_j1_s{1 + i} = " + atom("success"),
                f"outcome_j1_s{2 - i} = " + atom("failure"),
            ]
        )
        defs["saved_" + x] = " & ".join(["object_0", MEMBER[i], "!" + MEMBER[1 - i]])
        queries.update(
            {
                "matching_" + x: f"prem_{x} & EF (saved_{x} & got_{x})",
                "swapped_" + x: f"prem_{x} & EF got_{y}",
                "preserved_" + x: f"prem_{x} & EF (saved_{x} & got_{y})",
                "both_swapped_" + x: f"prem_{x} & EF (saved_{y} & got_{y})",
                "without_other_" + x: f"(prem_{x} & !artifact_other_j0_0) & EF got_{x}",
                "with_other_" + x: f"(prem_{x} & artifact_other_j0_0) & EF got_{x}",
                "may_idle_" + x: f"prem_{x} & EG !finished",
                "cannot_finish_" + x: f"prem_{x} & !(EF finished)",
            }
        )
    extra = "DEFINE\n" + "".join(f"  {k} := {v};\n" for k, v in defs.items())
    extra += "CTLSPEC FALSE;\n" + "".join(
        f"CTLSPEC AG !({v});\n" for v in queries.values()
    )
    probes = {}
    for mode, model in (("normal", raw), ("swapped", swap_reader(raw))):
        probe, values = verify(solver, directory, model, extra.encode(), mode)
        ensure(
            set(values) == {"FALSE"} | {"AG !(" + v + ")" for v in queries.values()},
            values,
        )
        reach = {k: not values["AG !(" + queries[k] + ")"] for k in queries}
        revision, answers = verify(
            solver, directory, model, original.encode(), mode + "_v556"
        )
        ensure(set(answers) == {"FALSE"} | set(q.values()), answers)
        changed = sorted(
            k for k, v in q.items() if (not answers[v]) != before["reach"][k]
        )
        probes[mode] = {
            "probe": probe,
            "reachable": reach,
            "revision": revision,
            "changed": changed,
        }
    return {"model": sha(raw), "queries": queries, **probes}


def audit(data):
    graph = data["graph"]
    checks = json.loads(
        gzip.decompress((D.parent / "v554/result.json.gz").read_bytes())
    )
    baseline = checks["rows"]["parallel-success-11110"]
    ensure(
        graph["model"] == baseline["model"]
        and graph["v554"] == baseline["queries"]
        and graph["weak"] == baseline["edges"],
        "v554",
    )
    ensure(
        graph["normal"]["changed"] == []
        and graph["hidden"]["changed"] == ["AG (ref0 -> EX ref1)"],
        graph,
    )
    r = data["receiver"]
    before = json.loads((D.parent / "v556/before.json").read_bytes())
    ensure(r["model"] == before["model"] and len(before["queries"]) == 49, "v556")
    for mode in ("normal", "swapped"):
        changed = (
            ["bad_a", "bad_b", "ok_a", "ok_b", "pair_a_b", "pair_b_a"]
            if mode == "swapped"
            else []
        )
        ensure(r[mode]["changed"] == changed, (mode, r[mode]["changed"]))
        reach = r[mode]["reachable"]
        ensure(len(reach) == 16 and set(reach) == set(r["queries"]), mode)
        for k, v in reach.items():
            expect = (
                ("matching_", "without_other_", "with_other_")
                if mode == "normal"
                else ("swapped_", "preserved_")
            )
            ensure(v is k.startswith(expect + ("may_idle_",)), (mode, k, v))


if __name__ == "__main__":
    saved = json.loads((D / "result.json").read_bytes())
    audit(saved)
    if len(sys.argv) == 1:
        print("stored checks ok")
        sys.exit()
    compiler, out = (Path(s).resolve() for s in sys.argv[1:])
    solver = Path(shutil.which("NuSMV")).resolve()
    out.mkdir()
    result = {
        "compiler": sha(compiler.read_bytes()),
        "solver": sha(solver.read_bytes()),
        "graph": graph_test(compiler, solver, out / "graph"),
        "receiver": receiver_test(compiler, solver, out / "receiver"),
    }
    (out / "result.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n"
    )
    audit(result)
    ensure(all(saved[k] == result[k] for k in ("graph", "receiver")), "replay")
    print("identical probes and answers. Same binaries:", result == saved)
