"""Check the hashes and branch evidence used in the setup-node v3-v6 model."""

import hashlib
import json
import sys
from pathlib import Path


def verify(root):
    registry = json.loads(Path("assets/setup-node-references.json").read_bytes())[
        "references"
    ]
    report = {}
    for v in range(3, 7):
        key = f"actions/setup-node@v{v}"
        entry = registry[key]
        revision = entry["revision"]
        directory = root / revision
        if entry != registry["actions/setup-node@" + revision]:
            raise ValueError("ref")
        for name, h in entry["source_files"].items():
            if hashlib.sha256((directory / name).read_bytes()).hexdigest() != h:
                raise ValueError(name)
        lines = {}
        prefix = (
            "node-cache-${platform}-"
            + ("" if v == 3 else "${arch}-")
            + "${packageManager}"
        )
        for src, words in {
            "cache-restore.ts": [
                prefix,
                "cache.restoreCache(cachePaths, primaryKey, [keyPrefix])",
                "cache.restoreCache(cachePaths, primaryKey);",
                "'cache-hit', Boolean(cacheKey)",
            ],
            "cache-save.ts": [
                "primaryKey === state",
                "cache.saveCache(cachePaths, primaryKey)",
            ],
            "cache-utils.ts": [
                "name: 'pnpm'",
                "name: 'yarn'",
                "packageManagerInfo.name !== 'yarn'",
            ],
        }.items():
            raw = (directory / "src" / src).read_text().splitlines()
            lines[src] = [
                next(n for n, t in enumerate(raw, 1) if w in t) for w in words
            ]
        report[key] = {
            "revision": revision,
            "checked": len(entry["source_files"]),
            "lines": lines,
        }
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
