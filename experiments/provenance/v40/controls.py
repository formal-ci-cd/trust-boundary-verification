"""Compare one synthetic path token at a time, without running any step."""

import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from tally import V, annotate, grade, read, require

sys.path.insert(0, str(V / "v16"))
from scan import run, write

ACTIONS = {
    "upload-artifact": "Upload",
    "download-artifact": "Download",
    "cache": "Cache",
    "cache/restore": "Cache",
    "cache/save": "Cache",
}
CASES = {
    "literal": "store",
    "workspace": "github.workspace",
    "matrix": "matrix.directory",
    "workflow-env": "env.FOLDER",
    "job-env": "env.LOCAL",
    "output": "steps.mark.outputs.folder",
    "runtime-env": "env.LATER",
    "step-env": "env.FIXED",
}


def body(action, mode):
    text = CASES[mode]
    path = (
        text
        if mode == "literal"
        else "$" + "{{ " + text + " }}" + ("/store" if mode == "workspace" else "")
    )
    arg = "key: colour" if action.startswith("cache") else "name: colour"
    return f"""on: push
env:
  FOLDER: store
jobs:
  example:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        directory: [store]
    env:
      LOCAL: store
    steps:
      - id: mark
        run: |
          mkdir -p store
          echo blue > store/color.txt
          echo "folder=store" >> "$GITHUB_OUTPUT"
          echo "LATER=store" >> "$GITHUB_ENV"
      - uses: actions/{action}@v4
        env:
          FIXED: store
        with:
          {arg}
          path: {path}
"""


def main(binary, d):
    d.mkdir()
    opts = SimpleNamespace(destination=d, mode="assume-upload-input", flatten=True)
    data = {}
    counts = Counter()
    for action, op in ACTIONS.items():
        for mode in CASES:
            name = action.replace("/", "-") + "-" + mode
            source = d / (name + ".yml")
            source.write_text(body(action, mode))
            row = run(binary.resolve(), opts, (name, source))
            require(row.get("flat"), "translation " + name)
            m = read(d / name / "model.smv.map.json")
            [s] = annotate(
                [{"src": "jobs.example.steps[1]", "action": action}], m, "input.yml"
            )
            require(s["n"] == 1, "expansion")
            [job] = m["ir"]["jobs"]
            matched = [x for x in job["steps"][1]["operations"] if x["kind"] == op]
            paths = [
                p
                for x in matched
                for p in (x["paths"] if op == "Upload" else [x["path"]])
            ]
            status = grade(s)
            if status == "all":
                require(
                    paths == ["/workspace/store"],
                    "wrong path " + name + " " + repr(paths),
                )
                counts[mode] += 1
            else:
                require(status == "none" and not paths, "not localized")
            data[name] = {
                "role": status,
                "paths": paths,
                "diagnostics": s["diag"],
                "model": row["model"],
            }
    write(d / "summary.json", {"all": counts, "cases": data})
    print(counts)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
