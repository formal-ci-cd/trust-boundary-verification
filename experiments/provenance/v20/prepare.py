"""Deduplicate only filenames and bytes, never the model's runtime conditions."""

import hashlib
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v16"))
from scan import digest, require, write

PINS = {
    "primary/expectations.json": "40124a64593463f2a7a67904cbcc9ff1058f9518cd25be73afd7d67add4a5ea7",
    "extra/index.json": "a8cc9089640199af87ef85d17dc0ba06d6b2d4665cd28e7d7075ce575bb79998",
}


def design(root):
    rows = {}
    sources = {}
    for rel, h in PINS.items():
        plan = root / rel
        require(digest(plan) == h, "plan")
        for case, row in json.loads(plan.read_bytes()).items():
            src = plan.parent / "cases" / case
            require(
                case not in rows
                and {p.name: digest(p) for p in src.iterdir()} == row["inputs"],
                case,
            )
            label, scope = case.rsplit("-", 1)
            recipe, value = label.rsplit("-", 1)
            require(value in ("amber", "blue") and scope in ("read", "write"), case)
            inputs = {f.name: digest(f) for f in sorted(src.glob("*.yml"))}
            require(set(inputs) in ({"0.yml"}, {"0.yml", "1.yml"}), "synthetic files")
            token = hashlib.sha256(
                json.dumps(inputs, sort_keys=True).encode()
            ).hexdigest()[:16]
            rows[case] = {
                "id": token,
                "yaml": inputs,
                "scenario": row["inputs"]["scenario.json"],
                "pair": recipe + "-" + scope,
                "side": "a" if value == "amber" else "b",
            }
            if token in sources:
                require(rows[sources[token][0]]["yaml"] == inputs, "collision")
            else:
                sources[token] = (case, src)
    require(
        len(rows) == 192
        and len({(r["pair"], r["side"]) for r in rows.values()}) == 192,
        "cardinality",
    )
    return rows, sources


def main(root, out):
    rows, sources = design(root)
    out.mkdir()
    (out / "codeql").mkdir()
    (out / "zizmor").mkdir()
    for i, (token, (case, src)) in enumerate(sorted(sources.items())):
        wd = out / "inputs" / str(i % 2) / token / ".github/workflows"
        wd.mkdir(parents=True)
        for name, h in rows[case]["yaml"].items():
            shutil.copyfile(src / name, wd / name)
            require(digest(wd / name) == h, "copy")
    write(out / "index.json", rows)
    print(len(rows), len(sources), digest(out / "index.json"))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
