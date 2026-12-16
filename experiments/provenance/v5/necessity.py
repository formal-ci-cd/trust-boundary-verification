"""Detect a newly present object without any of its own prior residuals."""

import json
import re
import sys
from pathlib import Path

from strengthen import digest, dsub, load, probe, require


def monitor(src):
    labels = re.findall(r"^  (object_\d+) : boolean;", src, re.MULTILINE)
    require(len(labels) == len(set(labels)) > 0, "objects")
    guards = dict(re.findall(r"^  (cache_save_guard_\d+) := (.+);$", src, re.MULTILINE))
    bad = []
    counts = []
    for label in labels:
        line = re.findall(
            r"^  next\("
            + label
            + r"\) := case\n    (.+) : TRUE;\n    TRUE : "
            + label
            + r";\n  esac;",
            src,
            re.MULTILINE,
        )
        require(len(line) == 1 and f"init({label}) := FALSE;" in src, "shape")
        expr = guards.get(line[0], line[0])
        flags = sorted(set(re.findall(r"\bcache_other_j\d+_\d+\b", expr)))
        counts.append(len(flags))
        state = "v5_previous_" + label
        src += (
            f"\nVAR\n  {state} : boolean;\nASSIGN\n  init({state}) := FALSE;\n  next({state}) := "
            + " | ".join([label, *flags])
            + ";\n"
        )
        bad.append(f"({label} & !{state})")
    src += "\nDEFINE\n  v5_without_prior := " + " | ".join(bad) + ";\n"
    return src, counts, labels


def run(root, target, mode):
    if mode == "control":
        target.mkdir()
        result = {}
        for fixture, want in [("known", "false"), ("opaque", "true")]:
            wd = dsub(target, fixture)
            f = root / "full5/regions-sat" / ("explicit-directory-" + fixture) / "plain.smv"
            src = f.read_text()
            mod, c, labels = monitor(src)
            require(len(labels) == 2 and bool(sum(c)) == (fixture == "opaque"), "control flags")
            proof = probe(mod, [], wd, want, "v5_without_prior")
            live = probe(
                src + "\nDEFINE\n  v5_new := " + " | ".join(labels) + ";\n",
                [],
                dsub(wd, "live"),
                "false",
                "v5_new",
            )
            result[fixture] = {"live": live, "proof": proof}
        (target / "control.json").write_text(json.dumps(result))
    else:
        old = load(Path("outputs/provenance-v4/xeon/final.json"))["save"]
        new = load(root / "c5/initial.json")["save"]
        result = load(target / "control.json")
        for i, row in new.items():
            if old[i]["existence"] != "absent" or row["existence"] != "present":
                continue
            f = root / "c5/save" / (i + ".smv")
            require(digest(f) == row["model"], "model")
            mod, c, labels = monitor(f.read_text())
            require(min(c) > 0, "no residuals")
            proof = probe(mod, [], dsub(target, i), "true", "v5_without_prior")
            print(len(labels), sum(c), proof["result"])
            result["example-" + str(len(labels))] = {
                "objects": len(labels),
                "flag_mentions": sum(c),
                "source": digest(f),
                "proof": proof,
            }
        require(len(result) == 4, "cases")
        (target / "results.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
