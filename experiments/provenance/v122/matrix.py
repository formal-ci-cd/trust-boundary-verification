"""Finite, non-sensitive test workspaces for local path resolution."""

from itertools import product
from pathlib import Path
import json, sys, hashlib

sets = {
    "absent": [],
    "empty_dir": ["out/"],
    "one": ["out/a.txt"],
    "different": ["out/b.bin"],
    "mixed": ["out/a.txt", "out/b.bin", "out/b.txt"],
    "tree": ["out/a.txt", "out/dir/c.txt", "out/dir/z.bin"],
    "nested_only": ["out/dir/c.txt"],
    "hidden": ["out/.note"],
    "hidden_dir": ["out/.keep/d.txt"],
    "both": ["out/.note", "out/.keep/d.txt", "out/a.txt", "out/dir/c.txt"],
    "separate": ["out/a.txt", "other/a.txt"],
    "file_root": ["out"],
}
patterns = {
    "plain": ["out"],
    "directory": ["out/"],
    "direct": ["out/a.txt"],
    "nested": ["out/dir/c.txt"],
    "star": ["out/*"],
    "suffix": ["out/*.txt"],
    "descendants": ["out/**"],
    "recursive": ["out/**/*.txt"],
    "except": ["out/", "!out/a.txt"],
    "except_tree": ["out/", "!out/dir/**"],
    "separate": ["out/", "other/"],
    "two_files": ["out/a.txt", "out/b.bin"],
    "dot_explicit": ["out/.note"],
    "dot_dir": ["out/.keep/"],
    "relative": ["./out/"],
    "question": ["out/?.txt"],
    "brackets": ["out/[ab].txt"],
    "missing": ["absent/"],
}


def matrix():
    for idx, ((shape, paths), (pattern, globs)) in enumerate(
        product(sets.items(), patterns.items())
    ):
        yield (
            f"p{idx:03d}",
            dict(shape=shape, paths=paths, pattern=pattern, globs=globs),
        )


def sha(data):
    return hashlib.sha256(data).hexdigest()


if __name__ == "__main__":
    m = dict(matrix())
    raw = json.dumps(m, sort_keys=True, indent=2).encode() + b"\n"
    with Path(sys.argv[1]).open("xb") as f:
        f.write(raw)
    print(sha(raw), len(m))
