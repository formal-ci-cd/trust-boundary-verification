from itertools import product
from pathlib import Path
import hashlib, json, sys

SETS = [
    [],
    ["dist/"],
    ["dist/sub/"],
    ["dist/sub/empty/", "vendor/"],
    ["dist/sub/a.txt"],
    ["dist/sub/a.txt", "dist/sub/b.bin", "dist/aux/c.txt"],
    ["dist/sub/a.txt", "dist/.note", "dist/.tmp/b.txt", "vendor/bin/z.txt"],
    ["dist/a.txt", "dist/sub/.away"],
    ["dist", "vendor/bin/z.txt"],
    ["dist/sub", "dist/a.txt"],
    ["dist/sub/a.txt", "vendor/bin/z.txt", "vendor/aux/a.txt"],
    ["dist/sub/empty/", "dist/a.txt", "vendor/bin/z.txt"],
]
SPECS = [
    ["dist", "vendor"],
    ["dist/", "vendor/"],
    ["vendor/bin", "dist/sub"],
    ["dist/**/*"],
    ["dist/*/*"],
    ["dist/*/"],
    ["dist/*/*.txt"],
    ["dist/*/**/"],
    ["dist/sub/**", "!dist/sub/a.txt"],
    ["dist/**", "!dist/sub/", "!dist/sub/a.txt"],
    ["dist/**", "!dist/sub/**", "dist/sub/a.txt"],
    ["dist/", "!dist/*", "dist/sub/**"],
    ["dist/sub/**", "dist/a.txt"],
    ["dist/sub/a.txt", "vendor/bin/z.txt"],
    ["dist/sub/**/*.txt"],
    ["dist/sub/*", "!dist/sub/*.bin"],
    ["dist/**/?.txt"],
    ["dist/**/a.txt", "!dist/sub/a.txt"],
    ["dist/**", "!dist/**", "dist/sub/"],
    ["dist/", "!dist/.tmp/"],
    ["dist/sub/", "dist/sub/a.txt"],
    ["dist/*", "!dist/sub/"],
    ["dist/aux/*.txt", "dist/sub/a.txt"],
    ["dist/**/", "!dist/aux/**"],
    ["dist/[as]*"],
    ["dist/sub/*/**"],
    ["dist/**/sub/**/"],
    ["dist/**", "!dist/**", "vendor/bin/z.txt"],
]


def matrix128():
    yield (
        "h000",
        dict(
            shape="removed",
            paths=["dist/a.txt"],
            globs=["dist", "vendor"],
            pattern="prior",
            removed=True,
        ),
    )
    for n, (paths, globs) in enumerate(product(SETS, SPECS), 1):
        yield (
            f"h{n:03}",
            dict(
                shape="r" + str(SETS.index(paths)),
                pattern="g" + str(SPECS.index(globs)),
                paths=paths,
                globs=globs,
            ),
        )


if __name__ == "__main__":
    x = dict(matrix128())
    payload = json.dumps(x, sort_keys=True, indent=2).encode() + b"\n"
    with Path(sys.argv[1]).open("xb") as f:
        f.write(payload)
    print(len(x), hashlib.sha256(payload).hexdigest())
