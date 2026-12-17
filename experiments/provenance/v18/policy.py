"""Measure paired L2 and a local, simulated L3 contract under the same environment."""

import argparse
import json
import shutil
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v3"))
import product
from relay import queries

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v16"))
from scan import digest, require, write


def side(src, d, binary, strict):
    d.mkdir()
    inputs = sorted(f.name for f in src.glob("*.yml"))
    for name in [*inputs, "scenario.json"]:
        shutil.copyfile(src / name, d / name)
    old = json.loads((src / "model.smv.map.json").read_bytes())
    cmd = [
        binary,
        "compile",
        *inputs,
        "--scenario",
        "scenario.json",
        "--trace-write-scope",
        "contents",
        "--trace-lineage",
        old["lineage"]["source"],
        "--track-received-paths",
        "--output",
        "model.smv",
    ]
    if strict:
        cmd.append("--lineage-require-untrusted")
    with (d / "compile.log").open("xb") as log:
        subprocess.run(cmd, cwd=d, stdout=log, stderr=subprocess.STDOUT, check=True)
    m = json.loads((d / "model.smv.map.json").read_bytes())
    require(m["lineage"].get("require_untrusted", False) == strict, "seed policy")
    q = queries(m)
    write(d / "queries.json", q)
    require(q == queries(old), "reference predicates changed")
    study = m["received_reads"]
    require(not study["missing"], "missing paths")
    [job] = [i for i, j in enumerate(m["ir"]["jobs"]) if j["id"] == "inspect"]
    [site] = [s for s in m["use_sites"] if s["job"] == job and s["kind"] == "file-read"]
    [observer] = [s for s in study["explicit"] if s["site"] == site["symbol"]]
    require(
        observer["member_read"] == m["lineage"]["reads"][site["symbol"]], "wrong reader"
    )
    return m["lineage"]["rights"][str(job)]["contents"], observer[
        "member_privileged_untrusted_read"
    ]


def run(a, case):
    name, src1, src2, expected = case
    d = a.output / name
    d.mkdir()
    x, y = side(src1, d / "a", a.binary, a.strict)
    require(side(src2, d / "b", a.binary, a.strict) == (x, y), "different observation")
    model = product.compose(d / "a", d / "b", name.split("-")[0])
    # Use the same successful pair in every conjunction; no mixing independent reachability flags.
    model = model.replace(
        "MODULE worldA(",
        f"""
  permit_pair := probe_paired & lside.{x} & rside.{x};
  linked_pair := permit_pair & lside.{y} & rside.{y};
MODULE worldA(""",
    )
    require(model.count("linked_pair :=") == 1, "main definition")
    (d / "model.smv").write_text(model)
    terms = {
        "initial": "TRUE",
        "complete": "probe_paired",
        "permit": "permit_pair",
        "linked": "linked_pair",
        "unlinked": "(probe_paired & !linked_pair)",
        "linked_same": "(linked_pair & probe_same)",
        "effect": "probe_changed",
        "same": "probe_same",
        "call": "(probe_changed & !both_allowed)",
        "argument": "(probe_changed & both_allowed)",
        "outside": "probe_outside",
        "detached": "(probe_changed & !linked_pair)",
        "scope_mismatch": "(probe_paired & (linked_pair xor (lside.observed_pair_use & rside.observed_pair_use)))",
    }
    # The extra DEFINE belongs to main, not to the last submodule.
    code = model.replace(
        "MODULE worldA(",
        "\n"
        + "".join(f"  v16_{k} := {v};\n" for k, v in terms.items())
        + "MODULE worldA(",
    )
    row = {
        "key": name,
        "model": digest(d / "model.smv"),
        "reference_difference": expected,
    }
    for method in ("sat", "bdd"):
        q = d / method
        q.mkdir()
        report = verify(q, code, terms, method)
        write(q / "result.json", report)
        row[method] = report["answers"]
    write(d / "record.json", row)
    print(name, flush=True)
    return row


def verify(q, code, terms, method):
    from checker16 import decode

    (q / "q.smv").write_text(code)
    check = "check_invar" if method == "bdd" else "check_invar_bmc_inc -a zigzag -k 32"
    commands = ["read_model -i q.smv", "go" if method == "bdd" else "go_bmc"]
    for k in terms:
        commands.extend(
            [f"echo BEGIN_{k}_V16", f'{check} -p "!v16_{k}"', f"echo END_{k}_V16"]
        )
    req = q / "commands"
    req.write_text("\n".join(commands + ["quit", ""]))
    log = q / "result.log"
    with log.open("xb") as f:
        try:
            status = subprocess.run(
                ["NuSMV", "-int"],
                cwd=q,
                stdout=f,
                stderr=subprocess.STDOUT,
                input=req.read_bytes(),
                timeout=120,
                check=False,
            ).returncode
        except subprocess.TimeoutExpired:
            status = 124
    return {
        "status": status,
        "answers": decode(log.read_text(errors="replace"), list(terms), status),
        "model": digest(q / "q.smv"),
        "log": digest(log),
        "commands": digest(req),
    }


def main(a):
    cases = list(product.cases(a.original, a.original))
    require(len(cases) == len({c[0] for c in cases}) == 96, "cohort")
    a.binary = a.binary.resolve()
    a.output.mkdir()
    if a.pilot:
        cases = cases[:1]
    with ThreadPoolExecutor(a.workers) as pool:
        rows = list(pool.map(lambda item: run(a, item), cases))
    write(a.output / "records.json", rows)
    counts = Counter()
    by_group = {}
    for r in rows:
        require(r["sat"] == r["bdd"] and "unknown" not in r["sat"].values(), r["key"])
        ans = {k: v == "reach" for k, v in r["sat"].items()}
        require(
            ans["complete"]
            and ans["initial"]
            and not (ans["detached"] or ans["scope_mismatch"] or ans["outside"]),
            r["key"],
        )
        require(
            ans["effect"] != ans["same"] and ans["linked"] != ans["unlinked"], r["key"]
        )
        require(
            ans["effect"] == r["reference_difference"]
            and ans["call"] + ans["argument"] == ans["effect"],
            r["key"],
        )
        counts.update(ans)
        group = r["key"].split("-")[0]
        by_group.setdefault(group, Counter()).update(ans)
    write(a.output / "summary.json", {"total": counts, "groups": by_group})
    print(counts)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for field in ("binary", "original", "output"):
        p.add_argument(field, type=Path)
    p.add_argument("--strict", action="store_true")
    p.add_argument("--pilot", action="store_true")
    p.add_argument("--workers", type=int, default=2)
    main(p.parse_args())
