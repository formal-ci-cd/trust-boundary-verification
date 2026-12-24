"""Paired direct and nested wrappers; no shell or workflow execution."""

import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v381"))
from dirs381 import base, dump, encode, need, read, sha

DEPTHS = (0, 1, 2, 3, 9)


def pair(depth, active, match, with_input):
    _, shared, _ = next(base.cases())
    files = {n: shared[n] for n in ("settings.json", "reader.yml")}
    names = [f"lab/wrapper{i}@v1" for i in range(depth)]
    header = """name: Notes
on: pull_request
permissions: {contents: read}
jobs:
  make:
    runs-on: ubuntu-latest
    steps:
"""
    where = "out" if match else "other"
    target = "out/note.txt"
    flag = "" if active else "        if: false\n"

    def leaf(caller):
        cond = flag if caller else ""
        path = "${{ inputs.folder }}" if with_input and not caller else where
        return f"""      - shell: bash
{cond}        working-directory: {path}
        run: echo written > note.txt
      - uses: actions/upload-artifact@v4
{cond}        with:
          name: report
          path: {target}
"""

    def call(i):
        s = f"      - uses: {names[i]}\n"
        if i == 0:
            s += flag
        if with_input:
            value = where if i == 0 else "${{ inputs.folder }}"
            s += f"        with:\n          folder: {value}\n"
        return s

    files["source.yml"] = (header + (call(0) if depth else leaf(True))).encode()
    manifest = {}
    for i, name in enumerate(names):
        text = "name: Wrapper\ndescription: pass through\n"
        if with_input:
            text += (
                "inputs:\n  folder:\n    description: location\n    required: true\n"
            )
        text += "runs:\n  using: composite\n  steps:\n"
        text += call(i + 1) if i + 1 < depth else leaf(False)
        filename = f"wrapper{i}.yml"
        files[filename] = text.encode()
        manifest[name] = {"path": filename, "sha256": sha(files[filename])}
    if depth:
        files["actions.json"] = encode(manifest)
    return files


def cases():
    for dep, active, match, dynamic in product(DEPTHS, [0, 1], [0, 1], [0, 1]):
        if dep == 0 and dynamic:
            continue
        k = f"{dep}-{active}{match}{dynamic}"
        yield k, pair(dep, active, match, dynamic), bool(active and match)


def signature():
    return sha(
        encode({k: [{n: sha(v) for n, v in y.items()}, want] for k, y, want in cases()})
    )


def check(data):
    need(data["solver"] == base.SOLVER and data["pin"] == signature(), "identity")
    rows = data["rows"]
    all_cases = {k: v for k, _, v in cases()}
    need(len(rows) == 36 and all_cases.keys() == rows.keys(), "complete")
    for k, v in rows.items():
        depth = int(k[0])
        need(
            v.get("receipt") == [all_cases[k]] and v["sites"] == [1],
            (k, v.get("receipt")),
        )
        need(v["depth"] == [depth, depth] and v["objects"] == 1, "origins")
        need(v["diagnostics"] == ["step-key", "cache-inventory-closed"], "scope")
        owner = "0-" + k[2:4] + "0"
        need(v["model"] == rows[owner]["model"], (k, "different model"))
    print(
        len(rows),
        "settings",
        sum(all_cases.values()),
        "possible",
        len({v["model"] for v in rows.values()}),
        "distinct models",
    )


def trial(d, b, k, y, audit):
    v = base.trial(d, b, k, y, audit)
    need("rejection" not in v, (k, v.get("rejection")))
    m = read((d / k / "pair.smv.map.json").read_bytes())
    steps = m["ir"]["jobs"][0]["steps"]
    chain = read(y.get("actions.json", b"{}"))
    for s in steps:
        pos = -1
        for name, ref in chain.items():
            n = s["source"].find(" -> " + name + "#" + ref["sha256"] + ".runs.steps[")
            need(n > pos, (k, "call chain"))
            pos = n
    return {**v, "depth": [s["source"].count(" -> ") for s in steps]}


def run(d, b, audit):
    if not audit:
        d.mkdir()

    def tools():
        return {
            "bin": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        }

    result = tools()
    with ThreadPoolExecutor(3) as pool:
        jobs = {k: pool.submit(trial, d, b, k, y, audit) for k, y, _ in cases()}
        rows = {k: j.result() for k, j in jobs.items()}
    need(tools() == result, "versions")
    result.update(pin=signature(), rows=rows)
    if not audit:
        dump(d / "results.json", result)
    need(read((d / "results.json").read_bytes()) == result, "stored")
    check(result)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check(read((D / "results.json").read_bytes()))
    else:
        run(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            "--audit" in sys.argv,
        )
