"""Closed YAML examples. Compile and verify only; never run steps."""

import argparse
import itertools
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from review import HERE, UPLOAD, V4, V7, V435, V700, OLD, read, require, sha

sys.path.insert(0, str(HERE.parent / "v35"))
from measure import assess, named, recipes, write


def example(ref, path="blue.txt", extra="", action=None, download="name: part-blue"):
    return f"""on: push
jobs:
  a:
    runs-on: ubuntu-latest
    steps:
      - run: echo blue > {path}
      - uses: {action or UPLOAD}@{ref}
        id: mark
        with:
          name: part-blue
          path: {path}
{extra}      - uses: actions/download-artifact@v8
        with:
          {download}
          path: dest
"""


def designs(variants):
    for label, ref in [("tag", "v7.0.0"), ("pin", V700)]:
        yield "normal-" + label, example(ref), True, True, "Upload"
        yield (
            "raw-" + label,
            example(ref, extra="          archive: false\n"),
            "artifact-format",
            None,
            None,
        )
    for ref in ["main", "v1", "v2", "v3", "v4.3.50", "v7.0.00", OLD, V700[:10]]:
        yield "unknown-" + ref, example(ref), "action-contract", None, None
    yield (
        "other",
        example("v7.0.0", action="other/upload-artifact"),
        "action-contract",
        None,
        None,
    )
    yield (
        "wrong-action",
        example("v7.0.0", action="actions/cache"),
        "action-contract",
        None,
        None,
    )
    for version in ("v4", V4):
        yield f"default-{version}", example(version, ".blue"), False, False, "Upload"
        yield (
            f"explicit-{version}",
            example(version, ".blue", "          include-hidden-files: true\n"),
            True,
            True,
            "Upload",
        )
    for version in ("v4.3.5", V435):
        if not variants:
            yield (
                "unguarded-" + version,
                example(version),
                "action-contract",
                None,
                None,
            )
            continue
        yield "hidden-" + version, example(version, ".blue"), True, True, "Upload"
        yield (
            "ignored-" + version,
            example(version, ".blue", "          include-hidden-files: false\n"),
            True,
            True,
            "Upload",
        )
        yield "plain-" + version, example(version), True, True, "Upload"
        yield (
            "empty-" + version,
            example(version).replace("echo blue > blue.txt", "echo blue > green.txt"),
            False,
            False,
            "Upload",
        )
    for version, name in itertools.product(
        ("v4.3.5", "v4"), ("artifact-id", "artifact-digest", "artifact-url")
    ):
        if not variants and version == "v4.3.5":
            continue
        selector = "artifact-ids: ${{ steps.mark.outputs." + name + " }}"
        supported = name == "artifact-id" or (
            version == "v4.3.5" and name == "artifact-digest"
        )
        yield (
            f"output-{name}-{version}",
            example(version, download=selector),
            True,
            supported,
            "Upload",
        )
    for version in ("v4", V4, "v7", V7):
        if not variants and version in ("v4", V4):
            yield (
                "merge-unregistered-" + version,
                example(version, action=UPLOAD + "/merge"),
                "action-contract",
                None,
                None,
            )
            continue
        for separate, delete in itertools.product((False, True), repeat=2):
            add = f"""      - uses: actions/upload-artifact/merge@{version}
        with:
          name: joined
          pattern: part-*
          separate-directories: {str(separate).lower()}
          delete-merged: {str(delete).lower()}
"""
            yield (
                f"merge-{version}-{int(separate)}-{int(delete)}",
                example("v4", extra=add, download="name: joined"),
                True,
                True,
                "MergeArtifacts",
            )


def trial(a, item):
    key, body, saved, received, kind = item
    d = a.dest / key
    if not a.audit:
        d.mkdir()
        (d / "input.yml").write_text(body)
        rc = named.run_process(
            [
                a.binary.resolve(),
                "compile",
                "input.yml",
                "--trace-object-receipts",
                "--trace-member-receipts",
                "--output",
                "model.smv",
            ],
            d,
            d / "compile.log",
            limit=30,
        )
        require(rc["exit"] == 0 and not rc["timeout"], "compile " + key)
    require((d / "input.yml").read_text() == body, "input")
    m = read(d / "model.smv.map.json")
    ops = m["ir"]["jobs"][0]["steps"]
    codes = {x["code"] for x in m["ir"]["diagnostics"]}
    data = {
        "source": sha(d / "input.yml"),
        "model": sha(d / "model.smv"),
        "mapping": sha(d / "model.smv.map.json"),
    }
    if kind is None:
        require(saved in codes and not m["objects"], "unsupported " + key)
        return dict(data, diagnostic=saved)
    require(
        "action-contract" not in codes and ops[1]["operations"][0]["kind"] == "Upload",
        key,
    )
    if key.startswith("ignored-"):
        require("action-input" in codes, key)
    if key.startswith("output-"):
        require((ops[-1]["operations"][0]["kind"] == "Download") == received, key)
    merges = kind == "MergeArtifacts"
    if merges:
        require(ops[2]["operations"][0]["kind"] == kind, key)
    require(len(m["objects"]) == 1 + int(merges), key)
    target = m["objects"][-1]["id"]
    receipts = [t for t in m.get("member_receipts", []) if t["object"] == target]
    if received:
        [record] = receipts
        expected = (
            "dest/"
            + ("part-blue/" if "separate-directories: true" in body else "")
            + (".blue" if "> .blue" in body else "blue.txt")
        )
        require(record["destination"] == "/workspace/" + expected, key + " layout")
    elif key.startswith("output-"):
        require(not receipts, key)
    # For absence, query storage directly. An unexpressed receipt is not an unreachability verdict.
    q = {"initial": "TRUE", "stored": target}
    want = {"initial": "reach", "stored": "reach" if saved else "unreachable"}
    if received:
        q["received"] = record["received"]
        want["received"] = "reach"
    if merges:
        q["kept"] = f"({target} & object_0 & pc_j0 = done)"
        want["kept"] = "unreachable" if "delete-merged: true" in body else "reach"
    for method in ("sat", "backward"):
        t = d / method
        if not a.audit:
            t.mkdir()
            write(
                t / "row.json", named.check(t, d / "model.smv", q, method, 24, 60, True)
            )
        recipes.parse(
            (t / "commands").read_text(), q.keys(), 24 if method == "sat" else 0, True
        )
        actual = assess.verify_direct(t, d / "model.smv", q, True)
        require(want == actual, (key, method, want, actual))
    return dict(data, answers=want)


def main(a):
    cases = list(designs(a.variants))
    if not a.audit:
        a.dest.mkdir()
        write(a.dest / "plan.json", cases)
    require(read(a.dest / "plan.json") == list(map(list, cases)), "plan")
    with ThreadPoolExecutor(4) as pool:
        rows = dict(
            zip(
                [x[0] for x in cases],
                pool.map(lambda r: trial(a, r), cases),
                strict=True,
            )
        )
    require(len(rows) == len(cases), "coverage")
    for kind in ("normal", "raw"):
        require(rows[kind + "-tag"]["model"] == rows[kind + "-pin"]["model"], kind)
    report = {
        "models": len(rows),
        "unsupported": sum("diagnostic" in r for r in rows.values()),
        "queries_per_method": sum(len(r.get("answers", {})) for r in rows.values()),
        "plan_sha": sha(a.dest / "plan.json"),
    }
    if not a.audit:
        write(a.dest / "rows.json", rows)
        write(a.dest / "summary.json", report)
    require(
        read(a.dest / "rows.json") == rows and read(a.dest / "summary.json") == report,
        "audit",
    )
    print(json.dumps(report))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--variants", action="store_true")
    parser.add_argument("--audit", action="store_true")
    main(parser.parse_args())
