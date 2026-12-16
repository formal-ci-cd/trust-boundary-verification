"""A/C relay words and one run boundary at each possible hop. Generate data only."""

import hashlib
import json
import sys
from itertools import product
from pathlib import Path


def generate(word, boundary, operation, permission, seed):
    files = []
    for j in range(len(word) + 1):
        if not j:
            files.append("name: Origin\non: push\njobs:\n")
        elif boundary == j:
            files.append(
                'name: Other\non:\n  workflow_run:\n    workflows: ["Origin"]\n    types: [completed]\njobs:\n'
            )
        needs = f"    needs: task{j - 1}\n" if j and j != boundary else ""
        scope = permission if j == len(word) else "read"
        body = f"""  task{j}:
{needs}    runs-on: ubuntu-latest
    permissions:
      contents: {scope}
      actions: read
    steps:
"""
        if j == 0:
            body += f"      - run: |\n          mkdir -p store\n          echo {seed} > store/item.txt\n"
        elif word[j - 1] == "C":
            body += f"""      - uses: actions/cache/restore@v4
        with:
          path: store
          key: piece-{j - 1}
"""
        else:
            body += f"""      - uses: actions/download-artifact@v4
        with:
          path: store
          name: piece-{j - 1}
"""
            if j == boundary:
                body += (
                    "          run-id: "
                    + "$"
                    + "{{ github.event.workflow_run.id }}\n          github-token: "
                    + "$"
                    + "{{ secrets.GITHUB_TOKEN }}\n"
                )
        if j == len(word):
            if operation == "replace":
                body += "      - run: echo amber > store/item.txt\n"
            value = "fixed" if operation == "constant" else '"$v"'
            body += f"""      - run: |
          v=$(cat store/item.txt)
          echo {value} > decision
"""
        elif word[j] == "A":
            body += f"""      - uses: actions/upload-artifact@v4
        with:
          path: store/item.txt
          name: piece-{j}
"""
        else:
            body += f"""      - uses: actions/cache/save@v4
        with:
          path: store
          key: piece-{j}
"""
        files[-1] += body
    runs = [
        {
            "run": "run0",
            "event": "push",
            "base_branch": "main",
            "default_branch": "main",
            "workflow_present": True,
        }
    ]
    if boundary:
        runs.append(
            {
                "run": "run1",
                "event": "workflow_run",
                "base_branch": "main",
                "default_branch": "main",
                "workflow_present": True,
            }
        )
    return files, {
        "operation_outcome": True,
        "cache_inventory_complete": True,
        "repository_default_write": False,
        "repository_visibility": "public",
        "runs": runs,
    }


def cases():
    for n in range(1, 4):
        for chars in product("AC", repeat=n):
            word = "".join(chars)
            for split, op, scope in product(
                range(n + 1), ["forward", "constant", "replace"], ["read", "write"]
            ):
                yield f"{word}-{split}-{op}-{scope}", (word, split, op, scope)


def main(d):
    d.mkdir()
    rows = {}
    for key, (w, s, o, r) in cases():
        row = {}
        for label, color in [("a", "amber"), ("b", "blue")]:
            parts, opts = generate(w, s, o, r, color)
            row[label] = {f"{j}.yml": src for j, src in enumerate(parts)}
            row[label]["scenario.json"] = json.dumps(opts, sort_keys=True)
        linked = o != "replace"
        changed = o == "forward"
        row["expect"] = {
            "complete": True,
            "linked": linked,
            "unlinked": not linked,
            "changed": changed,
            "same": not changed,
            "granted": r == "write",
            "write_link": linked and r == "write",
            "write_change": changed and r == "write",
            "outside": False,
        }
        row["output"] = {
            "forward": ["amber", "blue"],
            "constant": ["fixed", "fixed"],
            "replace": ["amber", "amber"],
        }[o]
        check = row["a"].copy()
        check["0.yml"] = check["0.yml"].replace(
            "echo amber > store/item.txt", "echo blue > store/item.txt", 1
        )
        if check != row["b"]:
            raise ValueError("nonpaired inputs")
        rows[key] = row
    text = json.dumps(rows, indent=2, sort_keys=True) + "\n"
    (d / "design.json").write_text(text)
    print(len(rows), hashlib.sha256(text.encode()).hexdigest())


if __name__ == "__main__":
    main(Path(sys.argv[1]))
