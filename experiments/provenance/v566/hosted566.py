"""Run tools on the isolated fixtures with the experimental commit gate left in place."""

import json
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v564"))
from inputs564 import TAGS, digest, gated, need, pair
from static564 import evidence, materialize, run, save


def read(p):
    return json.loads(p.read_bytes())


def audit(doc):
    original = read(V / "v564/static.json")
    expected = read(V / "v564/observed.json")["rows"]
    need(set(doc["records"]) == set(doc["inputs"]) == set(TAGS), "population")
    for k in ("rules", "image", "codeql", "pack", "zizmor"):
        need(original[k] == doc[k], "profile")
    for k in TAGS:
        need(doc["inputs"][k]["hashes"] == expected[k]["hosted"], "hosted bytes")
    return sum(
        doc["records"][k]["alerts"] != original["records"][k]["alerts"] for k in TAGS
    )


def scan(action, w, d):
    pr = read(w / "records/pr.json")
    docs = {k: pair(k) for k in TAGS}
    for y in docs.values():
        y["reader.yml"] = gated(
            y["reader.yml"], pr["head"]["sha"], pr["head"]["repo"]["full_name"]
        )
    hashes = read(V / "v564/observed.json")["rows"]
    index = {}
    for k, y in docs.items():
        row = {n: digest(x) for n, x in y.items()}
        need(row == hashes[k]["hosted"], "fixed text controls only")
        index[k] = {"hashes": row, "scanner": digest(b"".join(y.values()))[:16]}

    def prepare(folder, create=False):
        return materialize(folder, index, lambda k, n: docs[k][n], create)

    need(action in ("run", "audit"), "action")
    if action == "run":
        run(d, prepare)
    doc = evidence(d, prepare)
    if action == "run":
        save(d / "results.json", doc)
    need(read(d / "results.json") == doc, "unchanged")
    return doc


if __name__ == "__main__":
    if len(sys.argv) == 1:
        doc = read(D / "hosted.json")
    else:
        doc = scan(
            sys.argv[1], Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve()
        )
    print("changed alert sets", audit(doc))
