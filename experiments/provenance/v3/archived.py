"""Hash comparison only for the archived, previously evaluated 20+2 input versions."""

import csv
import json
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from cohort_v3 import bound_file, digest, load

EXP = Path(__file__).resolve().parents[2]


def compile_hash(binary, files, options):
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        cmd = [binary, "compile", *files, *options, "--output", "model.smv"]
        cwd = d
        if "--composite-sources" in options:
            cwd = EXP.parent
            cmd[-1] = str(d / "model.smv")
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, preexec_fn=bound_file)
        if p.returncode:
            return dict(status="error", exit=p.returncode)
        mapping = load(d / "model.smv.map.json")
        return dict(
            status="converted",
            model=digest(d / "model.smv"),
            jobs=len(mapping["ir"]["jobs"]),
            objects=len(mapping["objects"]),
            diagnostics=dict(Counter(r["code"] for r in mapping["ir"]["diagnostics"])),
        )


def compare(before, after, prior):
    return dict(
        previous=before.get("model") == prior,
        current=after.get("model") == prior,
        unchanged=before["status"] == after["status"] == "converted"
        and before["model"] == after["model"],
        status=after["status"],
        object_count_same=before.get("objects") is not None
        and before.get("objects") == after.get("objects"),
        job_count_same=before.get("jobs") is not None and before.get("jobs") == after.get("jobs"),
        diagnostic_counts_same=before.get("diagnostics") is not None
        and before.get("diagnostics") == after.get("diagnostics"),
    )


def run(old, new, packet, tan):
    index = packet / "index.json"
    if digest(index) != "ff1120c0bf124de1a32d4703f2d99f325012cd225d231b2dcf6970e7c56d638e":
        raise ValueError("wrong prior cohort")
    groups = {}
    for item in load(index):
        p = packet / item["path"]
        if digest(p) != item["sha256"]:
            raise ValueError("unexpected YAML bytes")
        groups.setdefault(item["case"] + "-" + item["version"], []).append(p)
    with (EXP / "public-cases/registry/evaluation/xeon-results.csv").open() as f:
        pins = {r["id"]: r["model_sha256"] for r in csv.DictReader(f)}
    if len(groups) != 20 or groups.keys() != pins.keys():
        raise ValueError("changed cohort")
    with (EXP / "public-cases/registry/evaluation/boundary-results.csv").open() as f:
        latest = {r["id"]: r["model_sha256"] for r in csv.DictReader(f) if r["mode"] == "base"}
    output = {}
    for name, paths in groups.items():
        flags = [
            "--repository-visibility",
            "public",
            "--send-write-tokens",
            "false",
            "--no-job-limit",
            "--trace-uses",
        ]
        if name.startswith("cilium-"):
            flags += ["--cache-policy", "github-historical-2025"]
        # preserve the canonical input basenames; never execute the workflows
        with tempfile.TemporaryDirectory() as tmp:
            files = []
            for p in paths:
                dst = Path(tmp) / p.stem
                if dst.exists():
                    raise ValueError("collision")
                shutil.copyfile(p, dst)
                files.append(dst)
            v1, v2 = [compile_hash(b, files, flags) for b in (old, new)]
            output[name] = compare(v1, v2, pins[name])
            output[name].update(
                previous_boundary=v1.get("model") == latest[name],
                current_boundary=v2.get("model") == latest[name],
            )
    base = EXP / "stage4/composite"
    frozen = load(base / "comparison.json")
    for name in ("pre-incident", "mitigation"):
        root = tan / "inputs" / name
        for path, h in frozen["current"][name]["files"].items():
            if digest(root / path) != h:
                raise ValueError("source drift")
        files = [root / ".github/workflows" / x for x in ("bundle-size.yml", "release.yml")]
        flags = [
            "--scenario",
            base / (name + ".json"),
            "--trace-uses",
            "--composite-sources",
            base / "same-store.json",
        ]
        output["reference-" + name] = compare(
            compile_hash(old, files, flags),
            compile_hash(new, files, flags),
            frozen["models"][name + "-bound"]["model"],
        )
    return output


if __name__ == "__main__":
    out = run(*(Path(x).resolve() for x in sys.argv[1:5]))
    with Path(sys.argv[5]).open("x") as f:
        json.dump(out, f, indent=2, sort_keys=True)
    print(Counter(tuple(v.items()) for v in out.values()))
