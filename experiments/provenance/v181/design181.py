"""Expected outcomes from a frozen head and a post-checkpoint replacement choice."""

import itertools
import json
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v169"))
from design169 import digest, docs, dump, need


def generate(guard, proceed, accept, write, head):
    f = docs(True, "new", True, proceed, accept, write)
    phrase = b"      - if: true\n        continue-on-error:"
    need(f["source.yml"].count(phrase) == 1, "control")
    op = {"always": "true", "never": "false", "topic": "github.head_ref == 'topic'"}[
        guard
    ]
    f["source.yml"] = f["source.yml"].replace(
        phrase, f"      - if: {op}\n        continue-on-error:".encode()
    )
    config = json.loads(f["settings.json"])
    config["require_artifact_selection"] = True
    if head != "free":
        config["runs"][0]["head_branch"] = head
    f["settings.json"] = json.dumps(config, sort_keys=True).encode()
    return f


def possible(guard, proceed, accept, h):
    enabled = guard == "always" or (guard == "topic" and h == "topic")
    if not enabled:
        return {"old"} if accept != "failure" else set()
    if proceed:
        return {"old", "new"} if accept != "failure" else set()
    return {"either": {"old", "new"}, "success": {"new"}, "failure": {"old"}}[accept]


def prediction(guard, proceed, accept, write, head):
    outcomes = [
        possible(guard, proceed, accept, h)
        for h in (["topic", "other"] if head == "free" else [head])
    ]
    union = set.union(*outcomes)
    return {
        "start": True,
        "save": True,
        "p2": bool(union),
        "write": bool(union) and write,
        "old": "old" in union,
        "new": "new" in union,
        "both": False,
        "wrong_old": False,
        "wrong_new": False,
        "checkpoint": True,
        "final_checkpoint": True,
        "branch": any(len(x) == 2 for x in outcomes),
        "late_branch": False,
    }


def plan():
    out = {}
    for i, opts in enumerate(
        itertools.product(
            ["always", "never", "topic"],
            [False, True],
            ["either", "success", "failure"],
            [False, True],
        )
    ):
        for head in ["free", "topic", "other"]:
            args = (*opts, head)
            out[f"c{i:02d}-{head}"] = {
                "params": list(args),
                "expected": prediction(*args),
                "files": {n: digest(data) for n, data in generate(*args).items()},
            }
    need(
        len({tuple(x["files"].values()) for x in out.values()}) == len(out) == 108,
        "count",
    )
    return out


if __name__ == "__main__":
    dest = Path(sys.argv[1])
    dump(dest, plan())
    print(digest(dest.read_bytes()))
