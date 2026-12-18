"""Run the predeclared synthetic relay cohort; store each solver call separately."""

import argparse
import shutil
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from design import put, sha

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v18"))
import assess
import named
import recipes
from cohort import read, require

PIN = "7b784d0ca1c9756d52e4fb6c9cafe8418b9c55a6b748240f6c2bb66ac0a7e240"


def unpack(m, mode):
    require(m["lineage"]["source"] == "object_1:item.txt", "source id")
    require(len(m["objects"]) == 2, "unexpected source")
    [save] = [obj for obj in m["objects"] if obj.get("job") == 0]
    require(save["id"] == "object_0", "relay id")
    [seed] = [
        item
        for item in m["member_receipts"]
        if item["object"] == "object_1"
        and item["job"] == 0
        and item["relative_path"] == "item.txt"
    ]
    [recv] = [
        item
        for item in m["member_receipts"]
        if item["object"] == "object_0"
        and item["job"] == 1
        and item["relative_path"] == "item.txt"
    ]
    require(
        len(m["member_receipts"]) == 2 and not m["received_reads"]["missing"],
        "extra receipts",
    )
    require(
        m["opaque_reads"]["flow"] == mode["flow"]
        and m["opaque_reads"]["disabled"] == mode["off"],
        "flags",
    )
    sites = {r["symbol"]: r for r in m["use_sites"]}

    def target(kind):
        hits = [r for r in m["received_reads"][kind] if sites[r["site"]]["job"] == 1]
        if not hits:
            return "FALSE"
        [s] = hits
        site = sites[s["site"]]
        require(site["step"] > recv["step"], "not subsequent")
        return (
            "("
            + s["member_privileged_untrusted_read"]
            + " & "
            + site["scoped_write"]["contents"]
            + ")"
        )

    read_site = target("explicit")
    opaque = target("opaque")
    require(read_site != "FALSE" or opaque != "FALSE", "no site")
    constraints = []
    for f, select in m["opaque_reads"].get("path_choices", {}).items():
        source = m["variables"][f]["source"]
        require(f.startswith("file_j1_"), "source must not have opaque steps")
        constraints.append(
            "TRANS " + ("" if source == "/workspace/store/item.txt" else "!") + select
        )
        constraints.append(
            "TRANS write_"
            + f
            + " = "
            + ("create_file" if source == "/workspace/result.txt" else "keep_file")
        )
    if opaque != "FALSE":
        require(len(constraints) >= 2, "no inputs")
    done = "(pc_j0 = done & pc_j1 = done)"
    received = f"({seed['received']} & object_0 & {recv['received']})"
    chain = f"({received} & {seed['untrusted']} & {recv['untrusted']})"
    l1 = f"({chain} & {recv['scoped_write']['contents']})"
    probes = {
        "initial": "TRUE",
        "seed": seed["received"],
        "save": "object_0",
        "receipt": received,
        "source_chain": chain,
        "l1": l1,
        "done": done,
        "received_done": f"({received} & {done})",
        "l1_done": f"({l1} & {done})",
    }
    for label, condition in [
        ("direct_done", read_site),
        ("opaque_done", opaque),
        ("direct_not_opaque", f"{read_site} & !{opaque}"),
        ("opaque_not_direct", f"{opaque} & !{read_site}"),
        ("both", f"{read_site} & {opaque}"),
        ("neither", f"!{read_site} & !{opaque}"),
    ]:
        probes[label] = f"({l1} & {done} & {condition})"
    return probes, "\n".join(constraints)


def run(a, task):
    key, c, variant, mode = task
    src = a.plan / key
    tag = key + "/" + variant
    folder = a.out / tag
    require({p.name: sha(p) for p in src.iterdir()} == c["inputs"], key)
    if not a.audit:
        folder.mkdir(parents=True)
        cmd = [
            a.binary.resolve(),
            "compile",
            "./input.yml",
            "--scenario",
            "scenario.json",
            "--opaque-flow",
            mode["flow"],
            "--output",
            (folder / "base.smv").resolve(),
        ]
        if mode["off"]:
            cmd += ["--no-opaque-reads"]
        with (folder / "compile.log").open("xb") as log:
            rc = subprocess.run(
                cmd, cwd=src, stdout=log, stderr=log, check=False
            ).returncode
        if rc:
            put(
                folder / "record.json",
                {"key": tag, "exit": rc, "log": sha(folder / "compile.log")},
            )
    if (folder / "record.json").exists():
        saved = read(folder / "record.json")
        require(saved["key"] == tag, "id")
        if saved.get("exit"):
            require(saved["log"] == sha(folder / "compile.log"), "compile")
            return saved
    m = read(folder / "base.smv.map.json")
    probes, trans = unpack(m, mode)
    require(mode["expected"].keys() == probes.keys(), "properties")
    code = (
        (folder / "base.smv").read_text().split("\nCTLSPEC ")[0] + "\n" + trans + "\n"
    )
    model = folder / "model.smv"
    if not a.audit:
        model.write_text(code)
    require(model.read_text() == code, "constraints")
    row = {
        "key": tag,
        "model": sha(model),
        "mapping": sha(folder / "base.smv.map.json"),
        "base": sha(folder / "base.smv"),
        "results": {},
    }
    for method in ("sat", "backward"):
        d = folder / method
        if not a.audit:
            d.mkdir()
            outcome = named.check(d, model, probes, method, 24, a.timeout, True)
            put(d / "row.json", outcome)
        raw = read(d / "row.json")
        recipes.parse(
            (d / "commands").read_text(),
            probes.keys(),
            24 if method == "sat" else 0,
            True,
        )
        answers = assess.verify_direct(d, model, probes, True)
        require(raw["terms"] == probes, "terms")
        row["results"][method] = {
            "answers": answers,
            "ms": raw["elapsed_ms"],
            "rss": raw["rss_bytes"],
            "exit": raw["exit"],
            "timeout": raw["timeout"],
            "raw": sha(d / "row.json"),
        }
    if not a.audit:
        put(folder / "record.json", row)
        print(
            tag,
            *(str(Counter(d["answers"].values())) for d in row["results"].values()),
            flush=True,
        )
    require(read(folder / "record.json") == row, tag)
    return row


def main(a):
    design = a.plan / "design.json"
    require(sha(design) == PIN, "design")
    spec = read(design)
    queue = [
        (k, c, v, m)
        for k, c in spec.items()
        for v, m in c["modes"].items()
        if not a.only or k in a.only
    ]
    config = {
        "design": PIN,
        "binary": sha(a.binary),
        "solver": sha(Path(shutil.which("NuSMV"))),
        "queue": [k + "/" + v for k, _, v, _ in queue],
    }
    if not a.audit:
        a.out.mkdir()
        put(a.out / "settings.json", config)
    require(queue and read(a.out / "settings.json") == config, "settings")
    cases = {}
    with ThreadPoolExecutor(max_workers=a.jobs) as pool:
        for item in pool.map(lambda x: run(a, x), queue):
            cases[item["key"]] = item
    require(len(cases) == len(queue), "count")
    if not a.audit:
        put(a.out / "all.json", cases)
    require(read(a.out / "all.json") == cases, "inconsistent")
    print("verified", len(cases))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("binary", "plan", "out"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--only", nargs="+")
    parser.add_argument("--timeout", type=int, default=150)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--audit", action="store_true")
    main(parser.parse_args())
