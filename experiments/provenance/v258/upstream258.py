"""Do not invent a receipt when the two original workflows do not link."""

import resource
import shutil
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v256"))
from previous256 import (
    checks,
    dump,
    encode,
    inputs,
    parse,
    read,
    require,
    run,
    sha,
)
from trace165 import decode, step

LABELS = ["Prepare", "Another"]


def panels():
    original = inputs()["v186-v186-04"][1]
    cfg = read(original["settings.json"])
    yield "original", original, ["Prepare"]
    del cfg["denied_artifact_route"]
    upstream = original["source.yml"]
    reader = original["reader.yml"]
    for rev in (False, True):
        order = LABELS[::-1] if rev else LABELS
        source = cfg["runs"][0]
        sources = [
            {**source, "run": f"run{i}", "head_branch": "common"} for i in range(2)
        ]
        recipient = {**cfg["runs"][1], "run": "run2", "head_branch": "common"}
        for tag, allowed in [
            ("prepare", LABELS[:1]),
            ("another", LABELS[1:]),
            ("both", LABELS),
        ]:
            files = {
                f"source{i}.yml": upstream.replace(
                    b"name: Prepare", f"name: {name}".encode()
                )
                for i, name in enumerate(order)
            }
            files["reader.yml"] = reader.replace(
                b"[Another]", ("[" + ", ".join(allowed) + "]").encode()
            )
            require((files["reader.yml"] == reader) == (tag == "another"), "receiver")
            files["settings.json"] = encode({**cfg, "runs": [*sources, recipient]})
            yield tag + "-" + str(int(rev)), files, order


def probe(raw, m, order):
    jobs = m["ir"]["jobs"]
    objects = m["objects"]
    require(len(jobs) == len(order) + 1 and len(objects) == len(order), "size")
    names = {}
    defs = {}
    for i, label in enumerate(order):
        [obj] = [
            x
            for x in objects
            if x["job"] == i and x["step"] == 1 and x["name"] == "note"
        ]
        name = obj["id"]
        require(
            m["ir"]["workflows"][i]["name"] == label and jobs[i]["run"] == i, "order"
        )
        defs["saved_" + label] = f"fork_r{i} & {name} & {name}_untrusted"
        matches = [
            x
            for x in m.get("object_receipts", [])
            if x["object"] == name and x["job"] == len(order) and x["step"] == 0
        ]
        if matches:
            [r] = matches
            names[label] = r["received"]
            defs["delivered_" + label] = r["received"] + " & " + r["untrusted"]
    if len(names) == 2:
        require(m["variables"]["upstream_r2"]["kind"] == "FROZENVAR", "selector")
        for i, src in enumerate(order):
            defs["selected_" + src] = f"upstream_r2 = {i}"
            for dst, receipt in names.items():
                defs[src + "_" + dst] = f"(upstream_r2 = {i}) & {receipt}"
    prefix, sep, tail = raw.partition("CTLSPEC NAME ")
    require(
        sep and all(line.startswith(sep) for line in (sep + tail).splitlines()), "core"
    )
    extra = "DEFINE\n" + "".join(
        f"  test258_{n} := ({formula});\n" for n, formula in defs.items()
    )
    props = {n: "AG !test258_" + n for n in defs}
    query = (
        prefix
        + extra
        + "CTLSPEC FALSE;\n"
        + "".join("CTLSPEC " + q + ";\n" for q in props.values())
    )
    return query, props, names


def trial(d, key, y, order, b, audit):
    original = key == "original"
    if not audit:
        d.mkdir()
        for name, f in y.items():
            (d / name).write_bytes(f)
    require(all((d / n).read_bytes() == f for n, f in y.items()), "input")

    def call(tag, cmd, reject=False):
        path = d / (tag + ".json")
        log = d / (tag + ".log")
        if not audit:
            info = run(cmd, d, tag)
            dump(path, {**info, "digest": sha(log.read_bytes())})
        info = read(path.read_bytes())
        require(
            info["cmd"] == cmd
            and info["digest"] == sha(log.read_bytes())
            and type(info["code"]) is int
            and (info["code"] != 0) == reject,
            tag,
        )
        return log.read_text()

    result = {"order": order, "inputs": {n: sha(f) for n, f in y.items()}}
    if original:
        res = call("policy", checks(b)["compile"] + ["--assume-upload-input"], True)
        require(
            all(
                x in res
                for x in ["workflow-run-name-mismatch", "Prepare", "Another", "未判定"]
            )
            and not (d / "pair.smv").exists(),
            res,
        )
        result["diagnostic"] = res.strip()
    cfg = read(y["settings.json"])
    cfg.pop("denied_artifact_route", None)
    if not audit:
        (d / "general.json").write_bytes(encode(cfg))
    require(read((d / "general.json").read_bytes()) == cfg, "settings")
    call(
        "compile",
        [
            str(b),
            "compile",
            *[k for k in y if k.endswith(".yml")],
            "--scenario",
            "general.json",
            "--disable-cancel-input",
            "--assume-upload-input",
            "--trace-object-receipts",
            "--output",
            "model.smv",
        ],
    )
    raw = (d / "model.smv").read_text()
    m = read((d / "model.smv.map.json").read_bytes())
    target, props, names = probe(raw, m, order)
    if not audit:
        (d / "query.smv").write_text(target)
    require((d / "query.smv").read_text() == target, "probe")
    log = call("query", ["NuSMV", "-dynamic", "-ctt", "query.smv"])
    ans, blocks = parse(log, {"properties": props})
    traces = {}
    for i, name in enumerate(order):
        [obj] = [x for x in m["objects"] if x["job"] == i]
        symbol = obj["id"]
        if ans["saved_" + name]:
            xs, us = decode(blocks["saved_" + name])
            start = next(j for j, x in enumerate(xs) if x[symbol] == "TRUE")
            step(xs, us, start, i, 1)
            require(xs[start][symbol + "_untrusted"] == "TRUE", "origin")
            traces["saved_" + name] = start
        if ans.get("delivered_" + name):
            xs, us = decode(blocks["delivered_" + name])
            start = next(j for j, x in enumerate(xs) if x[symbol] == "TRUE")
            end = next(j for j, x in enumerate(xs) if x[names[name]] == "TRUE")
            step(xs, us, start, i, 1)
            step(xs, us, end, len(order), 0)
            slot = int(us[end - 1][f"choice_j{len(order)}_s0"])
            require(
                0 < start < end
                and slot == 1 + m["objects"].index(obj)
                and (len(names) < 2 or all(s["upstream_r2"] == str(i) for s in xs)),
                "source",
            )
            traces["delivered_" + name] = [start, end, slot]
    return {
        **result,
        "model": sha(raw.encode()),
        "probe": sha(target.encode()),
        "log": sha(log.encode()),
        "answers": ans,
        "traces": traces,
        "diagnostics": sorted({v["code"] for v in m["ir"]["diagnostics"]}),
    }


def score(rows):
    require(rows.keys() == {k for k, _, _ in panels()}, "inventory")
    for k, y, order in panels():
        r = rows[k]
        require(
            r["inputs"] == {n: sha(f) for n, f in y.items()} and r["order"] == order,
            "inputs",
        )
        expected = {"saved_" + n: True for n in order}
        for n in order:
            if k.startswith(("both", n.lower())):
                expected["delivered_" + n] = True
            if k.startswith("both"):
                expected["selected_" + n] = True
                for dst in order:
                    expected[n + "_" + dst] = n == dst
        require(r["answers"] == expected, (k, r["answers"], expected))
        print(k, sorted(r["traces"]), r["diagnostics"])


def main(d, b, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    if not audit:
        d.mkdir()
    tool = Path(shutil.which("NuSMV"))
    rows = {k: trial(d / k, k, y, order, b, audit) for k, y, order in panels()}
    result = {
        "binary": sha(b.read_bytes()),
        "solver": sha(tool.read_bytes()),
        "rows": rows,
    }
    if not audit:
        dump(d / "results.json", result)
    require(read((d / "results.json").read_bytes()) == result, "audit")
    score(rows)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        score(read(Path(__file__).with_name("results.json").read_bytes())["rows"])
    else:
        main(Path(sys.argv[1]), Path(sys.argv[2]).resolve(), "--audit" in sys.argv)
