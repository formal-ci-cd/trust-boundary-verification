"""Rebuild historical trial records from pinned synthetic inputs and the integrated release."""

import json
import resource
import shutil
import subprocess
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / p) for p in ("v331", "v350")]
import replay350
from check331 import SETS, STAMP, compare, dump, need, prior, read, sha, verify

BIN = "8b23c253d7d60b4e5a2f4bd628e21d6667c9fa4c0dd3c98a40835fe0bb41a02f"
TOOLS = [BIN, STAMP[1]]
EXTRA = {
    "parallel": ("v346/results.json", "binary", 480),
    "errors": ("v350/results.json", "bin", 72),
    "typed": ("v352/results.json", None, 29),
}


def predicted(key):
    if key in SETS:
        p, field, count = prior(key), "tools", SETS[key][2]
    else:
        name, field, count = EXTRA[key]
        p = V / name
    data = read(p)
    if field:
        data[field] = TOOLS if field == "tools" else BIN
    content = (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()
    return {"prior": sha(p.read_bytes()), "rows": count, "integrated": sha(content)}


def execute(d, b, key):
    def stamps():
        return [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))]

    need(stamps() == TOOLS, "release")
    if key in SETS:
        verify(d, b, key, TOOLS)
        compare(d, key, TOOLS)
    else:
        path = d / key
        if key == "parallel":
            path.mkdir()
            for stage in ("pilot", "main"):
                for a in ([], ["--audit"]):
                    subprocess.run(
                        [
                            sys.executable,
                            "-B",
                            V / "v346/parallel346.py",
                            path,
                            b,
                            stage,
                            *a,
                        ],
                        check=True,
                    )
        elif key == "errors":
            for audit in (False, True):
                replay350.run(path, b, audit, BIN)
        elif key == "typed":
            from panel352 import cases, check

            path.mkdir()
            data = read(V / "v352/results.json")
            actual = {}
            for name, axis, expr, want in cases():
                got = check(b, name, axis, expr)
                actual[name] = got
                need(got == want == data[name]["after"], name)
            # Compare the release directly to the expected column. The baseline
            # column is not recomputed in this arm.
            dump(path / "results.json", actual)
    need(stamps() == TOOLS, "changed binary")


def inspect(key, folder=None):
    target = predicted(key)
    if key == "typed":
        a = read(V / EXTRA[key][0])
        answer = {k: r["expected"] for k, r in a.items()}
        need(len(answer) == target["rows"], key)
        target["integrated"] = sha(
            (json.dumps(answer, sort_keys=True, indent=2) + "\n").encode()
        )
    if folder:
        f = folder / key / "results.json"
        got = sha((json.dumps(read(f), sort_keys=True, indent=2) + "\n").encode())
        need(got == target["integrated"], key + " difference")
    return target


def main():
    keys = ["typed", "errors", "parallel", *SETS]
    if len(sys.argv) == 1:
        data = read(Path(__file__).with_name("results.json"))
        need(
            data == {"tools": TOOLS, "groups": {k: inspect(k) for k in keys}},
            "identities",
        )
        print("integrated groups", len(keys))
        return
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    d, b = (Path(x).resolve() for x in sys.argv[1:3])
    if "--one" in sys.argv:
        key = sys.argv[-1]
        need(key in keys, "cohort")
        sys.path.insert(0, str(V / "v352"))
        execute(d, b, key)
        print(key, inspect(key, d), flush=True)
        return
    if "--audit" not in sys.argv:
        d.mkdir()
        for k in keys:
            subprocess.run(
                [sys.executable, "-B", __file__, d, b, "--one", k], check=True
            )
        dump(
            d / "results.json",
            {"tools": TOOLS, "groups": {k: inspect(k, d) for k in keys}},
        )
    need(
        read(d / "results.json")
        == {"tools": TOOLS, "groups": {k: inspect(k, d) for k in keys}},
        "complete",
    )


if __name__ == "__main__":
    main()
