"""Check a sufficient syntactic simulation rule, not arbitrary SMV equivalence."""

import re
import sys
from collections import Counter
from pathlib import Path

from paired import get, index
from scan import digest, require, write

FLAG = r"upload_filtered_j\d+_\d+"
EXTRA = re.compile(rf"  (?:choose_)?{FLAG} : boolean;")


def project(text, rows):
    expected = {r["input_empty"]: r for r in rows}
    require(len(expected) == len(rows), "duplicate input predicate")
    guards = {
        f"TRANS actor = {r['job'] + 1} -> !{n}"
        for n, r in expected.items()
        if r["assumed"]
    }
    require(len(guards) == sum(r["assumed"] for r in rows), "missing assumption")
    flags = set(re.findall(rf"^  ({FLAG}) : boolean;$", text, re.MULTILINE))
    initial, updates, names, props = set(), set(), set(), set()
    lines = iter(text.splitlines())
    core = []
    for s in lines:
        if EXTRA.fullmatch(s):
            continue
        if t := re.fullmatch(rf"  init\(({FLAG})\) := FALSE;", s):
            require(t[1] not in initial, "duplicate init")
            initial.add(t[1])
            continue
        if t := re.fullmatch(rf"  next\(({FLAG})\) := (case|\1;)", s):
            require(t[1] not in updates, "duplicate update")
            updates.add(t[1])
            if t[2] == "case":
                for arm in lines:
                    if arm == f"    TRUE : {t[1]};":
                        require(next(lines) == "  esac;", "total case")
                        break
                    require(
                        arm.endswith(f" : choose_{t[1]};") and "next(" not in arm,
                        "next value",
                    )
                else:
                    raise ValueError("unterminated case")
            continue
        if t := re.fullmatch(r"  (upload_j\d+_s\d+_input_empty) := (.*);", s):
            n = t[1]
            prefix = "(" + expected[n]["empty"] + " & !("
            require(
                n not in names and t[2].startswith(prefix) and t[2].endswith("))"),
                "positive input must include any selected input",
            )
            # No trailing disjunct outside the negated expression.
            depth = 0
            for char in t[2][len(prefix) : -2]:
                depth += (char == "(") - (char == ")")
                require(depth >= 0, "escaped conjunct")
            require(depth == 0, "unclosed conjunct")
            names.add(n)
            continue
        if t := re.fullmatch(
            r"CTLSPEC NAME no_(upload_j\d+_s\d+_input_empty) := AG !\1;", s
        ):
            props.add(t[1])
            continue
        if s in guards:
            guards.remove(s)
            continue
        core.append(s)
    require(
        not guards and initial == updates == flags and names == props == set(expected),
        "incomplete projection",
    )
    return core, len(flags)


def verify(root):
    records = index(root / "input")
    watch = index(root / "watch")
    stats = Counter()
    for label in ["watch", "off", "strict"]:
        prior, now = index(root / label), index(root / (label + "2"))
        for key, r in prior.items():
            z = now[key]
            for field in ["source", "exit", "mapping", "model"]:
                require(r.get(field) == z.get(field), "version drift " + key)
    for key, current in records.items():
        r = watch[key]
        for field in [
            "source",
            "exit",
            "named",
            "media",
            "material",
            "layouts",
            "objects",
        ]:
            require(r.get(field) == current.get(field), f"{key}: {field}")
        if r["exit"]:
            continue
        require(current["flat"], "input mode cannot be flattened")
        stats["flattened"] += 1
        if r["model"] == current["model"]:
            stats["identical"] += 1
            continue
        wd = root / "input" / key
        m = get(wd / "model.smv.map.json")
        data = m["upload_presence"]
        require(digest(wd / "model.smv") == current["model"], key)
        core, extra = project((wd / "model.smv").read_text(), data)
        require(
            core == (root / "watch" / key / "model.smv").read_text().splitlines(), key
        )
        require(
            [{k: v for k, v in x.items() if k != "input_empty"} for x in data]
            == get(root / "strict" / key / "model.smv.map.json")["upload_presence"],
            key,
        )
        stats["checked_projection"] += 1
        stats["extra_states"] += extra
        stats["with_extra_state"] += bool(extra)
    return dict(stats)


if __name__ == "__main__":
    result = verify(Path(sys.argv[1]))
    print(result)
    write(Path(sys.argv[2]), result)
