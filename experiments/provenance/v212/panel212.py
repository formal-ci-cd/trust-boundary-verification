"""Keep a control dependency under increasing independent fanout."""

import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v211"))
from design211 import encode, generate, require, sha

WIDTHS = (3, 4, 5, 6, 7, 8, 10)


def material(n, same):
    src = generate("N", "C", same, "failure", True)
    for j in range(3, n):
        src["source.yml"] += f"""  author{j}:
    runs-on: ubuntu-latest
    steps:
      - run: echo row{j} > note.txt
      - uses: actions/upload-artifact@v4
        continue-on-error: false
        with:
          name: single-{j}
          path: note.txt
          overwrite: false
""".encode()
    require(src["source.yml"].count(b"uses: actions/upload-artifact@v4") == n, "size")
    return src


def plan(widths=WIDTHS):
    out = {}
    for width in widths:
        for same in [False, True]:
            label = f"{width:02}-" + ("same" if same else "different")
            args = [width, same]
            out[label] = {
                "args": args,
                "sha": {k: sha(b) for k, b in material(*args).items()},
                "expected": [True, same, same, True, same, True, same, False],
            }
    return out


if __name__ == "__main__":
    print(len(plan()), sha(encode(plan())))
