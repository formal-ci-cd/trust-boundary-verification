import json
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v157"), str(V / "v181")]
from design181 import digest, dump, generate, need
from design181 import plan as main_plan
from orders import material, vectors


def inputs(mode, args):
    if mode == "delete":
        return generate(*args)
    f = material(args)
    cfg = json.loads(f["settings.json"])
    cfg["require_artifact_selection"] = True
    f["settings.json"] = json.dumps(cfg, sort_keys=True).encode()
    return f


def expected(hit, write, branch):
    return {
        "a": "a" in hit,
        "b": "b" in hit,
        "p2": bool(hit),
        "write": bool(hit) and write,
        "ready": True,
        "later": True,
        "both": False,
        "branch": branch,
        "late": False,
    }


def delete_cases():
    for key, r in main_plan().items():
        if not key.endswith("-free"):
            continue
        guard, proceed, gate, write, _ = r["params"]
        for delete in [False, True]:
            possible = set()
            for head in ["other", "topic"]:
                attempt = guard in ("always", head) and guard != "never"
                replaced = attempt and delete
                ok = not attempt or replaced or proceed
                if gate == "either" or (gate == "success") == ok:
                    possible.add("b" if replaced else "a")
            yield (
                key[:3] + str(int(delete)),
                "delete",
                r["params"],
                int(delete),
                expected(possible, write, False),
            )


def order_cases():
    for i, v in enumerate(vectors()):
        mode, gate, oa, ob, ca, cb, w = v
        if mode != "free" or oa or ob:
            continue
        for order in ("either", "ab", "ba", "ready"):
            possible = set()
            for first, last in (
                ["ab", "ba"] if order in ("either", "ready") else [order]
            ):
                ok = {"a": ca, "b": cb}[last]
                if gate == "all" or (gate == "success") == ok:
                    possible.add(first)
            yield (
                f"t{i:03d}-{order}",
                "schedule",
                list(v),
                order,
                expected(possible, w, len(possible) == 2),
            )


def registry():
    out = {}
    for it in [delete_cases(), order_cases()]:
        for k, mode, args, lock, e in it:
            f = inputs(mode, args)
            out[k] = {
                "mode": mode,
                "args": args,
                "lock": lock,
                "expected": e,
                "files": {n: digest(blob) for n, blob in f.items()},
            }
    need(len(out) == 168, "size")
    return out


if __name__ == "__main__":
    path = Path(sys.argv[1])
    dump(path, registry())
    print(digest(path.read_bytes()))
