"""Same two-workflow transfer with fixed, computed, absent or unused arguments."""

import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v382"))
import panel382 as p
from panel382 import base, dump, encode, need, read, sha


def cases():
    for active, match in product((0, 1), repeat=2):
        want = bool(active and match)
        yield f"0-{active}{match}-plain", p.pair(0, active, match, False), want
        for depth, kind in product(
            (1, 2, 9), ("fixed", "dot", "index", "unused", "used")
        ):
            y = p.pair(depth, active, match, True)
            table = read(y["actions.json"])
            if kind in ("used", "unused"):
                arg = "folder" if kind == "used" else "annotation"
                if kind == "used":
                    y["source.yml"] = y["source.yml"].split(b"          folder:")[0]
                y["source.yml"] += (
                    "          " + arg + ": ${{ env.LABEL }}\n"
                ).encode()
            for i, spec in enumerate(table.values()):
                name = spec["path"]
                raw = y[name].decode()
                if kind == "unused" and name == "wrapper0.yml":
                    raw = raw.replace(
                        "inputs:\n", "inputs:\n  annotation: {description: unused}\n"
                    )
                if kind in ("dot", "index") and name == f"wrapper{depth - 1}.yml":
                    raw = raw.replace(
                        "inputs:\n",
                        "inputs:\n  ext: {default: txt}\n  stem: {default: re}\n  empty: {default: ''}\n",
                    )
                    raw = (
                        raw.replace("name: report", "name: ${{ inputs.stem }}port")
                        .replace(
                            "path: out/note.txt", "path: out/note.${{ inputs.ext }}"
                        )
                        .replace(
                            "working-directory: ${{ inputs.folder }}",
                            "working-directory: ${{ inputs.empty }}${{ inputs.folder }}",
                        )
                    )
                    if kind == "index":
                        for key in ("ext", "stem", "empty", "folder"):
                            raw = raw.replace("inputs." + key, "inputs['" + key + "']")
                y[name] = raw.encode()
                spec["sha256"] = sha(y[name])
            y["actions.json"] = encode(table)
            yield f"{depth}-{active}{match}-{kind}", y, want


def signature():
    return sha(
        encode({k: [{n: sha(v) for n, v in y.items()}, want] for k, y, want in cases()})
    )


def check(result, after):
    rows = result["rows"]
    need(
        result["pin"] == signature()
        and result["solver"] == base.SOLVER
        and rows.keys() == {k for k, _, _ in cases()}
        and len(rows) == 64,
        "identity",
    )
    good = positive = 0
    for k, y, want in cases():
        _depth, pair, kind = k.split("-")
        row = rows[k]
        if kind == "used" or (not after and kind in ("unused", "dot", "index")):
            need(
                "rejection" in row
                and (
                    "動的・長大" if kind in ("unused", "used") else "working-directory"
                )
                in row["rejection"],
                (k, row),
            )
            continue
        need(
            row.get("receipt") == [want]
            and row["sites"] == [1]
            and row["objects"] == 1,
            (k, row),
        )
        need(row["model"] == rows[f"0-{pair}-plain"]["model"], (k, "SMV"))
        need(
            row["diagnostics"].count("composite-unused-input") == int(kind == "unused"),
            k,
        )
        good += 1
        positive += want
    print(
        result["bin"][:12],
        good,
        "accepted",
        64 - good,
        "rejected",
        positive,
        "possible",
        flush=True,
    )


def main(d, b, after, audit):
    if not audit:
        d.mkdir()

    def tools():
        return {
            "bin": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        }

    out = tools()
    with ThreadPoolExecutor(3) as pool:
        jobs = {k: pool.submit(base.trial, d, b, k, y, audit) for k, y, _ in cases()}
        rows = {k: v.result() for k, v in jobs.items()}
    need(out == tools(), "tools")
    out.update(rows=rows, pin=signature())
    if not audit:
        dump(d / "results.json", out)
    need(out == read((d / "results.json").read_bytes()), "audit")
    check(out, after)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for phase in ("before", "after"):
            check(read((D / (phase + ".json")).read_bytes()), phase == "after")
    else:
        main(
            Path(sys.argv[1]),
            Path(sys.argv[2]).resolve(),
            sys.argv[3] == "after",
            "--audit" in sys.argv,
        )
