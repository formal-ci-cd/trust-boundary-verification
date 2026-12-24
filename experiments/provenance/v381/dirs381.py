"""Pinned synthetic wrappers only. No directory is consulted on the runner."""

import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v344"))
import observe344 as base
from cases344 import encode, sha
from observe344 import dump, need, read

OLD = "1c122f539ade29ae48760d995a6acd4dd6695258f833004c05ecb34d480948ea"
DIRS = (".", "wf", "job", "local")


def samples():
    _, shared, _ = next(base.cases())
    for wf, job, mode, folder in product(
        (0, 1), (0, 1), ("normal", "no", "fixed", "param"), DIRS
    ):
        prefix = "name: Notes\non: pull_request\npermissions: {contents: read}\n"
        if wf:
            prefix += "defaults: {run: {working-directory: wf}}\n"
        prefix += "jobs:\n  publish:\n    runs-on: ubuntu-latest\n"
        if job:
            prefix += "    defaults: {run: {working-directory: job}}\n"
        prefix += "    steps:\n"
        rel = "" if folder == "." else folder + "/"
        upload = f"      - uses: actions/upload-artifact@v4\n        with: {{name: report, path: {rel}note.txt}}\n"
        target = (
            ("job" if job else "wf" if wf else ".")
            if mode == "normal"
            else "."
            if mode == "no"
            else "local"
        )
        for inner in [False] if mode == "normal" else [False, True]:
            files = {n: shared[n] for n in ("settings.json", "reader.yml")}
            if mode == "normal":
                prefix_run = "      - run: echo written > note.txt\n"
            else:
                wrapper = "name: Write\ndescription: Create a note\n"
                prefix_run = "      - uses: lab/make@v1\n"
                if mode == "param":
                    wrapper += "inputs:\n  dir:\n    required: true\n    description: Work area\n"
                    prefix_run += "        with: {dir: local}\n"
                wrapper += "runs:\n  using: composite\n  steps:\n      - shell: bash\n        run: echo written > note.txt\n"
                if mode == "param":
                    wrapper += "        working-directory: ${{ inputs.dir }}\n"
                if mode == "fixed":
                    wrapper += "        working-directory: local\n"
                if inner:
                    wrapper += upload
                files["make.yml"] = wrapper.encode()
                files["actions.json"] = encode(
                    {
                        "lab/make@v1": {
                            "path": "make.yml",
                            "sha256": sha(files["make.yml"]),
                        }
                    }
                )
            files["source.yml"] = (
                prefix + prefix_run + ("" if inner else upload)
            ).encode()
            k = f"{wf}{job}-{mode}-{int(inner)}-{DIRS.index(folder)}"
            yield k, files, target, folder == target


def expected():
    return {
        k: [{n: sha(v) for n, v in y.items()}, folder, hit]
        for k, y, folder, hit in samples()
    }


def score(data):
    reg = expected()
    need(
        data["solver"] == base.SOLVER
        and data["pin"] == sha(encode(reg))
        and len(reg) == 112
        and data["rows"].keys() == reg.keys(),
        "identity",
    )
    rejected = diff = positive = extra = missed = 0
    for k, v in data["rows"].items():
        if "rejection" in v:
            rejected += 1
            need(
                data["bin"] == OLD
                and k.split("-")[1] in ("fixed", "param")
                and "内部step" in v["rejection"],
                k,
            )
            continue
        need(v["sites"] == [1] and len(v["receipt"]) == 1, k)
        positive += int(v["receipt"][0])
        diff += int(v["receipt"][0] != reg[k][2])
        extra += int(v["receipt"][0] and not reg[k][2])
        missed += int(not v["receipt"][0] and reg[k][2])
    print(
        "rejected",
        rejected,
        "different",
        diff,
        "reachable",
        positive,
        "total",
        len(reg),
    )
    if data["bin"] == OLD:
        need((rejected, diff, positive, extra, missed) == (64, 12, 12, 6, 6), "before")
    else:
        need(not rejected and not diff and positive == 28, "new")


def run(root, b, audit):
    if not audit:
        root.mkdir()

    def tools():
        return {
            "bin": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        }

    result = tools()
    with ThreadPoolExecutor(3) as pool:
        cases = {
            k: pool.submit(base.trial, root, b, k, y, audit) for k, y, _, _ in samples()
        }
        rows = {k: j.result() for k, j in cases.items()}
    need(tools() == result, "changed")
    result.update(rows=rows, pin=sha(encode(expected())))
    if not audit:
        dump(root / "results.json", result)
    need(read((root / "results.json").read_bytes()) == result, "archive")
    score(result)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        score(read((D / "before.json").read_bytes()))
        score(read((D / "after.json").read_bytes()))
    else:
        run(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            "--audit" in sys.argv,
        )
