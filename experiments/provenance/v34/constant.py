"""Recheck a frozen synthetic test under a syntactically constrained substitution."""

import argparse
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v18"))
import assess
import named
import recipes
from cohort import digest, read, require, write

RULES = ["legacy", "all", "per-output", "per-edge"]
METHODS = ["sat", "backward"]


def bindings(code, count):
    ivar = code.split("\nIVAR\n")[1].split("\nVAR\n")[0]
    decl = dict(re.findall(r"^  (\w+) : (.+);$", ivar, re.MULTILINE))
    fixed = {}
    for line in code.splitlines():
        m = re.fullmatch(r"TRANS (!?)(select_read_file_j0_v[0-9a-f]+)", line)
        if m:
            require(decl[m[2]] == "boolean" and m[2] not in fixed, "mask")
            fixed[m[2]] = "FALSE" if m[1] else "TRUE"
        m = re.fullmatch(
            r"TRANS (write_file_j0_v[0-9a-f]+) = (keep_file|create_file)", line
        )
        if m:
            require(
                decl[m[1]] == "{keep_file, remove_file, create_file}"
                and m[1] not in fixed,
                "write",
            )
            fixed[m[1]] = m[2]
    require(
        len(fixed) == 2 * count
        and Counter(fixed.values())
        == {"TRUE": 1, "FALSE": count - 1, "create_file": 2, "keep_file": count - 2},
        "controls",
    )
    return fixed


def reduced(code, count):
    fixed = bindings(code, count)
    output = []
    changed = 0
    for line in code.splitlines(keepends=True):
        if line.startswith("    ") or re.match(r"^  \w+ := ", line):
            line, n = re.subn(
                r"\b(?:select_read|write)_file_j0_v[0-9a-f]+\b",
                lambda match: fixed[match[0]],
                line,
            )
            changed += n
        output.append(line)
    out = "".join(output)
    verify(code, out, count)
    return out, changed


def verify(code, out, count):
    pins = bindings(code, count)
    lines = code.splitlines(keepends=True)
    mode = ""
    for x, y in zip(lines, out.splitlines(keepends=True), strict=True):
        if not x.startswith(" "):
            mode = x.strip().split(" ")[0]
        if x == y:
            continue
        if mode == "DEFINE":
            name, sep, _ = x.partition(" := ")
            require(
                sep and y.startswith(name + sep) and name.strip() not in pins,
                "definition",
            )
        else:
            require(
                mode == "ASSIGN" and x.startswith("    ") and y.startswith("    "),
                "guard or value",
            )
        for a, b in zip(re.split(r"(\w+)", x), re.split(r"(\w+)", y), strict=True):
            require(pins.get(a, a) == b, "token drift")
    require(bindings(out, count) == pins and code != out, "control change")


def test(code, out, count):
    cases = [
        out.replace("TRANS ", "TRANS !", 1),
        out + "TRANS TRUE\n",
        out.replace("init(", "init(x_", 1),
        out.replace("    TRUE :", "    FALSE :", 1),
        out.replace(" := ", " := !", 1),
    ]
    for bad in cases:
        require(bad != out, "missing control")
        try:
            verify(code, bad, count)
        except (ValueError, KeyError):
            continue
        raise ValueError("mutation accepted")


def solve(folder, model, terms, method, timeout, audit):
    if not audit:
        folder.mkdir()
        r = named.check(folder, model, terms, method, 16, timeout)
        write(folder / "record.json", r)
    info = read(folder / "record.json")
    recipes.parse(
        (folder / "commands").read_text(),
        terms.keys(),
        16 if method == "sat" else 0,
        False,
    )
    require(info["terms"] == terms, "terms")
    ans = assess.verify_direct(folder, model, terms, True, "record.json")
    return {
        "result": ans,
        "elapsed_ms": info["elapsed_ms"],
        "rss": info["rss_bytes"],
        "timeout": info["timeout"],
        "exit": info["exit"],
    }


def one(a, key, idx, pin):
    orig = a.source / key
    for name, value in pin.items():
        require(digest(orig / name) == value, "input " + name)
    _mode, k = key.rsplit("-", 1)
    n = int(k) + 3
    before = (orig / "model.smv").read_text()
    after, changes = reduced(before, n)
    if not idx:
        test(before, after, n)
    terms = read(orig / "sat/record.json")["terms"]
    require(set(terms) == {"initial", "both", "single"}, "terms")
    terms = {k: terms[k] for k in ["initial", "both", "single"]}
    order = ["baseline", "constant"]
    if (idx + int(a.reverse)) % 2:
        order.reverse()
    row = {"order": order, "substitutions": changes, "paths": n}
    for variant in order:
        folder = a.dest / key / variant
        code = before if variant == "baseline" else after
        model = folder / "model.smv"
        if not a.audit:
            folder.mkdir(parents=True)
            model.write_text(code)
        require(model.read_text() == code, "file drift")
        methods = {}
        for method in METHODS:
            q = folder / method
            methods[method] = solve(q, model, terms, method, 60, a.audit)
            require(digest(q / "commands") == pin[method + "/commands"], "commands")
            if variant == "baseline":
                require(digest(q / "q.smv") == pin["sat/q.smv"], "base query")
            print(
                key,
                variant,
                method,
                methods[method]["elapsed_ms"],
                methods[method]["result"],
                flush=True,
            )
        row[variant] = methods
    return row


def main(a):
    pins = read(HERE / "model-pins.json")
    keys = [f"{m}-{n}" for n in [1, 2, 4, 8, 16, 32] for m in RULES]
    require(set(keys) == set(pins), "models")
    if not a.audit:
        a.dest.mkdir()
    rows = {key: one(a, key, i, pins[key]) for i, key in enumerate(keys)}
    extra = {}
    for key, r in rows.items():
        for method in METHODS:
            if "unknown" in r["constant"][method]["result"].values():
                orig = a.source / key
                q = a.dest / key / "constant"
                terms = read(orig / "sat/record.json")["terms"]
                terms = {n: terms[n] for n in ["initial", "both", "single"]}
                opt = solve(
                    q / (method + "-long"), q / "model.smv", terms, method, 900, a.audit
                )
                extra[key + "/" + method] = opt
                print("extended", key, method, opt, flush=True)
    data = {"solver": digest(Path(shutil.which("NuSMV"))), "runs": rows, "long": extra}
    if not a.audit:
        write(a.dest / "summary.json", data)
    require(read(a.dest / "summary.json") == data, "report")
    print("verified", len(rows), len(extra))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("source", type=Path)
    p.add_argument("dest", type=Path)
    p.add_argument("--audit", action="store_true")
    p.add_argument("--reverse", action="store_true")
    main(p.parse_args())
