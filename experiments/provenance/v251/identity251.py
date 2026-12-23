"""Check whether a policy continues to denote the intended pair of operations."""

import sys
from itertools import product
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v156"), str(V / "v247")]
from design247 import encode, fixed, require, sha
from fixtures156 import bits, inputs


def generate(active, main, other, swap_up, swap_down, fails, w):
    def pair(ordered, flip):
        return "".join(reversed(ordered) if flip else ordered)

    uploads = [
        f"""      - id: {name}
        if: {str(enabled).lower()}
        uses: actions/upload-artifact@v4
        with: {{name: parcel, path: {file}.txt}}
"""
        for name, enabled, file in [
            ("publish", active, "main"),
            ("alternate", not active, "alt"),
        ]
    ]
    downloads = [
        f"""      - id: {name}
        if: {str(enabled).lower()}
        uses: actions/download-artifact@v4
        with:
          name: parcel
          path: {folder}
          github-token: ${{{{ github.token }}}}
          run-id: ${{{{ github.event.workflow_run.id }}}}
"""
        for name, enabled, folder in [
            ("inspect", main, "inspection"),
            ("archive", other, "record"),
        ]
    ]
    src = "    steps:\n      - run: echo a > main.txt && echo b > alt.txt\n" + pair(
        uploads, swap_up
    )
    dst = (
        "    permissions: {actions: read, contents: "
        + ("write" if w else "read")
        + "}\n    steps:\n"
        + pair(downloads, swap_down)
        + "      - run: "
        + ("exit 1" if fails else "echo done")
        + "\n"
    )
    return inputs("pull_request", True, src, dst)


def plan():
    out = {}
    for v in product([False, True], repeat=7):
        active, main, other, u, d, _, w = v

        def target(a, b, w=w):
            ok = a and b
            return fixed(a, ok, not ok, False, w)

        y = generate(*v)
        out[bits(*v)] = {
            "args": v,
            "hashes": {n: sha(b) for n, b in y.items()},
            "index": [1 + u, int(d)],
            "intended": target(active, main),
            "position": target(active != u, other if d else main),
            "any": main or other,
        }
    require(len(out) == 128, "settings")
    return out


if __name__ == "__main__":
    d = plan()
    print(
        sha(encode(d)),
        sum(r["intended"][1] for r in d.values()),
        sum(r["position"][1] for r in d.values()),
    )
    print(
        "fp",
        sum(r["position"][1] and not r["intended"][1] for r in d.values()),
        "fn",
        sum(r["intended"][1] and not r["position"][1] for r in d.values()),
    )
