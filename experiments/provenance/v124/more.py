from pathlib import Path
from itertools import product
import sys, hashlib, json

sets = [
    ["out"],
    ["out/a.txt"],
    ["out/a.txt", "out/dir/c.txt"],
    ["out/a.txt", "out/dir/c.txt", "other/d.txt"],
    ["out/dir"],
    ["out/dir/c.txt"],
    ["out/.keep/d.txt", "out/a.txt"],
]
patterns = [
    ["out/**"],
    ["out/**/"],
    ["out/**/**"],
    ["out/*/**"],
    ["out/dir/**"],
    ["out/*.txt/**"],
    ["out/*/"],
    ["out/**", "!out/a.txt"],
    ["out/**", "!out/dir/**"],
    ["out/**", "!out/dir/"],
    ["out/", "!out/dir/**"],
    ["out/*", "!out/dir/**"],
    ["out/**", "other"],
    ["out/**", "!out/dir/**", "other"],
    ["out", "!out/dir/**", "other"],
    ["out/**", "!out/**", "out/a.txt"],
    ["out/**", "!out/dir/*"],
    ["out/**", "!out/dir"],
    ["out/**", "!out/a.txt/**"],
    ["out/**", "!out/*", "out/dir/**"],
    ["out/a.txt/**"],
    ["out/**/a.txt"],
    ["out/**/c.txt"],
    ["out/**/dir/**"],
]


def more():
    for i, (paths, globs) in enumerate(product(sets, patterns)):
        yield (
            "t%03d" % i,
            dict(
                shape="s" + str(sets.index(paths)),
                pattern="p" + str(patterns.index(globs)),
                paths=paths,
                globs=globs,
            ),
        )


if __name__ == "__main__":
    payload = json.dumps(dict(more()), sort_keys=True, indent=2).encode() + b"\n"
    with Path(sys.argv[1]).open("xb") as f:
        f.write(payload)
    print(len(dict(more())), hashlib.sha256(payload).hexdigest())
