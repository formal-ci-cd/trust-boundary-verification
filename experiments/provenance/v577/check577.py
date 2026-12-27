"""Public audit of all cases; optional local regeneration checks without modifying the archive."""

import gzip
import json
import shutil
import sys
from collections import Counter
from pathlib import Path

from batch577 import cohort_files
from check554 import verified
from checker577 import (
    D,
    V,
    bind,
    bridge,
    conditions,
    encode,
    need,
    project,
    sha,
    unique,
)
from controls577 import controls, malformed
from frontend577 import decode
from proofs576 import audit
from validate577 import explain


def read(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def headers(folder):
    entries = [
        json.loads(line, object_pairs_hook=unique)
        for line in (folder / "results.jsonl").read_bytes().splitlines()
    ]
    return unique(entries)


def capture(folder, original):
    rows = headers(folder)
    need(len(rows) == 568, "incomplete")
    data = {}
    for name, row in rows.items():
        need(row["different"] == [], name)
        case = folder / name
        model = (case / "pair.smv").read_bytes()
        probe = (case / "audit.smv").read_bytes()
        extra = conditions(*project(read(case / "ref.json")))[0]
        body = b"".join(
            x
            for x in model.splitlines(keepends=True)
            if not x.startswith(b"CTLSPEC NAME ")
        )
        need(
            probe == body + extra
            and row["model"] == sha(model)
            and row["probe"] == sha(probe),
            "altered transitions",
        )
        for k, h in row["inputs"].items():
            need(sha((case / k).read_bytes()) == h, "input")
        ref = read(case / "ref.json")
        bind(ref[0][0], model, read(case / "pair.smv.map.json"))
        answers = verified((case / "audit.log").read_bytes())
        need(sha(encode(answers)) == row["answers"], "missing log results")
        data[name] = {
            "record": row,
            "graphs": ref,
            "ctl": sha(extra),
            "results": answers,
        }
    result = {
        "rows": data,
        "controls": {"model": controls(folder), "input_rejected": malformed(folder)},
    }
    if original:
        result["original"] = headers(original)
    return result


def summary(data):
    rows = data["rows"]
    allInputs = list(cohort_files())
    need(
        len(rows) == len(allInputs) == 568 and set(rows) == {n for n, _ in allInputs},
        "population",
    )
    historical = json.loads(gzip.decompress((V / "v554/result.json.gz").read_bytes()))[
        "rows"
    ]
    portable = read(V / "v564/portable.json")["rows"]
    old = read(V / "v564/records.json")["rows"]
    lab = read(V / "v564/observed.json")["rows"]
    sources = {f"fork-{m}-{tag}": (m, tag) for m, d in old.items() for tag in d}
    need(data["original"].keys() == sources.keys() and len(sources) == 72, "lab scope")
    groups = {}
    model_inputs = set()
    source_inputs = set()
    diagnostics = Counter()
    with bridge(["ruby", D / "yaml577.rb"]) as parse:
        for name, files in allInputs:
            item = rows[name]
            record = item["record"]
            graphs = item["graphs"]
            cfgs = decode(
                parse([files[k].decode() for k in ("source.yml", "reader.yml")]),
                files["settings.json"],
            )
            need(encode([[x, y] for x, y, _ in graphs]) == encode(cfgs), "frontend")
            obs, edges, roots = project(graphs)
            extra, answers = conditions(obs, edges, roots)
            need(
                sha(extra) == item["ctl"]
                and encode(item["results"]) == encode(answers)
                and record["answers"] == sha(encode(answers))
                and record["source_graph"] == sha(encode(graphs)),
                name,
            )
            need(
                record["inputs"] == {k: sha(v) for k, v in files.items()}
                and not record["different"],
                "identity",
            )
            need(record["B"] is not answers["AG !pr_artifact_boundary"], "outcome")
            witness = explain(graphs)
            need(record["B"] is (witness is not None), "path")
            if name == "family-once-success-11111":
                example = V.parents[1] / "examples/validated-transfer"
                need(
                    all((example / k).read_bytes() == v for k, v in files.items()),
                    "sample input",
                )
                expected_trace = {
                    "status": "validated-fragment",
                    "check": record,
                    "B": True,
                    "reference_witness": witness,
                }
                need(
                    encode(read(example / "trace.json")) == encode(expected_trace),
                    "teaching example",
                )
            counts = {
                "states": len(obs),
                "edges": sum(map(len, edges)),
                "initial": len(roots),
                "questions": len(answers),
                "atoms": len(obs[0]),
            }
            need(all(record[k] == v for k, v in counts.items()), "totals")
            group = next(
                x
                for x in ("family", "fork", "new-race", "new-third")
                if name.startswith(x + "-")
            )
            stats = groups.setdefault(group, Counter())
            stats.update(
                {k: counts[k] for k in ("states", "edges", "initial", "questions")}
            )
            stats.update(
                {
                    "cases": 1,
                    "B": int(record["B"]),
                    "nontrivial_initial": int(len(roots) > 1),
                }
            )
            model_inputs.add(record["model"])
            source_inputs.add((files["source.yml"], files["reader.yml"]))
            diagnostics.update(record["diagnostics"])
            if group == "family":
                prev = historical[name.removeprefix("family-")]
                need(
                    all(record[k] == prev[k] for k in ("model", "states", "edges")),
                    "historical reference",
                )
            if group == "fork":
                mode, tag = sources[name]
                orig = data["original"][name]
                for row, baseline in [(record, portable), (orig, old)]:
                    v = baseline[mode][tag]
                    need(
                        row["model"] == v["model"]
                        and row["inputs"] == v["inputs"]
                        and row["B"] is not v["answers"]["original"],
                        "v564 provenance",
                    )
                need(
                    all(
                        orig[k] == x
                        for k, x in record.items()
                        if k not in ("inputs", "model", "probe", "source_graph")
                    ),
                    "answers changed by replacement",
                )
                if mode == "observed":
                    obs0 = lab[tag]
                    need(
                        record["B"]
                        is (
                            bool(obs0["downloads"])
                            and obs0["jobs"]["collect"].get("contents") == "write"
                        ),
                        "lab outcome",
                    )
                    tg = [x for x in obs if x["pc_j1"] in ("done", "failed", "skipped")]
                    need(
                        len(tg) == 1
                        and tg[0]["pr_object_restored"] is bool(obs0["downloads"]),
                        "receipt",
                    )
    c = data["controls"]
    altered = [v for v in c["model"].values() if type(v) is dict]
    need(
        c["input_rejected"] == 13
        and len(c["model"]) == 15
        and len(altered) == 10
        and sum(v == "rejected" for v in c["model"].values()) == 5
        and all(z["differences"] > 0 for z in altered),
        "controls",
    )
    totals = dict(sum(groups.values(), Counter()))
    return {
        "groups": groups,
        "total": totals,
        "distinct_models": len(model_inputs),
        "distinct_yaml_pairs": len(source_inputs),
        "diagnostics": diagnostics,
        "mutation_main_unchanged": sum(not x["main_changed"] for x in altered),
    }


def report(data):
    return (json.dumps(summary(data), sort_keys=True, indent=2) + "\n").encode()


def audit_saved():
    audit(read(V / "v576/proofs.json"))
    meta = read(D / "manifest.json")
    raw = (D / "evidence.json.gz").read_bytes()
    need(sha(raw) == meta["evidence"], "archive")
    for n, h in meta["source"].items():
        need(sha((V / n).read_bytes()) == h, n)
    data = json.loads(gzip.decompress(raw), object_pairs_hook=unique)
    need(report(data) == (D / "summary.json").read_bytes(), "recount")
    return data


def pack(folder, original, binary):
    data = capture(folder, original)
    raw = gzip.compress(encode(data), mtime=0)
    sources = [
        f
        for d in (D, V / "v576")
        for f in d.iterdir()
        if f.suffix in (".py", ".rb", ".lean")
    ]
    meta = {
        "source": {f.relative_to(V).as_posix(): sha(f.read_bytes()) for f in sources},
        "evidence": sha(raw),
        "compiler": sha(binary.read_bytes()),
        "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
    }
    objects = {
        "summary.json": report(data),
        "evidence.json.gz": raw,
        "manifest.json": encode(meta),
    }
    for n, v in objects.items():
        with (folder / n).open("xb") as handle:
            handle.write(v)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--pack"]:
        need(len(sys.argv) == 5, "--pack WORK ORIGINAL BINARY")
        pack(*(Path(x).resolve() for x in sys.argv[2:]))
    else:
        data = audit_saved()
        if len(sys.argv) > 1:
            need(len(sys.argv) <= 3, "WORK [ORIGINAL]")
            live = capture(
                *(Path(x).resolve() for x in sys.argv[1:]),
                *([None] if len(sys.argv) == 2 else []),
            )
            need(all(encode(v) == encode(data[k]) for k, v in live.items()), "replay")
        print(
            "v577: 568 cases, 72 paired exact-input records, 15 model/checker and 13 input controls"
        )
