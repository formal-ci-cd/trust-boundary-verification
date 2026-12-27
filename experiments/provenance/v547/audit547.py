"""Check existential transfer against concrete examples; never execute YAML."""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v539"))
from design539 import encode, ensure, inputs, sha

CASES = {
    "cd": ("[cd].txt\n!dist/c.txt", "d.txt"),
    "dc": ("[dc].txt\n!dist/c.txt", "d.txt"),
    "range": ("[c-e].txt\n!dist/c.txt", "d.txt"),
    "cross": ("[cd][ef].txt\n!dist/ce.txt", "de.txt"),
    "negated": ("[!xab0A.].txt", "d.txt"),
    "direct": ("**/?.txt\n!dist/*/*", "d.txt"),
    "question": ("c?.txt\n!dist/c[xab0A.].txt", "cd.txt"),
    "star": ("*.txt\n!dist/[_]*", "a.txt"),
    "empty": ("[cd].txt\n!dist/*.txt", "c.txt"),
}


def cases():
    for label, (pattern, name) in CASES.items():
        for assume in (False, True):
            for known in (False, True):
                y = inputs("once", "either", True, True, True, True)
                cfg = json.loads(y["settings.json"])
                cfg["assume_upload_input"] = assume
                y["settings.json"] = encode(cfg)
                command = (
                    f"mkdir -p dist && echo text > dist/{name}"
                    if known
                    else "make build"
                )
                y["source.yml"] = (
                    y["source.yml"]
                    .decode()
                    .replace("echo alpha > note.txt", command)
                    .replace("path: note.txt", "path: " + json.dumps("dist/" + pattern))
                    .encode()
                )
                yield f"{label}-{int(assume)}-{int(known)}", y

    # No file changes between saves. Empty on the second implies empty on the first.
    for assume in (False, True):
        for label, second in [("same", "cd"), ("perm", "dc")]:
            y = inputs("once", "failure", True, True, True, True)
            cfg = json.loads(y["settings.json"])
            cfg["assume_upload_input"] = assume
            y["settings.json"] = encode(cfg)
            src = (
                y["source.yml"].decode().replace("echo alpha > note.txt", "make build")
            )
            src = src.replace(
                "path: note.txt", "path: " + json.dumps("dist/" + CASES["cd"][0])
            )
            literal = "      - uses: "
            step = src.split(literal)[1].replace(
                "name: note,", "name: second, if-no-files-found: error,"
            )
            y["source.yml"] = (
                src + literal + step.replace("[cd]", f"[{second}]")
            ).encode()
            yield f"{label}-{int(assume)}-0", y


def run(b, out):
    out.mkdir()
    rows = {}
    for k, y in cases():
        d = out / k
        d.mkdir()
        for name, raw in y.items():
            (d / name).write_bytes(raw)
        for op in [
            [
                "compile",
                "source.yml",
                "reader.yml",
                "--scenario",
                "settings.json",
                "--output",
                "pair.smv",
            ],
            [
                "verify",
                "pair.smv",
                "--log",
                "solver.log",
                "--timeout",
                "45",
                "--answers-only",
            ],
        ]:
            with (d / op[0]).open("xb") as stdout:
                subprocess.run([b, *op], cwd=d, check=True, stdout=stdout, timeout=60)
        doc = json.loads((d / "verify").read_bytes())
        ensure(
            doc["status"] in ("completed", "completed-with-unknown-coverage")
            and doc["exit_code"] == 0
            and doc["initial_states_nonempty"]
            is doc["ctl_initial_states_nonempty"]
            is doc["answers_only"]
            is True
            and "No deadlock state exists" in (d / "solver.log").read_text(),
            k,
        )
        prop = {r["expression"]: r["value"] for r in doc["properties"]}
        ensure(
            len(prop) == len(doc["properties"])
            and all(type(v) is bool for v in prop.values()),
            k,
        )
        rows[k] = {
            "inputs": sha(encode({n: sha(v) for n, v in y.items()})),
            "smv": sha((d / "pair.smv").read_bytes()),
            "boundary": not prop["AG !pr_artifact_boundary"],
        }
    record = {
        "compiler": sha(b.read_bytes()),
        "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        "rows": rows,
    }
    (out / "result.json").write_bytes(encode(record))
    return record


def check(doc):
    ensure(
        all(re.fullmatch("[a-f0-9]{64}", doc[n]) for n in ("compiler", "solver")),
        "executables",
    )
    rows = doc["rows"]
    ensure(set(rows) == {k for k, y in cases()}, "coverage")
    misses = []
    extra = []
    for k, y in cases():
        row = rows[k]
        label, _, known = k.split("-")
        ensure(
            row["inputs"] == sha(encode({n: sha(v) for n, v in y.items()}))
            and re.fullmatch("[a-f0-9]{64}", row["smv"])
            and type(row["boundary"]) is bool,
            k,
        )
        if label in ("same", "perm"):
            if row["boundary"]:
                extra.append(k)
        elif known == "1" or label == "empty":
            ensure(row["boundary"] == (label != "empty"), k)
        elif not row["boundary"]:
            misses.append(k)
    print(
        doc["compiler"][:12], len(rows), "settings; opaque gaps", misses, "extra", extra
    )
    return misses, extra


if __name__ == "__main__":
    if len(sys.argv) == 1:
        gaps = {
            f"{label}-{assume}-0"
            for label in CASES
            if label != "empty"
            for assume in [0, 1]
        }
        repeated = {"perm-0-0", "perm-1-0"}
        expected = {
            "before": (gaps, set()),
            "first": (gaps - {"dc-0-0", "dc-1-0"}, set()),
            "revised": (set(), repeated),
            "shared": (set(), set()),
        }
        for name, values in expected.items():
            result = check(json.loads((D / f"{name}.json").read_bytes()))
            ensure(tuple(map(set, result)) == values, name)
    else:
        missing, extra = check(run(*[Path(v).resolve() for v in sys.argv[1:]]))
        ensure(not missing and not extra, "unexpected boundary")
