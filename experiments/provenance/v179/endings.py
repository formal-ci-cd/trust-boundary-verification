"""Predict terminal receipt classes using only the three fixed synthetic build records."""

import json
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v178"))
from cases178 import digest, document, dump, need

PIN = "9b28f2ffdcf83cfa6c1e4de6813ed21857ab71be09a4e1ef055db90fc87f9769"


def files(*params):
    old = document(*params[:-1])
    if params[-1]:
        cfg = json.loads(old["settings.json"])
        cfg["require_artifact_selection"] = True
        old["settings.json"] = json.dumps(cfg, sort_keys=True).encode()
    return old


def index(reference):
    blob = reference.read_bytes()
    need(digest(blob) == PIN, "reference")
    d = {}
    for k, r in json.loads(blob).items():
        params = r["params"]
        valid = [
            x for x in r["reference"].values() if not params[-1] or x["consistent"]
        ]
        for required in (False, True):
            settings = [*params, required]
            payload = files(*settings)
            targets = {x["p2"] for x in valid}
            if not required and targets:
                targets.add(False)
            flags = {
                "done": bool(targets),
                "yes": True in targets,
                "no": False in targets,
                "without_save": any(not x["save"] for x in valid),
                "saved_but_not_restored": any(
                    x["save"] and (not params[4] or not required) for x in valid
                ),
            }
            d[k + "-" + str(int(required))] = {
                "params": settings,
                "files": {n: digest(f) for n, f in payload.items()},
                "expected": flags,
                "mixed_concrete": len({x["p2"] for x in valid}) == 2,
            }
    need(len(d) == 256, "rows")
    return d


if __name__ == "__main__":
    p = Path(sys.argv[2])
    dump(p, index(Path(sys.argv[1])))
    print(digest(p.read_bytes()))
