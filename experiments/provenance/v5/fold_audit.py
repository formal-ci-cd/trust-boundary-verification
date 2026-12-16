"""Independently replay the textual differences, with an outside-in proof of each guard."""

import json
import re
import sys
from pathlib import Path

from check_models import digest, require


def source_of_false(x):
    # Follow just the left edge of the tree. A subexpression can contribute
    # false only if it is the entire expression or a positive conjunct.
    x = x.strip()
    m = re.match(r"^([ (]*)(FALSE|object_[0-9]+|cache_(?:save_)?guard_[0-9]+)\b", x)
    if not m:
        return None
    depth = left = m[1].count("(")
    is_first = True
    for op in re.findall(r"[()]|[^()]+", x[m.end() :]):
        if op == "(":
            if is_first:
                return None
            depth += 1
        elif op == ")":
            depth -= 1
            if depth < 0:
                return None
            if depth < left:
                left = depth
                is_first = True
        elif depth == left:
            if not op.strip():
                continue
            if is_first and not op.lstrip().startswith("&"):
                return None
            if re.search(r"[|<>;:?]|\b(xor|xnor|case|esac|union)\b", op):
                return None
            is_first = False
    return m[2] if depth == 0 else None


def audit(old, new):
    rewritten = new.splitlines()
    stop = len(rewritten)
    seeds = set()
    while stop and rewritten[stop - 1].startswith("INVAR !"):
        stop -= 1
        require(re.fullmatch(r"INVAR !object_\d+", rewritten[stop]), "unexpected constraint")
        seeds.add(rewritten[stop][7:])
    pos = 0
    refs = {}
    removed = set()
    dropped = 0
    for line in old.splitlines():
        if pos < stop and line == rewritten[pos]:
            pos += 1
            continue
        if line.startswith("  cache_"):
            name, oldrhs = line.strip().split(" := ")
            require(
                oldrhs.endswith(";")
                and rewritten[pos] == "  " + name + " := FALSE;"
                and name not in refs,
                "definition",
            )
            pos += 1
            refs[name] = source_of_false(oldrhs[:-1])
        elif line.startswith("TRANS ") and line.count(" -> ") == 1:
            dropped += 1
            removed.add(source_of_false(line[6:].partition(" -> ")[0]))
        else:
            require(
                line.startswith("    ")
                and line.endswith(";")
                and " : " in line
                and "case " not in line,
                "arm",
            )
            dropped += 1
            removed.add(source_of_false(line.partition(" : ")[0]))
    require(pos == stop, "unmatched text")
    false = {"FALSE", *seeds}
    while True:
        more = {k for k, v in refs.items() if v in false} - false
        if not more:
            break
        false.update(more)
    require(removed <= false and refs.keys() <= false, "unsupported simplification")
    return {"defs": len(refs), "dropped": dropped, "excluded": len(seeds)}


def control():
    positive = "  cache_guard_0 := (object_1 & test);\n    cache_guard_0 : TRUE;\n"
    new = "  cache_guard_0 := FALSE;\nINVAR !object_1\n"
    require(audit(positive, new)["dropped"] == 1, "control")
    for original, modified in [
        (positive, new.replace("object_1", "object_2")),
        (positive.replace(" & ", " | "), new),
        (positive.replace(" & ", " -> "), new),
        (positive.replace("object_1", "!object_1"), new),
        (positive.replace("cache_guard_0 :", "cache_guard_1 :"), new),
        (positive.replace("(object_1 & test)", "(object_1 & test) = FALSE"), new),
        (positive.replace("object_1", "cache_guard_0"), new),
    ]:
        try:
            audit(original, modified)
        except ValueError:
            continue
        raise ValueError("accepted a faulty simplification")


def main(root):
    control()
    folder = root / "fold"
    checks = {}
    for label, kind, i in [
        ("small", "object", 328),
        ("object", "object", 238),
        ("save", "save", 238),
    ]:
        base = root / "focus" / kind / f"{i}.smv"
        fast = folder / label / f"{i}.smv"
        counts = audit(base.read_text(), fast.read_text())
        print(label, counts, flush=True)
        checks[label] = {
            "stats": counts,
            "input": digest(base),
            "result": digest(fast),
            "before": base.stat().st_size,
            "after": fast.stat().st_size,
        }
    (folder / "audit.json").write_text(json.dumps(checks, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
