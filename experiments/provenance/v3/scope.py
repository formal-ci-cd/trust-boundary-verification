"""Structural coverage of observation channels only. No solver probes or case ranking."""

import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from cohort_v3 import bound_file, lines, load, reconstruct
from levels import save
from objects import project as strip_objects
from receipt import compare_base, project


def classify(m):
    ops = [a for job in m["ir"]["jobs"] for s in job["steps"] for a in s["operations"]]
    media = {o["id"]: "cache" if o["cache"] else "artifact" for o in m["objects"]}
    source = {o["id"]: o["job"] for o in m["objects"]}
    run = [j["run"] for j in m["ir"]["jobs"]]
    result = {}
    for medium in sorted(set(media.values())):
        known = {x for x, y in media.items() if y == medium}
        named = [x for x in m["members"] if x["object"] in known and x["relative_path"]]
        receipts = [x for x in m.get("member_receipts", []) if x["object"] in known]
        container = [x for x in m.get("object_receipts", []) if x["object"] in known]
        if medium == "cache":
            retrieval = any(x["kind"] == "Cache" and x["restore"] and not x["lookup"] for x in ops)
        else:
            retrieval = any(x["kind"] == "Download" for x in ops)
        result[medium] = dict(
            sources=len(known),
            retrieval=retrieval,
            members=len(named),
            receipts=len(receipts),
            objects=len(container),
            objects_across=sum(run[x["job"]] != run[source[x["object"]]] for x in container),
            across=sum(run[x["job"]] != run[source[x["object"]]] for x in receipts),
        )
    return result


def stats(rows):
    result = Counter()
    reading = [x for x in rows if "failure" not in x]
    result["inputs"] = len(rows)
    result["accepted"] = len(reading)
    for row in reading:
        result["any_object_receipt"] += any(x["objects"] for x in row.values())
        result["any_named"] += any(x["members"] for x in row.values())
        result["any_receipt"] += any(x["receipts"] for x in row.values())
        result["any_retrieval"] += any(x["retrieval"] for x in row.values())
        for medium, data in row.items():
            result[medium] += 1
            for key in ["retrieval", "members", "receipts", "across", "objects", "objects_across"]:
                result[medium + "_" + key] += int(bool(data[key]))
            if not data["retrieval"]:
                stage = "no_retrieval"
            elif not data["members"]:
                stage = "no_name"
            elif not data["receipts"]:
                stage = "no_receipt"
            else:
                stage = "represented"
            result[medium + "__" + stage] += 1
    return dict(result)


def run(binary, old, root, dest):
    dest.mkdir()
    rows = lines(root / "accepted/rows.jsonl")
    reference = load(root / "receipt3/records.json")
    single = []
    double = []
    for i, files, name, _ in reconstruct(old, root):
        if not rows[i].get("objects"):
            continue
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            for n, p in files.items():
                shutil.copyfile(p, d / n)
            source = "./" + name
            opts = ["--trace-member-receipts", "--trace-object-receipts"]
            if rows[i]["mode"] != "standard":
                opts += ["--no-job-limit"]
            if rows[i]["size"] > 1048576 or rows[i]["mode"] in ("shared", "compact"):
                opts += ["--constrain-cache-priority", "--share-cache-save-guards"]
            subprocess.run(
                [binary, "compile", source, *opts, "--output", "model.smv"],
                cwd=d,
                capture_output=True,
                preexec_fn=bound_file,
                check=True,
            )
            m = load(d / "model.smv.map.json")
            raw = (root / "invariants" / f"{i}.smv").read_text().rsplit("\nDEFINE\n", 1)[0]
            if (
                compare_base(project(strip_objects((d / "model.smv").read_text())), raw)
                != reference[len(single)]["baseline"]
            ):
                raise ValueError("different original model")
            one = classify(m)
            single.append(one)
            if "cache" not in one:
                continue
            cmd = [
                binary,
                "compile",
                source,
                source,
                "--trace-member-receipts",
                "--trace-object-receipts",
                "--no-job-limit",
                "--constrain-cache-priority",
                "--share-cache-save-guards",
                "--output",
                "twice.smv",
            ]
            p = subprocess.run(cmd, cwd=d, capture_output=True, preexec_fn=bound_file)
            if p.returncode:
                double.append(dict(failure=p.returncode))
            else:
                twin = load(d / "twice.smv.map.json")
                if len(twin["ir"]["workflows"]) != 2:
                    double.append(dict(failure="not-two-runs"))
                else:
                    double.append(classify(twin))
    if len(single) != 107 or sum(any(y["receipts"] for y in x.values()) for x in single) != 5:
        raise ValueError("denominator changed")
    r = dict(
        single=stats(single),
        repeated=stats(double),
        failures=dict(Counter(str(x["failure"]) for x in double if "failure" in x)),
    )
    print(r)
    save(dest / "summary.json", r)
    save(dest / "observations.json", dict(single=single, repeated=double))


if __name__ == "__main__":
    run(*(Path(p).resolve() for p in sys.argv[1:]))
