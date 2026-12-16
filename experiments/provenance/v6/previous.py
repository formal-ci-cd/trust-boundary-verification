"""Reclassify the archived v5 input bundle using the first observable transfer only."""

import hashlib
import json
import sys
import tarfile
import tempfile
from collections import Counter
from pathlib import Path

from records import check, first_receipt, lines, read, sha
from routes import classify

# isort: split
from cohort import objects, reconstruct, translate


def lookup(d, i, row):
    if row["existence"] == "present":
        return (
            Path("outputs") / row["archive"] / "object.tgz",
            row["sha"],
            None,
            d / "c5/object" / f"{i}.smv",
        )
    if row["existence"] == "absent":
        return None
    candidates = [
        (d / "c4/retry/member", 64, "log"),
        (d / "schedule2/member", 64, "sha"),
        (d / "long/member", 160, "sha"),
        (d / "focus/object", 26, "sha"),
        (d / "fold/object", 26, "sha"),
    ]
    for directory, k, field in candidates:
        p = directory / "answers.json"
        if directory.parent.name == "schedule2":
            a = read(directory.parent / "answers.json")["member"].get(i)
        elif directory.parent.name == "focus":
            a = read(directory.parent / "answers.json").get("object-" + i)
        elif directory.parent.name == "fold" and i == "238":
            a = read(directory.parent / "answers.json")["object"]
        elif p.exists():
            a = read(p).get(i)
        else:
            a = None
        if a and a["status"] == "present":
            check(a["exit"] == 0, "interrupted")
            return directory / "traces.tgz", a[field], k, directory / f"{i}.smv"
    proof = read(d / "strength/results.json")["claims"]["object"]
    check(proof["base"] == row["model"] and proof["result"] == "true", "not proven")
    return None


def main(v5, d):
    v3 = Path("outputs/provenance-v3")
    scenarios = lines(v3 / "accepted/rows.jsonl")
    frozen = read(v5 / "c5/initial.json")["object"]
    binary = (v5 / "five").resolve()
    check(sha(binary) == read(v5 / "c5/pins.json")["new"], "compiler")
    results = {}
    for n, files, name, _ in reconstruct(Path("outputs/provenance-v2"), v3):
        i = str(n)
        if i not in frozen:
            continue
        row = frozen[i]
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for key, p in files.items():
                (folder / key).write_bytes(p.read_bytes())
            m, raw = translate(
                binary, folder, name, scenarios[n], ["--trace-object-receipts"], solver=True
            )
            text = objects.questions(m, raw)[0]
            check(hashlib.sha256(text.encode()).hexdigest() == row["model"], "model")
            graph = classify(m)
            results[i] = {"graph": graph, "files": len(files), "model": row["model"]}
        origin = lookup(v5, i, row)
        if origin is not None:
            log, digest, k, model = origin
            with tarfile.open(log) as arc:
                data = arc.extractfile("./" + i + "/solver.log").read()
            check(hashlib.sha256(data).hexdigest() == digest, "log")
            results[i]["witness"] = first_receipt(model.read_text(), data, graph["entries"], k)
            results[i]["log"] = digest
    check(
        set(results) == set(frozen)
        and len(results) == 51
        and sum("witness" in x for x in results.values()) == 49,
        "results",
    )
    report = {
        "categories": Counter(x["graph"]["category"] for x in results.values()),
        "candidates": Counter(label for x in results.values() for label in x["graph"]["labels"]),
        "receipt": Counter(
            label for x in results.values() for label in x.get("witness", {}).get("labels", [])
        ),
        "missed": Counter(
            label for x in results.values() if "witness" not in x for label in x["graph"]["labels"]
        ),
        "relay_candidates": Counter(
            label for x in results.values() for label in x["graph"]["relay_candidates"]
        ),
    }
    print(report)
    (d / "previous.json").write_text(json.dumps(results, indent=2) + "\n")
    (d / "previous-summary.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
