"""Analyze just the registered inert text controls. No connection to a repository."""

import json
import sys
from pathlib import Path

from inputs564 import TAGS, D, V, digest, need, pair, register

sys.path.insert(0, str(V / "v533"))
from offline533 import evidence, materialize, run, save


def index():
    rows = register()
    need(rows == json.loads((D / "inputs.json").read_bytes()), "registration")
    return {
        k: {"hashes": rows[k], "scanner": digest(b"".join(pair(k).values()))[:16]}
        for k in TAGS
    }


def prepare(d, create=False):
    return materialize(d, index(), lambda k, n: pair(k)[n], create)


if __name__ == "__main__":
    action, folder = sys.argv[1:]
    d = Path(folder).resolve()
    if action == "run":
        run(d, prepare)
    else:
        need(action == "audit", "mode")
    doc = evidence(d, prepare)
    if action == "run":
        save(d / "results.json", doc)
    need(json.loads((d / "results.json").read_bytes()) == doc, "identity")
    print(len(doc["records"]), "compared")
