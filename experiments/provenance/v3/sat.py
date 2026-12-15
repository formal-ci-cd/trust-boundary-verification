"""Reuse the v2 solver harness for the new 24 matched synthetic models."""

import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from levels import sha
from relay import queries
from relay_sat import run


def verify(source, out):
    records = json.loads((source / "results.json").read_text())
    if len(records) != 24:
        raise ValueError("new cohort size")
    with (source / "runs.jsonl").open("x") as stream:
        for name, record in records.items():
            query = queries(json.loads((source / name / "model.smv.map.json").read_text()))
            if set(query) != set(record["answers"]):
                raise ValueError("question drift")
            print(
                json.dumps(dict(name=name, answers={k: record["answers"][k] for k in query})),
                file=stream,
            )
    with (source / "versions.json").open("x") as stream:
        json.dump(dict(solver=sha(Path(shutil.which("NuSMV")))), stream)
    run(source, out)


if __name__ == "__main__":
    verify(*map(Path, sys.argv[1:]))
