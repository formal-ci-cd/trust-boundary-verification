"""Finite concretization of two optional files. Only in-memory construction."""

import hashlib
import json
import sys
from itertools import product
from pathlib import Path


def construct(word, hidden, edit, mask):
    names = ["left.txt", ".right.txt" if hidden else "right.txt"]
    body = "on: push\njobs:\n"
    for i in range(len(word) + 1):
        # IDs in reverse lexical order make declaration order different from execution.
        name = lambda j: "part" + str(9 - j)
        body += f"  {name(i)}:\n    runs-on: ubuntu-latest\n"
        if i:
            body += "    needs: " + name(i - 1) + "\n"
        body += "    steps:\n"
        if i == 0:
            if mask is None:
                body += "      - run: make all\n"
            body += "      - run: |\n          mkdir -p box\n          echo fixed > box/keep\n"
            if mask is not None:
                for index, filename in enumerate(names):
                    if mask & (1 << index):
                        body += f"          echo value > box/{filename}\n"
        else:
            op, key = (
                ("download-artifact", "name") if word[i - 1] == "A" else ("cache/restore", "key")
            )
            body += f"      - uses: actions/{op}@v4\n        with:\n          path: box/\n          {key}: piece-{i - 1}\n"
        if i == len(word):
            body += (
                "      - run: |\n          cat box/left.txt\n          cat box/" + names[1] + "\n"
            )
        else:
            if i == 1 and edit:
                body += "      - run: echo altered > box/left.txt\n"
            op, key = ("upload-artifact", "name") if word[i] == "A" else ("cache/save", "key")
            body += f"      - uses: actions/{op}@v4\n        with:\n          path: box/\n          {key}: piece-{i}\n"
    return body, names


def oracle(word, hidden, edit, mask):
    files = {i for i in range(2) if mask & (1 << i)}
    for i, medium in enumerate(word):
        if i == 1 and edit:
            files.add(0)
        if medium == "A" and hidden:
            files.discard(1)
    return sum(1 << j for j in files)


def main(d):
    d.mkdir()
    rows = []
    for n in (1, 2, 3):
        for letters in product("AC", repeat=n):
            word = "".join(letters)
            for hidden, edit in product([False, True], [False, True] if n > 1 else [False]):
                family = f"{word}-{int(hidden)}-{int(edit)}"
                for mask in [0, 1, 2, 3, None]:
                    text, names = construct(word, hidden, edit, mask)
                    goals = sorted(
                        {
                            oracle(word, hidden, edit, i)
                            for i in (range(4) if mask is None else [mask])
                        }
                    )
                    rows.append(
                        {
                            "word": word,
                            "family": family,
                            "mask": mask,
                            "yaml": text,
                            "names": names,
                            "expect": goals,
                        }
                    )
    f = d / "design.json"
    f.write_text(json.dumps(rows, indent=2, sort_keys=True) + "\n")
    print(len(rows), hashlib.sha256(f.read_bytes()).hexdigest())


if __name__ == "__main__":
    main(Path(sys.argv[1]))
