"""Materialize the full closed input set and reference before running the compiler."""

import hashlib
import json
import sys
from itertools import product
from pathlib import Path
from oracle import Case, explore


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def write(p, data):
    with p.open("x") as f:
        json.dump(data, f, sort_keys=True, indent=2)
        f.write("\n")


def render(c, variant):
    renamed = variant == "rename"
    folder = "paint" if renamed else "store"
    name = "sample" if renamed else "colour"
    leaf = "shade.txt" if renamed else "color.txt"
    path = folder + "/" + leaf

    def gate(active):
        return "" if active else "        if: false\n"

    def action(kind):
        is_save = kind == "save"
        api = (
            ("cache/save" if is_save else "cache/restore")
            if c.cache
            else ("upload-artifact" if is_save else "download-artifact")
        )
        field = "key" if c.cache else "name"
        root = path if is_save and not c.cache else folder
        return (
            f"      - uses: actions/{api}@v4\n"
            + gate(c.save if is_save else c.receive)
            + f"        with: {{{field}: {name}, path: {root}}}\n"
        )

    a = (
        "  produce:\n    runs-on: ubuntu-latest\n    permissions: {contents: read}\n    steps:\n"
        + f"      - run: |\n          mkdir -p {folder}\n          echo blue > {path}\n"
        + action("save")
    )
    b = (
        "  consume:\n"
        + ("    needs: produce\n" if c.needs else "")
        + "    runs-on: ubuntu-latest\n"
    )
    b += (
        "    permissions: {contents: "
        + ("write" if c.write else "read")
        + "}\n    steps:\n"
        + action("restore")
    )
    b += "      - run: echo blue > " + (path if c.replace else "other.txt") + "\n"
    if c.indirect:
        b += "      - run: make\n"
    b += (
        "      - run: |\n          cat " + ("answer.txt" if c.indirect else path) + "\n"
    )
    if c.fail:
        b += "          exit 1\n"
    b += gate(c.read)
    return (
        "on: "
        + ("pull_request" if c.pr else "push")
        + "\njobs:\n"
        + (b + a if variant == "reverse" else a + b)
    )


def main(root):
    root.mkdir()
    cases = {}
    for bits in product((False, True), repeat=10):
        key = "".join(str(int(v)) for v in bits)
        d = root / key
        d.mkdir()
        case = Case(*bits)
        hashes = {}
        for v in ("base", "reverse", "rename"):
            file = d / (v + ".yml")
            file.write_text(render(case, v))
            hashes[v] = sha(file)
        cases[key] = {
            "hashes": hashes,
            "case": case._asdict(),
            "free": explore(case, True),
            "off": explore(case, False),
        }
    write(root / "plan.json", cases)
    print(len(cases), sha(root / "plan.json"))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
