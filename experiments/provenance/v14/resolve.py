"""Join evidence only for identical measured models. Per-row evidence stays local."""

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v12"))
from search import TARGET, check, data, lines, read, sha

# isort: split
from combine import collect
from records import REQUEST, decode, first_receipt, load_result

GROUPS = ("dev", "confirm")
KINDS = ("save", "object", "member")
BASE = Path("outputs")


def put(row, method, verdict, model):
    check(
        row["model"] == model and method not in row["evidence"], "changed model or repeated method"
    )
    check(verdict in ("present", "absent", "unknown"), "not a verdict")
    values = set(row["evidence"].values()) | {verdict}
    check(not {"present", "absent"} <= values, "conflicting witnesses")
    row["evidence"][method] = verdict
    row["result"] = next((v for v in ("present", "absent") if v in values), "unknown")


def direct(path, kind, models):
    ids = list(map(int, (path / "order").read_text().split()))
    check(set(ids) == set(models) and len(ids) == len(models), "changed IDs")
    files = [path / "commands", path / "order", *[path / f"{i}.smv" for i in ids]]
    check(
        files[0].read_bytes() == REQUEST[kind]
        and (path / "SHA256SUMS").read_text()
        == "".join(sha(f) + "  " + f.name + "\n" for f in files),
        "command or files",
    )
    result = {}
    for i, raw, meta in data(path, ids):
        f = path / f"{i}.smv"
        check(sha(f) == models[i]["solver"][kind], "input")
        if kind == "load":
            result[i] = load_result(raw, meta["exit"])
            continue
        obs = decode(kind, raw, meta["exit"])
        if meta["exit"]:
            obs["existence"] = "unknown"
        if obs["existence"] == "present":
            if kind == "object":
                first_receipt(f.read_text(), raw, models[i]["graph"]["entries"])
            else:
                check("v3_created = TRUE" in raw.decode().split("LIVE")[-1], "save")
        result[i] = dict(**obs, exit=meta["exit"])
    return result


def rows(root, group):
    d = root / "bench" / group
    check(sha(d / "reports.jsonl") == read(d / "inputs.json")["rows"], "reports")
    z = lines(d / "reports.jsonl")
    check([r["id"] for r in z] == list(range(500)), "sample")
    return z


def contract(group, kind, old, new, updated, table, strict):
    a, b, c = old[group], new[group], updated[group]
    before = {}
    delta = {}
    for i, (x, y, z) in enumerate(zip(a, b, c, strict=True)):
        check(
            x["input"] == y["input"] == z["input"] and y["solver"] == z["solver"],
            "unmatched input or model",
        )
        if kind in x["solver"]:
            before[i] = x
        check(kind not in x["solver"] or kind in z["solver"], "dropped")
        if kind not in z["solver"]:
            continue
        h = z["solver"][kind]
        check(sha(V8 / "both/bench" / group / kind / f"{i}.smv") == h, "current")
        if x["solver"].get(kind) != h:
            delta[i] = z
        if kind != "load":
            table[group, i, kind] = {
                "model": h,
                "evidence": {},
                "result": "unknown",
                "changed": i in delta,
            }
    bykey = {}
    d = V6 / "bench" / group / kind
    if (d / "traces.tgz").is_file():
        bykey = direct(d, kind, before)
    elif strict:
        raise ValueError("missing " + str(d))
    if delta:
        check(
            group == "confirm" and set(delta) == ({122} if kind == "object" else {122, 206}),
            "delta",
        )
        bykey.update(direct(V7 / "split-delta/confirm" / kind, kind, delta))
    if kind == "load":
        check(
            len(bykey) == sum(1 for z in c if "load" in z["solver"])
            and all(o["load"] == "accepted" for o in bykey.values()),
            "load",
        )
        return len(bykey)
    for i, r in bykey.items():
        row = table[group, i, kind]
        put(row, "direct", r["existence"], c[i]["solver"][kind])
        row["order"] = r["invariant"]
        row["exit"] = r["exit"]


def evidence(table, strict):
    for g in GROUPS:
        collect(V6, V9, g, strict)
        for entry in read(V9 / "original" / g / "verified.json"):
            row = table[g, int(entry["id"]), entry["kind"]]
            if row["changed"]:
                continue
            if entry["status"] == "replayed":
                put(row, f"replay-{entry['rank']}", "present", entry["model"])
    delta = V12 / "delta.json"
    if strict or delta.is_file():
        for n, r in enumerate(read(delta)):
            if r["status"] == "replayed":
                put(table["confirm", 206, "save"], "new-" + str(n), "present", r["base"])
    if (V7 / "longer/result.json").is_file():
        x = read(V7 / "longer/result.json")
        if x["status"] == "present":
            put(table["confirm", 206, "save"], "long", "present", sha(V7 / "longer/206.smv"))
    if strict:
        open_cases = {
            k[:2] for k, v in table.items() if k[-1] == "object" and v["result"] == "unknown"
        }
        check(open_cases == set(TARGET), "selection changed")
    attempts = read(V12 / "answers.json")
    check(
        len(attempts) == 98 and {(r["group"], r["id"]) for r in attempts} == set(TARGET), "retries"
    )
    for n, r in enumerate(attempts):
        if r["status"] == "replayed":
            put(table[r["group"], r["id"], "object"], "retry-" + str(n), "present", r["original"])
    for g, i in [("dev", 294), ("confirm", 173)]:
        r = read(V12 / "proofs2/results.json")[g]
        check(
            r["result"] == "true" and sha(V12 / "proofs2" / g / "solver.log") == r["log"], "proof"
        )
        put(table[g, i, "object"], "proof", "absent", r["base"])


def members(table, strict):
    p = V11 / "main"
    observed = read(p / "index.json")
    check(
        len(observed) == sum(k[2] == "save" for k in table)
        and {(r["group"], r["id"]) for r in observed} == {k[:2] for k in table if k[2] == "save"},
        "member population",
    )
    answers = read(p / "answers.json") if strict or (p / "answers.json").is_file() else None
    extra = read(V11 / "extra.json")
    check(set(extra) == {str(n) for n, r in enumerate(observed) if r["count"]}, "member cases")
    for n, r in enumerate(observed):
        g, i = r["group"], r["id"]
        check(r["objects"] == ((g, i, "object") in table), "paired objects")
        if not r["count"]:
            continue
        model = sha(p / f"{n}.smv")
        check(model == r["model"], "member model")
        row = table[g, i, "member"] = {
            "model": model,
            "evidence": {},
            "changed": False,
            "result": "unknown",
        }
        if answers:
            ans = answers[n]
            put(row, "direct", ans["existence"], ans["model"])
            row.update(order=ans["invariant"], exit=ans["exit"])
        if extra[str(n)]["status"] == "replayed":
            put(row, "replay", "present", model)
        else:
            proof = read(V11 / "strength/report.json")["reverse"]
            check(
                proof["status"] == "proved" and proof["log"] == sha(V11 / "strength/reverse/log"),
                "member proof",
            )
            put(row, "proof", "absent", proof["base"])
    x = read(V13 / "all/answers.json")
    keys = set()
    for r in x:
        key = r["group"], r["id"], r["kind"]
        check(key not in keys and r["base"] == table[key]["model"], "instant")
        keys.add(key)
        table[key]["instant"] = r["verdict"]
    check(keys == {k for k in table if k[2] != "save"}, "missing instant")


def summarize(table):
    out = {}
    for g in GROUPS:
        out[g] = {}
        for kind in KINDS:
            z = [v for k, v in table.items() if k[0] == g and k[2] == kind]
            out[g][kind] = {
                "n": len(z),
                "direct": Counter(v["evidence"].get("direct", "pending") for v in z),
                "direct_consistency": Counter(v.get("order", "pending") for v in z),
                "instant": Counter(v["instant"] for v in z if "instant" in v),
                "direct_exits": Counter(v["exit"] for v in z if "exit" in v),
                "overall": Counter(v["result"] for v in z),
                "changes": Counter(
                    v["evidence"].get("direct", "pending") + " -> " + v["result"] for v in z
                ),
            }
    for (g, i, kind), v in table.items():
        if kind == "save":
            continue
        p = table[g, i, "object" if kind == "member" else "save"]
        check(v["result"] != "present" or p["result"] != "absent", "contradictory levels")
    return out


def resolve(dest, strict):
    table = {}
    versions = [{g: rows(base, g) for g in GROUPS} for base in (V6, V7 / "rollout", V8 / "both")]
    loaded = {}
    for g in GROUPS:
        for kind in ["load", "save", "object"]:
            n = contract(g, kind, *versions, table, strict)
            if kind == "load":
                loaded[g] = n
    evidence(table, strict)
    members(table, strict)
    report = {"complete_inputs": strict, "loaded": loaded, "groups": summarize(table)}
    dest.mkdir()
    (dest / "internal.json").write_text(
        json.dumps([dict(group=k[0], id=k[1], kind=k[2], **v) for k, v in table.items()], indent=2)
    )
    (dest / "summary.json").write_text(json.dumps(report, sort_keys=True, indent=2) + "\n")
    for group, data_ in report["groups"].items():
        print(group, [(k, v["overall"]) for k, v in data_.items()])


V6, V7, V8, V9, V11, V12, V13 = [BASE / f"provenance-v{n}" for n in (6, 7, 8, 9, 11, 12, 13)]

if __name__ == "__main__":
    check(sys.argv[2] in ("pending", "complete"), "mode")
    resolve(Path(sys.argv[1]), sys.argv[2] == "complete")
