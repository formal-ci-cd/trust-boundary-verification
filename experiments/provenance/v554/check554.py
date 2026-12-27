"""Check the one-step bisimulation obligations with unmodified Rust transitions."""

import argparse
import gzip
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from reference554 import cohort, graph

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / "v539"), str(V / "v531")]
from check531 import atom, settings
from design539 import encode, ensure, inputs, key, sha, validate


def fixture(c, registered):
    if c.mode == "parallel":
        base = V / "v531"
        hashes = json.loads((base / "observed.json").read_bytes())["definitions"]
        files = {}
        for name in ["source", "reader"]:
            filename = f"parallel-{name}.yml"
            raw = (base / "workflows" / filename).read_bytes()
            ensure(hashes[filename] == sha(raw), filename)
            files[name + ".yml"] = raw
        if c.write:
            needle = b"actions: read, contents: read"
            ensure(files["reader.yml"].count(needle) == 1, "permission")
            files["reader.yml"] = files["reader.yml"].replace(
                needle, b"actions: read, contents: write"
            )
        files["settings.json"] = encode(
            settings("parallel", c.force_delete, True, c.fork)
        )
    else:
        files = inputs(*c[:-1])
        ensure(
            registered[key(*c[:-1])]["sha"] == {n: sha(v) for n, v in files.items()}, c
        )
        if not c.force_delete:
            cfg = json.loads(files["settings.json"])
            cfg["assume_overwrite_delete"] = False
            files["settings.json"] = encode(cfg)
    return files


def signature(c, s):
    terms = {"fork_r0": c.fork}
    for j, (row, code) in enumerate(zip(s.jobs, c.jobs(), strict=True)):
        pc = (
            "s" + str(len(row.outcomes))
            if row.phase in ("running", "creating")
            else row.phase
        )
        terms[f"pc_j{j}"] = pc
        terms[f"had_failure_j{j}"] = row.failed()
        if j < len(s.jobs) - 1:
            terms[f"file_j{j}_" + atom("/workspace/note.txt")] = bool(row.outcomes)
        for k, op in enumerate(code):
            suffix = f"_j{j}_s{k}"
            status = row.outcomes[k] if k < len(row.outcomes) else "pending"
            terms["outcome" + suffix] = atom(
                "failure" if status == "tolerated" else status
            )
            terms["conclusion" + suffix] = atom(
                "success" if status == "tolerated" else status
            )
            if op in ("replace", "empty_replace"):
                terms["artifact_pending" + suffix] = row.phase == "creating"
    for i in range(len(c.sites())):
        terms[f"object_{i}"] = s.live == i
        terms[f"object_receipt_{i}"] = s.taken == i
        terms[f"object_receipt_{i}_untrusted"] = s.taken == i
        terms[f"object_receipt_{i}_pr_restored"] = s.taken == i and c.fork
    terms["pr_placement_context"] = c.fork
    terms["pr_object_available"] = s.live != -1 and c.fork
    terms["pr_object_restored_contents_write"] = s.taken != -1 and c.fork and c.write
    terms["pr_object_restored"] = s.taken != -1 and c.fork
    terms["pr_artifact_boundary"] = s.taken != -1 and c.fork and c.write
    if c.mode == "parallel":
        file = "file_j2_" + atom("/workspace/note/note.txt")
        terms[file] = terms[file + "_shared"] = s.taken != -1
        terms[file + "_content"] = atom({-1: "", 0: "NOTE-L\n", 1: "NOTE-R\n"}[s.taken])
    return tuple(terms.items())


def state_formula(observation):
    return " & ".join(
        (k if v else "!" + k) if type(v) is bool else f"{k} = {v}"
        for k, v in observation
    )


def mutate(edges, change):
    if change == "remove":
        for i, row in enumerate(edges):
            for target in row:
                if i != target and sum(target in r for r in edges) > 2:
                    row.remove(target)
                    return f"AG (ref{i} -> AX dst{i})"
    if change == "add":
        target = next(i for i in edges[1] if i not in edges[0])
        edges[0].append(target)
        return f"AG (ref0 -> EX ref{target})"
    raise ValueError(change)


def spec(c, change=None):
    states, edges = graph(c)
    lost = set()
    if change == "swapped":
        other, swapped = graph(c._replace(force_delete=not c.force_delete))
        ensure(states == other, "unexpected parallel state difference")
        for i, (actual, pred) in enumerate(zip(edges, swapped, strict=True)):
            if set(actual).difference(pred):
                lost.add(f"AG (ref{i} -> AX dst{i})")
            for j in set(pred).difference(actual):
                lost.add(f"AG (ref{i} -> EX ref{j})")
        ensure(len(lost) == 2, "expected two different parallel edges")
        edges = swapped
    elif change:
        lost.add(mutate(edges, change))
    seen = {0}
    for _ in states:
        seen.update({t for i in seen for t in edges[i]})
    ensure(len(seen) == len(states), "unreachable reference")
    labels = [signature(c, s) for s in states]
    ensure(
        len(set(labels)) == len(labels)
        and len({tuple(k for k, _ in row) for row in labels}) == 1,
        "projection not injective",
    )
    definitions = {"ref" + str(i): state_formula(s) for i, s in enumerate(labels)}
    definitions["covered"] = " | ".join(definitions)
    checks = {"FALSE": False, "ref0": True, "AG covered": True}
    for i, succ in enumerate(edges):
        definitions["dst" + str(i)] = " | ".join(f"ref{t}" for t in succ)
        checks[f"EF ref{i}"] = True
        checks[f"AG (ref{i} -> AX dst{i})"] = True
        for t in succ:
            checks[f"AG (ref{i} -> EX ref{t})"] = True
    for query in lost:
        ensure(query in checks, query)
        checks[query] = False
    extra = "DEFINE\n" + "".join(f"  {n} := {v};\n" for n, v in definitions.items())
    extra += "".join(f"CTLSPEC NAME audit_{i} := {q};\n" for i, q in enumerate(checks))
    return (
        extra.encode(),
        checks,
        {
            "states": len(states),
            "terminal": sum(s.terminal() for s in states),
            "edges": sum(map(len, edges)),
            "observables": len(labels[0]),
            "queries": len(checks),
            "graph": sha(encode([states, edges])),
            "ctl": sha(extra.encode()),
        },
    )


def verified(data):
    text = data.decode()
    ensure(
        text.count("The transition relation is total: No deadlock state exists") == 1
        and not re.search(r"(?im)\b(error|undefined|aborting|warning)\b", text),
        "solver",
    )
    pairs = re.findall(r"^-- specification (.+?) +is (true|false)$", text, re.MULTILINE)
    results = {k: v == "true" for k, v in pairs}
    ensure(
        len(results) == len(pairs) == text.count("-- specification ")
        and results.get("FALSE") is False,
        "spec or initial set",
    )
    return results


def compile_case(b, path, c, files):
    path.mkdir()
    for f, x in files.items():
        (path / f).write_bytes(x)
    with (path / "compile.log").open("xb") as log:
        subprocess.run(
            [
                b,
                "compile",
                "source.yml",
                "reader.yml",
                "--scenario",
                "settings.json",
                "--output",
                "pair.smv",
            ],
            cwd=path,
            check=True,
            stdout=log,
            stderr=log,
        )
    doc = json.loads((path / "pair.smv.map.json").read_bytes())
    ensure(
        [(o["id"], o["job"], o["step"]) for o in doc["objects"]]
        == [(f"object_{i}", j, s) for i, (j, s) in enumerate(c.sites())],
        c,
    )
    target = len(c.jobs()) - 1
    ensure(
        [
            (o["object"], o["received"], o["job"], o["step"])
            for o in doc["object_receipts"]
        ]
        == [
            (f"object_{i}", f"object_receipt_{i}", target, 0)
            for i in range(len(c.sites()))
        ],
        c,
    )
    raw = (path / "pair.smv").read_bytes()
    return raw, sorted({q["code"] for q in doc["ir"]["diagnostics"]})


def verify(solver, path, raw, extra, change):
    core = b"".join(
        line
        for line in raw.splitlines(keepends=True)
        if not line.startswith(b"CTLSPEC NAME ")
    )
    ensure(
        not re.search(rb"\b(CTLSPEC|LTLSPEC|FAIRNESS|JUSTICE|COMPASSION)\b", core),
        "unexpected constraint",
    )
    model = core + extra
    name = change or "normal"
    (path / (name + ".smv")).write_bytes(model)
    proc = subprocess.run(
        [solver, "-dcx", "-ctt", name + ".smv"],
        cwd=path,
        timeout=60,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
    )
    (path / (name + ".log")).write_bytes(proc.stdout)
    (path / (name + ".err")).write_bytes(proc.stderr)
    ensure(
        proc.returncode == 0
        and all(
            re.fullmatch(
                rb"WARNING: single-value variable '[a-zA-Z0-9_]+' has been stored as a constant",
                line,
            )
            for line in proc.stderr.splitlines()
        ),
        (path, proc.returncode),
    )
    return sha(model), verified(proc.stdout)


def run(b, out):
    reg = validate()
    solver = Path(shutil.which("NuSMV")).resolve()
    out.mkdir()
    data = {
        "compiler": sha(b.read_bytes()),
        "solver": sha(solver.read_bytes()),
        "rows": {},
    }
    for c in cohort():
        path = out / c.name()
        files = fixture(c, reg)
        raw, diagnostics = compile_case(b, path, c, files)
        for change in changes(c):
            extra, checks, counts = spec(c, change)
            probe, values = verify(solver, path, raw, extra, change)
            name = c.name() + ("-" + change if change else "")
            if values != checks:
                print(
                    name,
                    "diff",
                    [(k, values.get(k)) for k in checks if values.get(k) != checks[k]][
                        :10
                    ],
                    len(set(values).difference(checks)),
                    flush=True,
                )
            ensure(values == checks, name)
            data["rows"][name] = {
                **counts,
                "source": sha(encode({k: sha(v) for k, v in files.items()})),
                "model": sha(raw),
                "probe": probe,
                "diagnostics": diagnostics,
                "answers": [values[k] for k in checks],
            }
        if len(data["rows"]) % 64 == 0:
            print(len(data["rows"]), flush=True)
    (out / "result.json").write_bytes(encode(data))
    return data


def changes(c):
    yield None
    if c.name() == "parallel-success-11110":
        yield from ("remove", "add")
    if c.mode == "parallel" and c.write and c.fork:
        yield "swapped"


def same_repo_observation(c, previous):
    raw = (V / "v531/observed.json").read_bytes()
    ensure(sha(raw) == previous["observations_sha"], "v531 observations")
    observed = json.loads(raw)
    pair = observed["pairs"]["parallel"]
    ensure(
        observed["same_repository"]
        and pair["linked_by_run_id"]
        and not c.write
        and not c.fork,
        "context",
    )
    matches = []
    for state in graph(c)[0]:
        if not state.terminal() or any(job.phase != "done" for job in state.jobs):
            continue
        labels = ("left@1", "right@1")
        marker = ("NOTE-L", "NOTE-R")
        if (
            state.live != -1
            and state.taken != -1
            and pair["remaining"] == [labels[state.live]]
            and pair["downloads"] == {"note": labels[state.taken]}
            and pair["markers"] == {"note": marker[state.taken]}
            and all(
                pair["jobs"][name]["status"] == "success"
                and pair["jobs"][name]["contents"] == "read"
                and tuple(step["conclusion"] for step in pair["jobs"][name]["steps"])
                == job.outcomes
                for name, job in zip(
                    ("left", "right", "collect"), state.jobs, strict=True
                )
            )
        ):
            matches.append(state)
    ensure(len(matches) == 1, "hosted terminal observations")


def audit():
    raw = gzip.decompress((D / "result.json.gz").read_bytes())
    ensure(
        sha(raw) == "e8e234854b331fb52ce4e62a4450cbed069878a804986b8d6357c8d25e6b4cd0",
        "archive",
    )
    data = json.loads(raw)
    serial = json.loads((V / "v539/measure.json").read_bytes())
    parallel = json.loads((V / "v531/records.json").read_bytes())
    ensure(
        data["compiler"] == json.loads((V / "v552/profiles.json").read_bytes())["after"]
        and data["solver"] == serial["solver"] == parallel["solver"],
        "binaries",
    )
    reg = validate()
    ids = set()
    for c in cohort():
        source = sha(encode({k: sha(v) for k, v in fixture(c, reg).items()}))
        baseline = data["rows"][c.name()]
        if c.mode == "parallel":
            if not c.write:
                previous = parallel["rows"][
                    f"parallel-{int(c.force_delete)}-{int(c.fork)}"
                ]
                ensure(baseline["model"] == previous["smv"], c)
                if not c.fork:
                    same_repo_observation(c, parallel)
        elif c.force_delete:
            ensure(baseline["model"] == serial["rows"][key(*c[:-1])]["smv"], c)
        for change in changes(c):
            name = c.name() + ("-" + change if change else "")
            ensure(name not in ids, name)
            ids.add(name)
            record = data["rows"][name]
            _, checks, counts = spec(c, change)
            ensure(
                record["source"] == source and record["model"] == baseline["model"],
                name,
            )
            ensure(all(record[k] == v for k, v in counts.items()), name)
            ensure(
                all(type(v) is bool for v in record["answers"])
                and record["answers"] == list(checks.values()),
                name,
            )
    ensure(set(data["rows"]) == ids and len(ids) == 444, "roster")
    standard = [data["rows"][c.name()] for c in cohort()]
    totals = [
        sum(r[k] for r in standard) for k in ("states", "edges", "terminal", "queries")
    ]
    ensure(len(standard) == 440 and totals == [3552, 6776, 512, 15200], "normal totals")
    print(
        "440 settings, 3552 observed states, 6776 transitions, 512 terminals, 15200 CTL answers, 4 negative controls ok"
    )
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay", nargs=2, metavar=("BINARY", "NEW_DIRECTORY"), type=Path
    )
    args = parser.parse_args()
    saved = audit()
    if args.replay:
        binary, folder = args.replay
        replay = run(binary.resolve(), folder.resolve())
        ensure(replay["rows"] == saved["rows"], "replay mismatch")
        print("identical rows. Same binaries:", replay == saved)
