"""Build a digest manifest over one local measurement, leaving bound queries immutable."""

import argparse
from pathlib import Path

from scan import digest, require, write


def inventory(roots):
    rows = {}
    for label, base in roots.items():
        require(base.is_dir(), label)
        for f in sorted(base.rglob("*")):
            if not f.is_file() or "__pycache__" in f.parts:
                continue
            name = f"{label}/{f.relative_to(base)}"
            require(name not in rows, name)
            rows[name] = digest(f)
    return rows


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("primary", type=Path)
    p.add_argument("input_mode", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--check", action="store_true")
    args = p.parse_args()
    folders = {
        "W_P": args.primary,
        "I": args.input_mode,
        "base": args.primary / "orig",
        "oracle": args.primary / "reference",
    }
    table = inventory(folders)
    if args.check:
        import json

        require(json.loads(args.output.read_bytes()) == table, "manifest changed")
    else:
        write(args.output, table)
    print(len(table), digest(args.output))
