"""Check workflow conclusion and raw matrix job failures as distinct observations."""

import shutil
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v531"))
from check531 import measure
from observe531 import digest, encode, need, read_file, report

TAGS = ("strict", "tolerant")


def inputs():
    return {p.name: p.read_bytes() for p in (D / "workflows").glob("*.yml")}


def observe(src, repo):
    need(
        all((repo / n).read_bytes() == v for n, v in inputs().items()), "hosted sources"
    )
    return {tag: report(src, tag, True) for tag in TAGS}


def validate(obs):
    need(set(obs) == set(TAGS), "cohort")
    for tag, o in obs.items():
        fail = 0 if tag == "strict" else 1
        need(
            o["source"] == ("failure" if not fail else "success")
            and o["receiver"] == "success"
            and o["linked_by_run_id"],
            tag,
        )
        need(
            o["downloads"] == {"note-required": "check[0]@1", "note-soft": "check[1]@1"}
            and o["markers"] == {"note-required": "NOTE-X", "note-soft": "NOTE-X"},
            tag,
        )
        for i in range(2):
            j = o["jobs"][f"check[{i}]"]
            need(
                j["status"] == ("failure" if i == fail else "success")
                and j["steps"][2]["conclusion"]
                == ("failure" if i == fail else "skipped"),
                tag,
            )


def run(root, b):
    o = read_file(D / "observed.json")
    validate(o)
    root.mkdir()
    results = {}
    for tag in TAGS:
        r = measure(root, b, tag, o[tag], False, False, inputs())
        m = read_file(root / (tag + "-free-same") / "pair.smv.map.json")
        flags = {j["id"]: j.get("continue_on_error", False) for j in m["ir"]["jobs"]}
        need(flags == {"check[0]": False, "check[1]": True, "collect": False}, flags)
        r["policies"] = flags
        results[tag] = r
    data = {
        "compiler": digest(b.read_bytes()),
        "solver": digest(Path(shutil.which("NuSMV")).read_bytes()),
        "definitions": {n: digest(v) for n, v in inputs().items()},
        "observations_sha": digest((D / "observed.json").read_bytes()),
        "rows": results,
    }
    (root / "records.json").write_bytes(encode(data))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--observe"]:
        sys.stdout.buffer.write(encode(observe(*map(Path, sys.argv[2:]))))
    else:
        work, b = map(Path, sys.argv[1:])
        run(work, b.resolve())
