"""Generate only the registered benign workflow. No checkout or external input."""

import sys
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v534"))
from check534 import DOWN, UP, ensure

TAGS = ["order", "reverse", "one", "nested", "negative"]


def workflow():
    y = """name: Observe file selection
on:
  push:
    branches: [observe-selection-550]
permissions:
  contents: read
jobs:
  store:
    runs-on: ubuntu-latest
    timeout-minutes: 3
    steps:
      - name: Prepare
        run: mkdir -p dist
      - name: Write first
        run: echo OMIT > dist/c.txt
      - name: Write second
        run: echo NOTE-D > dist/d.txt
"""
    for tag, pattern in zip(
        TAGS + ["none"], ["[cd]", "[dc]", "?", "**/?", "[!c]", "[cd]"], strict=True
    ):
        y += f"""      - name: Save {tag}
        uses: {UP}
        with:
          name: {tag}
          retention-days: 1
          path: |
            dist/{pattern}.txt
            !dist/c.txt
"""
        if tag == "none":
            y += "            !dist/d.txt\n"
    y += """  read:
    needs: store
    runs-on: ubuntu-latest
    timeout-minutes: 3
    steps:
"""
    for tag in TAGS:
        y += f"""      - name: Receive {tag}
        uses: {DOWN}
        with:
          name: {tag}
          path: recv/{tag}
      - name: Read {tag}
        run: cat recv/{tag}/d.txt
"""
    return y.encode()


if __name__ == "__main__":
    path = D / "selection.yml"
    if sys.argv[1:] == ["--freeze"]:
        with path.open("xb") as f:
            f.write(workflow())
    ensure(path.read_bytes() == workflow(), "fixture differs")
