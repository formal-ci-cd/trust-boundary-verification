"""Two ordinary writes exchange places around a constant-location read. No executable harness."""

import hashlib
import json
import sys
from collections import Counter
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v18"))
from cohort import digest, require, write


def render(medium, event, scope, colour, inline, replace):
    group = (
        ("name: Colors\n" if medium == "cross" else "") + "on: " + event + "\njobs:\n"
    )
    group += """  a:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      actions: read
    steps:
      - run: |
          mkdir -p store
          echo blue > store/color.txt
"""
    if medium == "cache":
        group += """      - uses: actions/cache/save@v4
        with: {key: color, path: store}
"""
    else:
        group += """      - uses: actions/upload-artifact@v4
        with: {name: color, path: store/color.txt}
"""
    second = ""
    if medium == "cross":
        second = """name: View
on:
  workflow_run:
    workflows: [Colors]
    types: [completed]
jobs:
"""
    second += (
        "  b:\n"
        + ("    needs: a\n" if medium != "cross" else "")
        + """    runs-on: ubuntu-latest
    permissions:
      contents: """
        + scope
        + """
      actions: read
    steps:
"""
    )
    if medium == "cache":
        second += """      - uses: actions/cache/restore@v4
        with: {key: color, path: store}
"""
    else:
        second += """      - uses: actions/download-artifact@v4
        with:
          name: color
          path: store
"""
        if medium == "cross":
            second += (
                "          run-id: $"
                + "{{ github.event.workflow_run.id }}\n          github-token: $"
                + "{{ github.token }}\n"
            )
    ops = [
        "echo warm > note.txt",
        "cat store/color.txt",
        "echo " + colour + " > store/color.txt",
    ]
    if replace:
        ops.reverse()
    if inline:
        second += "      - run: |\n" + "".join("          " + s + "\n" for s in ops)
    else:
        second += "".join("      - run: " + s + "\n" for s in ops)
    return [group, second] if medium == "cross" else [group + second]


def expected(event, scope, replace):
    untrusted = event == "pull_request"
    authorized = scope == "write"
    linked = untrusted and not replace
    values = {
        "initial": True,
        "save": True,
        "receipt": True,
        "untrusted": untrusted,
        "l1": authorized and untrusted,
        "step_success": True,
        "receipt_success": True,
        "origin": linked,
        "l2": linked and authorized,
        "l2_done": linked and authorized,
    }
    return {k: "reach" if v else "unreachable" for k, v in values.items()}


def main(d):
    d.mkdir()
    records = {}
    for num, (med, event, scope, colour, inline) in enumerate(
        product(
            ["cross", "artifact", "cache"],
            ["pull_request", "push"],
            ["write", "read"],
            ["blue", "red"],
            [False, True],
        )
    ):
        base = f"p{num:02d}"
        arr = []
        for change in [False, True]:
            key = base + ("-b" if change else "-a")
            data = render(med, event, scope, colour, inline, change)
            arr.append("".join(data).splitlines())
            token = hashlib.sha256(json.dumps(data).encode()).hexdigest()[:16]
            folder = (
                d / "static/inputs" / str(int(change)) / token / ".github/workflows"
            )
            folder.mkdir(parents=True)
            for i, body in enumerate(data):
                (folder / (str(i) + ".yml")).write_text(body)
            records[key] = {
                "pair": base,
                "id": token,
                "medium": med,
                "trigger": event,
                "right": scope,
                "color": colour,
                "inline": inline,
                "early_overwrite": change,
                "inputs": {p.name: digest(p) for p in folder.iterdir()},
                "expect": expected(event, scope, change),
            }
        require(Counter(arr[0]) == Counter(arr[1]), "lines")
        diffs = [i for i, (x, y) in enumerate(zip(*arr, strict=True)) if x != y]
        require(
            len(diffs) == 2
            and diffs[1] == diffs[0] + 2
            and "cat store/color.txt" in arr[0][diffs[0] + 1],
            "order",
        )
    require(len(records) == len({r["id"] for r in records.values()}) == 96, "cases")
    for sub in ["zizmor", "codeql"]:
        (d / "static" / sub).mkdir()
    write(d / "plan.json", records)
    print(digest(d / "plan.json"))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
