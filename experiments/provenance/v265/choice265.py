"""Compare transition-time inputs to initial decisions and replay identical projections."""

import re
import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v261"), str(V / "v264")]
from threshold import design, encode, files, require, sha
from traces264 import PIN, complete_log, completion, dump, frames, read, run, xml

sys.path.insert(0, str(V / "v187"))
from evaluate import parse

DENIED = [
    "no_denied_artifact_available",
    "no_denied_artifact_restored",
    "no_denied_artifact_restored_contents_write",
    *[
        f"no_denied_outcome_{when}{suffix}"
        for when in ("saved", "sent")
        for suffix in ("", "_yes", "_no", "_branch", "_stuck")
    ],
]


def move(raw, m, k):
    names = [s for s in m["variables"] if s.startswith("artifact_delete_")]
    require(len(names) == k, "delete inputs")
    fixed = raw
    for name in names:
        require(m["variables"][name]["kind"] == "IVAR", "input")
        suffix = name.removeprefix("artifact_delete_")
        decl = f"  {name} : boolean;\n"
        guard = f"(artifact_begin_{suffix} & {name}) : FALSE;"
        require(
            raw.count(decl) == 1 and raw.count(guard) + 1 == raw.count(name),
            "use sites",
        )
        require(
            raw.index(decl) > raw.index("\nIVAR\n") and raw.count("\nFROZENVAR\n") == 1,
            "section",
        )
        fixed = fixed.replace(decl, "").replace("\nFROZENVAR\n", "\nFROZENVAR\n" + decl)
    return fixed, names


def ctl(d, tag, text, props, audit):
    path = d / (tag + ".smv")
    meta = d / (tag + ".json")
    args = ["NuSMV", "-ctt", "-dynamic", "-dcx", "-df", path.name]
    if not audit:
        path.write_text(text)
        dump(meta, run(args, d, tag))
    r = read(meta.read_bytes())
    require(r["cmd"] == args and path.read_text() == text, "input")
    log = (d / (tag + ".log")).read_bytes()
    out = {"query": sha(text.encode()), "log": sha(log), "ms": r["ms"]}
    if r["code"] != 0:
        return {**out, "unknown": str(r["code"])}
    try:
        values, _ = parse(log.decode(), {"properties": props})
        out["answers"] = [values[n] for n in DENIED]
    except (ValueError, KeyError) as e:
        out["unknown"] = str(e)
    return out


def replay(src, d, names, m, tag, previous, audit):
    blob = (src / (tag + "-full.xml")).read_bytes()
    require(sha(blob) == previous["trace"], "source trace")
    xs, us = frames(blob, m, True)
    decisions = {}
    for name in names:
        j = re.fullmatch("artifact_delete_j([0-9]+)_s1", name)[1]
        ticks = [
            i
            for i, (s, u) in enumerate(zip(xs[:-1], us, strict=True))
            if u["actor"] == str(int(j) + 1)
            and s["pc_j" + j] == "s1"
            and s[f"artifact_pending_j{j}_s1"] == "FALSE"
        ]
        [tick] = ticks
        require(
            xs[tick + 1][f"artifact_pending_j{j}_s1"] == "TRUE", "delete transition"
        )
        decisions[name] = us[tick][name]
    ys = [{**s, **decisions} for s in xs]
    vs = [{n: v for n, v in u.items() if n not in decisions} for u in us]
    seed = xml(vs, len(vs), ys)
    path = d / (tag + ".xml")
    meta = d / (tag + ".json")
    cmd = ["NuSMV", "-int"]
    if not audit:
        path.write_bytes(seed)
        dump(meta, run(cmd, d, tag, completion(tag)))
    record = read(meta.read_bytes())
    require(
        path.read_bytes() == seed and record["cmd"] == cmd and record["code"] == 0,
        "command",
    )
    complete_log((d / (tag + ".log")).read_text(), len(ys))
    variables = {
        n: {**v, "kind": "FROZENVAR"} if n in names else v
        for n, v in m["variables"].items()
    }
    new = (d / (tag + "-full.xml")).read_bytes()
    require(frames(new, {"variables": variables}, True) == (ys, vs), "full projection")
    c = previous["c"]
    require(sha(encode(xs[c])) == previous["state"], "original checkpoint")
    return {
        "old": previous["state"],
        "new": sha(encode(ys[c])),
        "bits": decisions,
        "trace": sha(new),
    }


def compare(k, ref, root, src, b, previous, audit):
    d = root / k
    y = files(*ref["args"])
    cmd = [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--output",
        "pair.smv",
    ]
    if not audit:
        d.mkdir()
        for name, v in y.items():
            (d / name).write_bytes(v)
        dump(d / "compile.json", run(cmd, d, "build"))
    r = read((d / "compile.json").read_bytes())
    require(
        r["cmd"] == cmd
        and r["code"] == 0
        and all(sha((d / name).read_bytes()) == h for name, h in ref["sha"].items()),
        "compile",
    )
    raw = (d / "pair.smv").read_text()
    m = read((d / "pair.smv.map.json").read_bytes())
    fixed, names = move(raw, m, ref["args"][1])
    props = {name: m["properties"][name] for name in DENIED}
    result = {"model": sha(raw.encode()), "moved": sorted(names)}
    for tag, txt in [("late", raw), ("initial", fixed)]:
        head, sep, tail = txt.partition("CTLSPEC NAME ")
        require(
            sep and all(s.startswith(sep) for s in (sep + tail).splitlines()), "core"
        )
        probe = (
            head
            + "CTLSPEC FALSE;\n"
            + "".join(f"CTLSPEC {f};\n" for f in props.values())
        )
        result[tag] = ctl(d, tag, probe, props, audit)
    if ref["expected"]["c_branch"]:
        require(previous[k]["model"] == result["model"], k)
        if not audit:
            (d / "all.smv").write_text(fixed)
        require((d / "all.smv").read_text() == fixed, "replay model")
        contrasts = [
            replay(src / k, d, names, m, t, previous[k][t], audit)
            for t in ["keep", "replace"]
        ]
        a, z = contrasts
        require(
            a["old"] == z["old"]
            and a["new"] != z["new"]
            and sum(a["bits"][n] != z["bits"][n] for n in names) == 1,
            "same observed state",
        )
        result["traces"] = contrasts
    return result


def score(rows, ref):
    require(rows.keys() == ref.keys(), "inventory")
    for tag in ("late", "initial"):
        diff = []
        totals = []
        for key, r in rows.items():
            expect = list(ref[key]["expected"].values())
            if tag == "initial":
                expect[6] = False
            x = r[tag]
            if "unknown" in x:
                continue
            totals.append(x["answers"])
            if expect != x["answers"]:
                diff.append(key)
        print(
            tag,
            len(totals),
            "unknown",
            len(ref) - len(totals),
            "different",
            diff,
            "positive",
            [sum(x) for x in zip(*totals, strict=True)],
        )
        require(not diff and len(totals) == len(ref), "incomplete or different answers")
    print("paired", sum("traces" in r for r in rows.values()))


def panel():
    return {k: r for k, r in design(6).items() if r["args"][-1]}


def main(root, src, b, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = panel()
    require(sha(encode(design())) == PIN and len(ref) == 21, "pin")
    prev = read((src / "results.json").read_bytes())
    meta = {
        "binary": sha(b.read_bytes()),
        "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
    }
    require(prev["pin"] == PIN and all(prev[k] == v for k, v in meta.items()), "tools")
    if not audit:
        root.mkdir()
    with ThreadPoolExecutor(5) as pool:
        rows = dict(
            zip(
                ref,
                pool.map(
                    lambda k: compare(k, ref[k], root, src, b, prev["rows"], audit), ref
                ),
                strict=True,
            )
        )
    data = {"meta": meta, "pin": PIN, "rows": rows}
    if not audit:
        dump(root / "results.json", data)
    require(read((root / "results.json").read_bytes()) == data, "audit")
    score(rows, ref)


def verify_recorded():
    """Compare the original half to a second run, and both projections to v264."""
    data = read(Path(__file__).with_name("results.json").read_bytes())
    trials = read((V / "v264/results.json").read_bytes())
    prior = read((V / "v262/results.json").read_bytes())
    require(
        data["pin"] == trials["pin"] == prior["pin"] == PIN == sha(encode(design())),
        "pin",
    )
    require(
        data["meta"] == prior["meta"]
        and all(trials[k] == v for k, v in data["meta"].items()),
        "tools",
    )
    ref = panel()
    for key, spec in ref.items():
        r = data["rows"][key]
        baseline = prior["rows"][key]
        require(
            r["model"] == baseline["model"] and r["late"]["query"] == baseline["probe"],
            key,
        )
        require(
            r["late"]["answers"] == [baseline["answers"][k] for k in spec["expected"]],
            key,
        )
        require(len(set(r["moved"])) == len(r["moved"]) == spec["args"][1], key)
        require((r["late"]["query"] != r["initial"]["query"]) == bool(r["moved"]), key)
        require(("traces" in r) == spec["expected"]["c_branch"], key)
        if "traces" in r:
            a, b = r["traces"]
            old = trials["rows"][key]
            require(
                old["model"] == r["model"]
                and a["old"]
                == b["old"]
                == old["keep"]["state"]
                == old["replace"]["state"]
                and a["new"] != b["new"],
                key,
            )
            require(set(a["bits"]) == set(b["bits"]) == set(r["moved"]), key)
            changed = [k for k in a["bits"] if a["bits"][k] != b["bits"][k]]
            require(changed == [old["changes"][0][1]], key)
    score(data["rows"], ref)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        verify_recorded()
    else:
        main(
            Path(sys.argv[1]),
            Path(sys.argv[2]),
            Path(sys.argv[3]).resolve(),
            "--audit" in sys.argv,
        )
