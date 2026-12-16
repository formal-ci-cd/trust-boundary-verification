"""Independent relative-name oracle. The reader is the sole demand in opaque cases."""

import hashlib
import json
import sys
from collections import Counter
from itertools import product
from pathlib import Path, PurePosixPath


def prepare(d):
    d.mkdir()
    index = {}
    for first, last, shape, mode in product(
        "AC",
        "AC",
        ["same", "narrow", "wide", "neighbor"],
        ["known", "opaque", "skipped", "replace", "hidden"],
    ):
        entry = "item.txt" if mode != "hidden" else ".item.txt"
        receive = PurePosixPath("box/sub" if shape == "wide" else "box")
        resave = PurePosixPath(
            {"same": "box", "wide": "box", "narrow": "box/sub", "neighbor": "boxes"}[shape]
        )
        # Resolve a concrete path through two archives using filesystem components.
        middle = receive / ("sub" if shape == "narrow" else "") / entry
        rel1 = str(middle.relative_to(receive))
        rel2 = str(middle.relative_to(resave)) if middle.is_relative_to(resave) else entry
        origin = PurePosixPath("build") if first == "A" else receive
        final = PurePosixPath("end") if last == "A" else resave

        def visible(medium, kind=mode):
            return kind != "hidden" or medium == "C"

        first_ok = mode != "skipped" and visible(first)
        relay_ok = first_ok and visible(last) and middle.is_relative_to(resave)

        def save(medium, root, name):
            action, key = ("upload-artifact", "name") if medium == "A" else ("cache/save", "key")
            return f"      - uses: actions/{action}@v4\n        with:\n          path: {root}/\n          {key}: {name}\n"

        def fetch(medium, root, name):
            action, key = (
                ("download-artifact", "name") if medium == "A" else ("cache/restore", "key")
            )
            return f"      - uses: actions/{action}@v4\n        with:\n          path: {root}/\n          {key}: {name}\n"

        text = "on: push\njobs:\n  origin:\n    runs-on: ubuntu-latest\n    steps:\n"
        if mode == "known":
            text += f"      - run: |\n          mkdir -p {(origin / rel1).parent}\n          echo amber > {origin / rel1}\n"
        else:
            text += "      - run: make all\n"
            if mode == "skipped":
                text += "        if: false\n"
        text += save(first, origin, "one")
        text += "  bridge:\n    runs-on: ubuntu-latest\n    needs: origin\n    steps:\n"
        text += fetch(first, receive, "one") + save(last, resave, "two")
        text += "  consumer:\n    runs-on: ubuntu-latest\n    needs: bridge\n    steps:\n"
        text += fetch(last, final, "two")
        if mode == "replace":
            text += f"      - run: echo amber > {final / rel2}\n"
        text += f"      - run: cat {final / rel2}\n"
        # If the source is opaque we cannot require a tag when the path cannot be demanded.
        index["-".join([first + last, shape, mode])] = {
            "yaml": text,
            "rel1": rel1,
            "rel2": rel2,
            "dest": str(final / rel2),
            "expect": {
                "placed": relay_ok,
                "linked": relay_ok and mode != "replace",
                "overwritten": relay_ok and mode == "replace",
            },
        }
    f = d / "design.json"
    f.write_text(json.dumps(index, sort_keys=True, indent=2) + "\n")
    print(
        len(index),
        Counter(x["expect"]["placed"] for x in index.values()),
        hashlib.sha256(f.read_bytes()).hexdigest(),
    )


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))
