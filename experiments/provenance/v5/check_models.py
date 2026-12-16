"""Join old and new structural results by exact query, instrumented SMV and case."""

import json
import sys
import tarfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v4"))
from cohort import COMMANDS, digest, lines, require
from decompose import match
from inspect_results import read
from trace_replay import inspect


def audit(root, version):
    prev = Path("outputs/provenance-v4")
    runs = [
        (prev / "full", prev / "xeon"),
        (prev / "delta", prev / "xeon/delta"),
        (root / "delta", root / "logs"),
    ]
    if version in {"c4", "c5"}:
        runs.append((root / "changes", root / "more"))
    current = root / version
    rows = lines(current / "rows.jsonl")
    original = lines(prev / "final/rows.jsonl")
    require(
        len(rows) == len(original) == 500
        and all(
            (x["id"], x["sha"]) == (y["id"], y["sha"]) for x, y in zip(rows, original, strict=True)
        ),
        "subject",
    )
    results = {}
    for kind, cmd in COMMANDS.items():
        answers = {}
        for folder, archive in runs:
            if not (folder / kind).is_dir():
                continue
            answers.update(
                {i: (v, folder.name, archive) for i, v in read(folder, archive, kind).items()}
            )
        d = current / kind
        ids = (d / "order").read_text().splitlines()
        require(
            len(set(ids)) == len(ids)
            and {str(r["id"]) for r in rows if kind + "_sha" in r.get("solver", {})} == set(ids),
            "selection",
        )
        require((d / "commands").read_bytes() == cmd, "request")
        records = {}
        for i in ids:
            rec, _, path = answers[i]
            model = d / (i + ".smv")
            require(
                rec["model"] == digest(model) == rows[int(i)]["solver"][kind + "_sha"],
                "stale model",
            )
            if kind != "save" and rec["existence"] == "present":
                with tarfile.open(path / (kind + ".tgz"), "r:gz") as t:
                    raw = t.extractfile("./" + i + "/solver.log").read()
                rec["witness"] = inspect(model.read_text(), raw)
            records[i] = dict(rec, archive=str(path.relative_to("outputs")))
        results[kind] = records
        print(
            kind,
            len(records),
            *[
                dict(Counter(x[field] for x in records.values()))
                for field in ["archive", "invariant", "existence", "exit"]
            ],
        )
    if results["save"]["238"]["invariant"] == "proved":
        decomposition = match(
            (current / "save/238.smv").read_text(), (current / "object/238.smv").read_text()
        )
        print("additional", decomposition)
        (current / "decomposition.json").write_text(json.dumps(decomposition, indent=2))
    (current / "initial.json").write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    audit(Path(sys.argv[1]), sys.argv[2])
