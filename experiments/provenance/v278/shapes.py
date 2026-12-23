"""Aggregate syntax categories only. Never evaluate workflows or embedded expressions."""

import json
import re
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path

import yaml


def require(cond):
    if not cond:
        raise ValueError("structure or digest mismatch")


def values(v):
    if isinstance(v, dict):
        for elem in v.values():
            yield from values(elem)
    elif isinstance(v, list):
        for elem in v:
            yield from values(elem)
    elif isinstance(v, str):
        yield v


def classify(raw):
    doc = yaml.load(raw, Loader=yaml.BaseLoader)
    steps = doc["runs"]["steps"]
    require(doc["runs"]["using"] == "composite" and isinstance(steps, list))
    tags = set()
    for s in steps:
        if "id" in s:
            tags.add("id")
        u = s.get("uses", "").lower()
        if u.startswith(("actions/upload-artifact", "actions/download-artifact")):
            tags.add("artifact")
        if u.startswith("actions/cache"):
            tags.add("cache")
        for field, v in s.items():
            col = field if field in ("if", "with", "env", "run", "name") else "other"
            for text in values(v):
                if re.search(r"(?i)\bsteps\s*(\.|\[)", text):
                    tags.add("ref." + col)
                    keys = re.findall(
                        r"(?i)\bsteps\.([a-z_][\w-]*)\.(outputs\.[\w-]+|outcome|conclusion)\b",
                        text,
                    )
                    if not keys:
                        tags.add("other-step-syntax")
                    for _, part in keys:
                        val = part.lower()
                        known = {
                            "outputs.cache-hit",
                            "outputs.artifact-id",
                            "outputs.cache-primary-key",
                            "outputs.cache-matched-key",
                            "outcome",
                            "conclusion",
                        }
                        tags.add(val if val in known else "other-output")
                if re.search(r"(?i)\binputs\s*(\.|\[)", text):
                    tags.add("input." + col)
                if re.search(r"(?i)\bgithub_action\b|\bgithub\s*\.\s*action\b", text):
                    tags.add("action-identity")
                if field == "if" and "runner.os" not in text:
                    tags.add("other-if")
    if doc.get("outputs"):
        tags.add("output-declared")
    if not any(t.startswith("ref.") for t in tags):
        tags.add("no-step-ref")
    return tags


def compute(base):
    orig = json.loads((base / "results.json").read_bytes())
    require(len(orig) == 1000)
    distinct = {}
    inputs = {}
    for key, row in orig.items():
        if row.get("composite", {}).get("error") != "inner-id":
            continue
        arm = base / key / "composite"
        defs = json.loads((arm / "extra.json").read_bytes())
        bundle = set()
        for item in defs.values():
            path = arm / "definitions" / item["sha256"]
            require(
                path.parent == arm / "definitions"
                and str(Path(item["path"])) == str(path.relative_to(arm))
            )
            raw = path.read_bytes()
            h = sha256(raw).hexdigest()
            require(h == item["sha256"])
            if h not in distinct:
                distinct[h] = classify(raw)
            bundle.update(distinct[h])
        inputs[key] = bundle

    def groups(cases):
        out = defaultdict(Counter)
        for tags in cases.values():
            for scope in ["all"] + [f for f in ("artifact", "cache") if f in tags]:
                out[scope]["total"] += 1
                out[scope].update(tags)
                out[scope]["only_if"] = out[scope]["only_if"] + int(
                    {t for t in tags if t.startswith("ref.")} == {"ref.if"}
                )
        return out

    return {
        "sample": sha256((base / "results.json").read_bytes()).hexdigest(),
        "inputs": groups(inputs),
        "by_definition": groups(distinct),
        "yaml": yaml.__version__,
    }


if __name__ == "__main__":
    result = compute(Path(sys.argv[1]))
    p = Path(sys.argv[2])
    if not p.exists():
        with p.open("x") as out:
            json.dump(result, out, indent=2, sort_keys=True)
            out.write("\n")
    require(json.loads(p.read_text()) == result)
    for k in ("inputs", "by_definition"):
        for label, d in result[k].items():
            print(k, label, dict(d))
