"""Check that optional receipt instrumentation is a pure extension on the archived sample."""

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v18"))
from cohort import compile_one, digest, read, require, write

HISTORY = r"(?:(?:cache_residual_)?receipt_window_(?:skip_only|adjacent)_(?:allow|deny)|cache_residual_saved_object_\d+)"
DEFINITION = r"(?:cache_residual_)?window_(?:before|received)_j\d+_s\d+"


def is_latch(line):
    # Multi-branch event conditions embed case ... esac in the guard.
    if not line.startswith("    ") or not line.endswith(" : TRUE;\n"):
        return False
    guard = line[4 : -len(" : TRUE;\n")]
    level = 0
    for token in re.findall(r"\b(?:case|esac)\b|[:;]", guard):
        if token == "case":
            level += 1
        elif token == "esac":
            level -= 1
            if level < 0:
                return False
        elif not level:
            return False
    return bool(guard) and level == 0


def project(source, model, prev, current):
    extra = set(current["variables"]) - set(prev["variables"])
    props = set(current["properties"]) - set(prev["properties"])
    for name in extra:
        item = current["variables"].pop(name)
        require(
            re.fullmatch(HISTORY, name)
            and (item["kind"], item["domain"], item["initial"])
            == ("VAR", "boolean", "FALSE"),
            "variable",
        )
    for name in props:
        require(
            name.startswith("no_")
            and name[3:] in extra
            and current["properties"].pop(name) == "AG !" + name[3:],
            "property",
        )
    stats = {"states": len(extra), "new_properties": len(props)}
    for key in ["receipt_windows", "cache_residual_windows"]:
        stats[key] = len(current.pop(key))
    require(prev == current, "manifest")
    old_names = set(re.findall(r"\b(?:" + HISTORY + "|" + DEFINITION + r")\b", source))
    require(not old_names, "collision")
    baseline = iter(source.splitlines(keepends=True))
    lines = iter(model.splitlines(keepends=True))
    seen = {k: set() for k in ["declare", "initial", "next", "check", "define"]}
    for line in lines:
        if m := re.fullmatch(r"  (" + HISTORY + r") : boolean;\n", line):
            kind = "declare"
        elif m := re.fullmatch(r"  init\((" + HISTORY + r")\) := FALSE;\n", line):
            kind = "initial"
        elif m := re.fullmatch(r"  next\((" + HISTORY + r")\) := case\n", line):
            kind = "next"
            guards = 0
            for expr in lines:
                if expr == "    TRUE : " + m[1] + ";\n":
                    break
                require(is_latch(expr), "non-latching update")
                guards += 1
            require(
                guards > 0 and next(lines, None) == "  esac;\n", "incomplete update"
            )
        elif m := re.fullmatch(
            r"CTLSPEC NAME (no_" + HISTORY + r") := AG !(\w+);\n", line
        ):
            kind = "check"
            require(m[1] == "no_" + m[2], "target")
        elif m := re.fullmatch(r"  (" + DEFINITION + r") := [^;\n]+;\n", line):
            kind = "define"
        else:
            require(next(baseline, None) == line, "prior SMV differed")
            continue
        require(m[1] not in seen[kind], "duplicate")
        seen[kind].add(m[1])
    require(next(baseline, None) is None, "truncated")
    require(
        extra == seen["declare"] == seen["initial"] == seen["next"]
        and props == seen["check"],
        "state drift",
    )
    return stats


def verify(a, key, neg):
    old = a.root / "cohort/free" / key
    d = a.dest / key
    if not a.audit:
        row = compile_one(
            a.binary.resolve(),
            a.dest,
            old / "input.yml",
            key,
            ["--trace-cache-residuals"],
        )
        write(d / "compile.json", row)
    row = read(d / "compile.json")
    require(
        row["input"] == digest(old / "input.yml") == digest(d / "input.yml")
        and row["exit"] == 0,
        "input",
    )
    require(
        row["mapping"] == digest(d / "model.smv.map.json")
        and row["model"] == digest(d / "model.smv"),
        "build",
    )
    original = (old / "model.smv").read_bytes().decode()
    added = (d / "model.smv").read_bytes().decode()
    before = read(old / "model.smv.map.json")
    manifest = d / "model.smv.map.json"
    stats = project(original, added, before, read(manifest))
    if neg:
        mutations = [
            added.replace("init(pc_j0) := waiting;", "init(pc_j0) := done;", 1),
            added.replace("AG !", "AG ", 1),
            added.replace("next(file_j", "next(broken_j", 1),
            added + "TRANS FALSE\n",
            added.replace("init(receipt_window_", "init(altered_", 1),
        ]
        for sample in mutations:
            require(sample != added, "missing mutation")
            try:
                project(original, sample, before, read(manifest))
            except ValueError:
                continue
            raise ValueError("tampering missed")
    return {**stats, "flat": row["flat"]}


def main(a):
    sample = [r for r in read(a.root / "cohort/records.json") if r.get("media")]
    require(len(sample) == len({r["key"] for r in sample}) == 92, "denominator")
    if not a.audit:
        a.dest.mkdir()
    result = {}
    counts = Counter()
    for r in sorted(sample, key=lambda z: z["bytes"]):
        k = r["key"]
        src = a.root / "cohort/free" / k
        require(
            digest(src / "model.smv") == r["model"]
            and digest(src / "model.smv.map.json") == r["mapping"],
            "baseline",
        )
        item = verify(a, k, k == "confirm-017")
        result[k] = item
        counts["same"] += 1
        counts["flattened"] += int(item["flat"])
        counts["has_site"] += int(item["receipt_windows"] > 0)
        counts["has_cache_site"] += int(item["cache_residual_windows"] > 0)
        print(k, item, flush=True)
    summary = {"binary": digest(a.binary), "counts": dict(counts), "mutations": 5}
    require("confirm-017" in result, "negative control missing")
    if not a.audit:
        write(a.dest / "report.json", summary)
        write(a.dest / "rows.json", result)
    require(
        read(a.dest / "report.json") == summary
        and read(a.dest / "rows.json") == result,
        "output",
    )
    print(summary)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ("binary", "root", "dest"):
        p.add_argument(name, type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
