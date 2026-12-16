"""Reject any delta except the removal of independently chosen Cache occupancy."""

import json
import re
import sys
from pathlib import Path

from pins import sha


def verify(d):
    a, b = [json.loads((d / (n + ".smv.map.json")).read_text()) for n in ("before", "after")]
    changes = a["variables"].keys() - b["variables"].keys()
    if not changes:
        raise ValueError("empty pin migration")
    for name in changes:
        if (
            not re.fullmatch("object_[0-9]+_member_v_present_save_choice", name)
            or a["variables"][name]["kind"] != "IVAR"
        ):
            raise ValueError("unrelated field")
        del a["variables"][name]
    if a != b:
        raise ValueError("map drift")
    lines = []
    pattern = re.compile(r"\((object_\d+_member_v_present_save_choice) & ")
    for line in (d / "before.smv").read_text().splitlines(keepends=True):
        if line.strip().removesuffix(" : boolean;") in changes:
            continue
        while m := pattern.search(line):
            if m[1] not in changes:
                raise ValueError("unrecognized choice")
            depth = 0
            for i in range(m.start(), len(line)):
                depth += (line[i] == "(") - (line[i] == ")")
                if depth == 0:
                    break
            if depth != 0:
                raise ValueError("parentheses")
            prefix = line[: m.start()]
            if prefix.endswith(" | "):
                prefix = prefix[:-3]
            elif prefix.endswith((" : ", " : (")):
                prefix += "TRUE"
            else:
                raise ValueError("unrelated change")
            line = prefix + line[i + 1 :]
        lines.append(line)
    expected = "".join(lines)
    actual = (d / "after.smv").read_text()
    if expected != actual:
        for a, b in zip(expected.splitlines(), actual.splitlines()):
            if a != b:
                print(d.name, a[:130], b[:130])
                break
        raise ValueError("unexplained SMV difference")
    return len(changes)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    rows = json.loads((root / "rows.json").read_text())
    if len(rows) != 12:
        raise ValueError("case count")
    for k, v in rows.items():
        for field, suffix in [("smv", ".smv"), ("map", ".smv.map.json")]:
            if [sha(root / k / (n + suffix)) for n in ["before", "after"]] != v[field]:
                raise ValueError("drift")
        print(k, verify(root / k))
