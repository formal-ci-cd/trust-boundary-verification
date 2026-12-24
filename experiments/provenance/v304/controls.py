"""Two simultaneous deliveries. Pairing is a different requirement from coexistence."""

import sys
from itertools import product
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v301"))
from grid301 import encode, sha, workflow


def panel():
    for route, rights, send in product(
        product(range(2), repeat=2), product((False, True), repeat=4), (False, True)
    ):
        files = workflow((0, 0), 2, rights, send)
        for file, indices in (("source.yml", (0, 1)), ("reader.yml", route)):
            body = files[file]
            for i in indices:
                body = body.replace(b"name: shared", b"name: item" + str(i).encode(), 1)
            files[file] = body.replace(b"== 'failure'", b"== 'success'")
        k = (
            "".join(map(str, route))
            + "-"
            + "".join(str(int(x)) for x in (*rights, send))
        )
        low = [not (send and rights[owner]) for owner in route]
        high = list(rights[2:])
        yield (
            k,
            files,
            [
                True,
                True,
                True,
                any(high),
                any(a and b for a, b in zip(low, high, strict=True)),
                True,
                True,
                True,
                any(low) and any(high),
            ],
        )


def cases():
    return {
        k: {"hashes": {n: sha(t) for n, t in f.items()}, "expected": e}
        for k, f, e in panel()
    }


if __name__ == "__main__":
    c = cases()
    print(
        sha(encode(c)),
        len(c),
        [
            sum(column)
            for column in zip(*(v["expected"] for v in c.values()), strict=True)
        ],
    )
