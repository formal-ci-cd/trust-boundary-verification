"""Only the final step names the member in the core cases."""

import hashlib
import json
import sys
from itertools import product
from pathlib import Path

KINDS = [
    "known",
    "opaque",
    "skipped",
    "closed",
    "late",
    "different",
    "deleted",
    "replaced",
    "rewrite1",
    "nested",
]


def inputs(word, case):
    relative = "sub/one/item.txt" if case == "nested" else "item.txt"
    file = "store/" + relative
    body = "on: push\njobs:\n"
    for i in range(len(word) + 1):
        body += f"  stage{i}:\n    runs-on: ubuntu-latest\n"
        if i:
            body += f"    needs: stage{i - 1}\n"
        body += "    steps:\n"
        if i == 0:
            if case == "known":
                body += f"      - run: |\n          mkdir -p store\n          echo amber > {file}\n"
            elif case == "skipped":
                body += "      - run: make all\n        if: false\n"
            elif case in ("closed", "late"):
                body += "      - run: echo ready\n"
            else:
                body += "      - run: make all\n"
        else:
            ident = "other" if case == "different" and i == 1 else f"data-{i - 1}"
            if word[i - 1] == "A":
                body += f"      - uses: actions/download-artifact@v4\n        with:\n          path: store\n          name: {ident}\n"
            else:
                body += f"      - uses: actions/cache/restore@v4\n        with:\n          path: store/\n          key: {ident}\n"
        if case == "rewrite1" and i == 1:
            body += f"      - run: echo amber > {file}\n"
        if i == len(word):
            if case in ["deleted", "replaced"]:
                body += f"      - run: rm {file}\n"
            if case == "replaced":
                body += f"      - run: echo amber > {file}\n"
            body += f"      - run: cat {file}\n"
        elif word[i] == "A":
            body += f"      - uses: actions/upload-artifact@v4\n        with:\n          path: store/\n          name: data-{i}\n"
        else:
            body += f"      - uses: actions/cache/save@v4\n        with:\n          path: store/\n          key: data-{i}\n"
        if i == 0 and case == "late":
            body += "      - run: make all\n"
    return body, relative


def expected(word, kind):
    # Tiny reference semantics: identity is an origin label, not a content hash.
    possibilities = []
    for generated in (
        [True]
        if kind == "known"
        else [False]
        if kind in ["closed", "late", "skipped"]
        else [False, True]
    ):
        origin = "build" if generated else None
        full = origin is not None
        for i, _ in enumerate(word):
            if kind == "different" and i == 0:
                origin = None
            full = full and origin is not None
            if kind == "rewrite1" and i == 0:
                origin = "local"
        if kind == "deleted":
            origin = None
        elif kind == "replaced":
            origin = "local"
        possibilities.append(
            {
                "first": generated,
                "all_receipts": full,
                "read_after_receipts": full and origin is not None,
                "linked": full and origin == "build",
                "local": full and origin == "local",
            }
        )
    return {k: any(row[k] for row in possibilities) for k in possibilities[0]}


def main(folder):
    folder.mkdir()
    rows = {}
    for n in (1, 2, 3):
        for chars in product("AC", repeat=n):
            w = "".join(chars)
            for kind in KINDS:
                text, path = inputs(w, kind)
                if kind in ["opaque", "nested"] and text.count(path) != 1:
                    raise ValueError("leak")
                rows[w + "-" + kind] = {"yaml": text, "relative": path, "expect": expected(w, kind)}
    p = folder / "design.json"
    p.write_text(json.dumps(rows, indent=2, sort_keys=True) + "\n")
    print(len(rows), hashlib.sha256(p.read_bytes()).hexdigest())


if __name__ == "__main__":
    main(Path(sys.argv[1]))
