"""Select archived path interventions, then construct one alternative abstract schedule per key."""

import gzip
import json
import sys
from collections import Counter
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v442"))
from design442 import inputs, sha


def archive(version):
    merged = {}
    for stage in ("pilot", "rest"):
        doc = json.loads(gzip.decompress((V / f"v{version}/{stage}.json.gz").read_bytes()))
        assert not merged.keys() & doc["rows"].keys()
        merged.update(doc["rows"])
    return merged


def selection():
    old, controls = archive(450), archive(454)
    assert len(controls) == 384 and controls.keys() == {k for k in old if k.endswith("-u")}
    groups = Counter()
    cases = {}
    for key, record in controls.items():
        reached = [q[0] for q in record["queries"]]
        assert len(reached) == 2 and all(type(x) is bool for x in reached)
        assert len(record["flip"]) == (2 if reached[0] else 0)
        if not record["flip"]:
            assert not any(reached) and all(old[key][m][2] is None for m in ("normal", "ag"))
            groups["neither"] += 1
            continue
        paths = [old[key][m][2] for m in ("normal", "ag")]
        origins = [p["from"] for p in paths]
        assert origins[0] == origins[1] and origins[0] in (0, 1)
        if origins[0] == 0:
            assert all(reached) and all(f[1] == "TRUE" for f in record["flip"])
            groups["kept_a"] += 1
            continue
        assert all(f[:2] == ["FALSE", "FALSE"] for f in record["flip"])
        if not reached[1]:
            groups["lost_all"] += 1
            continue
        groups["alternative"] += 1
        cases[key] = paths, record["queries"][1][1]
    assert groups == {"neither": 58, "kept_a": 213, "lost_all": 103, "alternative": 10}
    return cases, groups


def schedule(order, modes, guard, origin, token):
    # Construct witnesses, not a search for shortest paths or a replay of the archived XML.
    if order == "free":
        operations = ["a:prepare", "b:prepare", "a:delete", origin + ":create",
                      ("b" if origin == "a" else "a") + ":create"]
    else:
        operations = ["b:prepare"] + (["b:delete"] if modes == "RR" else []) + ["b:create"]
        operations += ["a:prepare", "a:delete", "a:create"] if origin == "a" else ["a:prepare_failed"]
    ready, finished, live, history = set(), {}, None, []
    for operation in operations:
        who, event = operation.split(":")
        assert who not in finished
        if order == "ba" and who == "a":
            assert finished.get("b") == "success"
        if event == "prepare_failed":
            finished[who] = "failure"
        elif event == "prepare":
            ready.add(who)
        elif event == "delete":
            assert who in ready and modes["ab".index(who)] == "R"
            live = None
        else:
            assert event == "create" and who in ready
            if live is None:
                live = who
                finished[who] = "success"
            else:
                finished[who] = "failure"
                operation += "_collision"
        history.append([operation, live])
    assert live == origin and set(finished) == {"a", "b"}
    status = "failure" if "failure" in finished.values() else "success"
    writer, = [i for i, right in enumerate(guard[2:]) if right == "w"]
    assert guard[writer] in ("A", status[0].upper())
    writes = origin == "b" and token
    return {"operations_and_live": history, "sender_result": status,
            "receipt": {"from": "ab".index(live), "to": writer + 2, "object": "object_" + str("ab".index(live)),
                        "producer_requested": "write" if live == "b" else "read",
                        "producer_effective_write": writes, "receiver_effective_write": True,
                        "gain": not writes}}


def predict():
    registry = json.loads((V / "v442/expected.json").read_bytes())
    cases, groups = selection()
    rows = {}
    for k, (paths, query_hash) in sorted(cases.items()):
        order, modes, flags, guard, token = k.split("-")
        assert flags in ("100", "110") and token == "u"
        assert (order == "ba" and guard == "AAwr" and modes in ("RN", "RR")) or (
            order == "free" and modes == "RN" and guard in ("AAwr", "AFrw", "SFrw"))
        y = inputs(order, modes, *flags, guard, token)
        hashes = {name: sha(blob) for name, blob in y.items()}
        assert hashes == registry[k][0]
        cfg = json.loads(y["settings.json"])
        assert cfg["runs"][0]["fork"] and cfg["split_artifact_overwrite"]
        assert "send_write_tokens" not in cfg and "operation_outcome" not in cfg
        assert cfg["assume_overwrite_delete"] == (flags == "110")
        old = schedule(order, modes, guard, "b", False)
        flipped = schedule(order, modes, guard, "b", True)
        alternative = schedule(order, modes, guard, "a", True)
        assert old["operations_and_live"] == flipped["operations_and_live"]
        assert old["receipt"]["gain"] and not flipped["receipt"]["gain"] and alternative["receipt"]["gain"]
        assert all(0 < p["save"] < p["take"] and p["to"] == old["receipt"]["to"] for p in paths)
        rows[k] = {"hashes": hashes, "v454_true_query": query_hash,
                   "old_save_take": [[p["save"], p["take"]] for p in paths],
                   "must": {**alternative["receipt"], "send_write_tokens": True,
                            "sender_result": "success" if order == "ba" else
                            ("failure" if guard != "AAwr" else "either"),
                            "b_saved": True if order == "ba" else (False if guard != "AAwr" else "either")},
                   "constructed_b": old, "constructed_a": alternative}
    return {"counts": groups, "rows": rows}


if __name__ == "__main__":
    if not __debug__:
        raise ValueError("run without -O")
    print(json.dumps(predict(), sort_keys=True, indent=2))
