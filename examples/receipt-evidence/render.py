"""Build a local presentation of archived finite-model states. No workflow execution."""

import json
import sys
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
V = HERE.parents[1] / "experiments/provenance"


def need(ok, label):
    if not ok:
        raise ValueError(label)


def build():
    source = V / "v324/results.json"
    data = json.loads(source.read_bytes())
    delta = json.loads((V / "v324/difference.json").read_bytes())
    history = json.loads((V / "v322/results.json").read_bytes())
    arms = json.loads((V / "v324/arms.json").read_bytes())
    need(data["case"] == "left-010000110", "configuration")
    [ctl] = [r for r in history["rows"] if r[0] == data["case"]]
    for i, arm in enumerate(("success", "preselected"), 2):
        need([arms[arm][k] for k in ("bits", "queries", "ctl_log")] == ctl[i], arm)
    for name in ("inputs", "states", "definitions"):
        a, b = (data[key][name] for key in ("keep", "replace"))
        need(len(a) == len(b) == (9 if name == "inputs" else 10), name)
        diff = {}
        for i, (left, right) in enumerate(zip(a, b, strict=True)):
            need(
                left.keys() == right.keys()
                and len(left) == {"states": 92, "inputs": 6, "definitions": 7}[name],
                "items",
            )
            items = {k: [v, right[k]] for k, v in left.items() if v != right[k]}
            if items:
                diff[str(i)] = items
        need(diff == delta[name], "difference")
    need(
        list(delta["states"]) == ["6", "7", "8", "9"]
        and delta["inputs"]["5"] == {"artifact_delete_j1_s1": ["FALSE", "TRUE"]},
        "split",
    )
    for i, key in enumerate(("keep", "replace")):
        terminal = data[key]["definitions"][-1]
        need(
            terminal["pr_object_restored"] == "TRUE"
            and (terminal["pr_artifact_boundary"] == "TRUE") == bool(i),
            key,
        )
    bits = ctl[1][0]
    need(bits[3] == "1" and ctl[2][0][3] == ctl[3][0][3] == "0", "branch")
    return {
        "record": data,
        "diff": delta,
        "hash": sha256(source.read_bytes()).hexdigest(),
    }


if __name__ == "__main__":
    payload = json.dumps(build(), ensure_ascii=True, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    html = (HERE / "view.html").read_text()
    need(html.count("@@TRACE@@") == 1, "placeholder")
    dest = Path(sys.argv[1])
    with dest.open("x", encoding="utf-8") as f:
        f.write(html.replace("@@TRACE@@", payload))
    print(dest)
