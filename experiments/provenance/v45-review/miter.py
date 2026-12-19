"""Check the emitted pre-state Boolean equations on a closed synthetic workflow."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import re
import sys
from pathlib import Path

V = Path("experiments/provenance").resolve()
sys.path.insert(0, str(V / "v35"))
from measure import assess, digest, named, read, recipes, require, write

sys.path.insert(0, str(V / "v19"))
import source


def compile_pair(a, folder, tagged, repeat):
    old = a.out / "fixture"
    text = source.YAML.replace("      - run: make\n", "      - run: make\n" * repeat)
    config = read(old / "a0.json")
    if not tagged:
        config.pop("trace_lineage")
    if not a.audit:
        folder.mkdir()
        (folder / "input.yml").write_text(text)
        write(folder / "scenario.json", config)
    require(
        (folder / "input.yml").read_text() == text
        and read(folder / "scenario.json") == config,
        "input",
    )
    for mode in ("old", "new"):
        cli = [
            a.binary.resolve(),
            "compile",
            "input.yml",
            "--scenario",
            "scenario.json",
            "--output",
            mode + ".smv",
            "--export-transitions",
        ]
        if mode == "new":
            cli.append("--group-opaque-edges")
        if not a.audit:
            proc = named.run_process(cli, folder, folder / (mode + ".log"), None, 60)
            require(proc["exit"] == 0, mode)
    return read(folder / "old.smv.map.json")["opaque_reads"]["path_choices"]


def inspect(folder, mode, expected_edges, targets):
    path = folder / (mode + ".smv")
    config = read(folder / (mode + ".smv.map.json"))
    ts = read(folder / (mode + ".smv.transitions.json"))
    fields = config["variables"]
    deps = {s for s in fields if s.startswith("depends_")}
    require(deps == expected_edges, "input names")
    require(
        all(
            fields[k]["kind"] == "IVAR" and fields[k]["domain"] == "boolean"
            for k in deps
        ),
        "input type",
    )
    stripped = []
    collected = {}
    observed = set()
    for line in path.read_text().splitlines():
        if line.startswith("  depends_"):
            require(
                line.endswith(" : boolean;") and line.split()[0] in deps,
                "edge declaration",
            )
            continue
        if line.startswith("  next("):
            field = line.split("(", 1)[1].split(")", 1)[0]
        if "depends_" in line:
            guard, rhs = line.strip().removesuffix(";").split(" : ")
            require(
                field in targets
                and "depends_" not in guard
                and " = create_file" in guard,
                "edge outside file creation",
            )
            require([guard, rhs] in ts["updates"][field], "export")
            require((field, guard) not in collected, "duplicate")
            collected[(field, guard)] = rhs
            observed.update(re.findall(r"\bdepends_\w+", rhs))
            line = guard
        if re.match(r"^  \w+ := ", line):
            key, body = line.strip().removesuffix(";").split(" := ", 1)
            require(body == ts["defines"][key], "define")
            continue
        stripped.append(line)
    require(observed == deps, "unused input")
    return stripped, collected, ts["defines"]


def miter(folder, trace, repeat, masks, direction):
    classes = (1, 4, 5, 6, 7) if trace else (4, 6)
    files = sorted(masks)
    require(len(files) == 6, "source count")
    edge = {(i, j): f"depends_{i}_to_{j}" for i in files for j in files}
    group = {(k, j): f"depends_class{k}_to_{j}" for k in classes for j in files}
    targets = {f + suffix for f in files for suffix in ("_shared", "_untrusted")}
    if trace:
        targets.update("lineage_" + f + "_shared" for f in files)
    left, old, prev = inspect(folder, "old", set(edge.values()), targets)
    right, new, definitions = inspect(folder, "new", set(group.values()), targets)
    require(left == right and old.keys() == new.keys(), "non-edge model changed")
    require(all(prev[k] == definitions[k] for k in prev), "old definition changed")
    require(
        all(sum(k == target for k, _ in old) == repeat for target in targets), "targets"
    )
    common = read(folder / "old.smv.map.json")["variables"]
    [constants] = [s for s in left if s.startswith("CONSTANTS ")]
    # Construct either map using the full selected triple directly, independently of the group formulas.
    for i, f in enumerate(files):
        for cls in classes:
            select = [] if direction == "omit_read" else ["may_read_j0", f, masks[f]]
            shared = f + "_shared"
            signals = [(4, shared), (2, f"({shared} & {f}_untrusted)")]
            if trace:
                signals.append((1, f"lineage_{f}_shared"))
            select.extend(("" if cls & bit else "!") + expr for bit, expr in signals)
            definitions[f"ref_{i}_c{cls}"] = "(" + " & ".join(select) + ")"
    if direction == "lift":
        free = group.values()
        for (f, j), dep in edge.items():
            definitions[dep] = " | ".join(
                f"(ref_{files.index(f)}_c{k} & {group[k, j]})" for k in classes
            )
    else:
        free = edge.values()
        for (k, j), dep in group.items():
            definitions[dep] = " | ".join(
                f"(ref_{i}_c{k} & {edge[f, j]})" for i, f in enumerate(files)
            )
    header = ["MODULE main", constants, "VAR"]
    # All previous states and non-edge inputs are free. Compare even the disabled update arms.
    for var, data in common.items():
        if not var.startswith("depends_"):
            header.append(f"  {var} : {data['domain']};")
    header.extend(f"  {v} : boolean;" for v in free)
    header.append("DEFINE")
    header.extend(f"  {k} := {value};" for k, value in definitions.items())
    diffs = [f"(({expr}) xor ({new[k]}))" for k, expr in old.items()]
    header.append("  mismatch := " + " | ".join(diffs) + ";")
    return "\n".join(header), len(diffs)


def verify(a, folder, trace, repeat, masks, direction):
    body, count = miter(folder, trace, repeat, masks, direction)
    d = folder / direction
    base = d / "base.smv"
    if not a.audit:
        d.mkdir()
        base.write_text(body)
    require(base.read_text() == body, "miter")
    terms = {"initial": "TRUE", "different": "mismatch"}
    result = {"equations": count, "model": digest(base)}
    for method in ("sat", "backward"):
        t = d / method
        if not a.audit:
            t.mkdir()
            write(t / "row.json", named.check(t, base, terms, method, 3, a.limit, True))
        recipes.parse(
            (t / "commands").read_text(),
            terms.keys(),
            3 if method == "sat" else 0,
            True,
        )
        answers = assess.verify_direct(t, base, terms, True)
        print(folder.name, direction, method, answers, flush=True)
        row = read(t / "row.json")
        if row["timeout"]:
            require(
                method == "backward"
                and row["elapsed_ms"] >= 1000 * a.limit - 50
                and set(answers.values()) == {"unknown"},
                "timeout",
            )
            result[method] = "unknown"
            continue
        require(
            answers
            == {
                "initial": "reach",
                "different": "reach" if direction == "omit_read" else "unreachable",
            },
            "miter result",
        )
        result[method] = answers["different"]
    return result


def main(a):
    if not a.audit:
        a.out.mkdir()
        source.design(a.out / "fixture")
    require(
        digest(a.out / "fixture/plan.json")
        == "7312160d999744e5918857bd2ddaeccb70ab9ec9e80f70e4c4e2c9e2d1f0905e",
        "fixture plan",
    )
    rows = {}
    jobs = []
    for trace in (False, True):
        for repeat in (1, 2):
            folder = a.out / f"tag{int(trace)}-steps{repeat}"
            masks = compile_pair(a, folder, trace, repeat)
            jobs.extend(
                (folder, trace, repeat, masks, k)
                for k in ("compress", "lift", "omit_read")
            )
            outcomes = {}
            outcomes.update({m: digest(folder / (m + ".smv")) for m in ("old", "new")})
            rows[folder.name] = outcomes
    with ThreadPoolExecutor(12) as pool:
        for job, r in zip(
            jobs, pool.map(lambda job: verify(a, *job), jobs), strict=True
        ):
            rows[job[0].name][job[-1]] = r
    report = {"binary": digest(a.binary), "checks": rows, "limit": a.limit}
    if not a.audit:
        write(a.out / "summary.json", report)
    require(read(a.out / "summary.json") == report, "summary")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--audit", action="store_true")
    parser.add_argument("--limit", type=int, default=90)
    main(parser.parse_args())
