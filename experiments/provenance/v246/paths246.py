"""Replay both helper orders with all non-scheduler inputs fixed."""

import shutil
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from xml.etree import ElementTree as ET

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v196"), str(V / "v234"), str(V / "v165")]
from panel import dump, read, run
from paths196 import frames, preserves
from replay196 import complete_log, completion
from timing234 import design, encode, files, require, sha


def schedule(late, swap, hit):
    prepare = [1, 1, 2, 2]
    order = [2, 1] if swap else [1, 2]
    before = prepare + ([] if late else [0, 0, 0])
    return (
        before + order + ([0] * 4 if late else [0]) + [3] * (1 + hit),
        len(before),
        9 if late else 7,
    )


def seed(order, t, prefix, hit):
    tree = ET.Element(
        "counter-example", type="0", id="1", desc="Fixed non-scheduler inputs"
    )

    def group(node, kind, seq, items):
        dest = ET.SubElement(node, kind, id=str(seq))
        for k, v in sorted(items.items()):
            ET.SubElement(dest, "value", variable=k).text = v

    for i in range(len(order) + 1):
        node = ET.SubElement(tree, "node")
        x = prefix[0][i] if prefix and i <= t else {"fork_r0": "TRUE"}
        if i == len(order):
            x["pc_j3"] = "done" if hit else "skipped"
        group(node, "state", i + 1, x)
        if i < len(order):
            u = {
                "actor": str(order[i] + 1),
                "cancel_job": "0",
                "operation_success": "TRUE",
                "choice_j3_s0": "1",
            }
            group(node, "input", i + 2, u)
    ET.SubElement(tree, "loops").text = " "
    return ET.tostring(tree, encoding="utf-8", xml_declaration=True)


def record_path(d, m, r, swap, prefix, audit):
    a, b, same, gate, _ = r["args"]
    late = r["late"]
    require(same and a != b and gate in ("success", "failure"), "contrast")
    hit = ((a if swap else b) == "C") == (gate == "success")
    order, t, c = schedule(late, swap, hit)
    xml = seed(order, t, prefix, hit)
    name = "ba" if swap else "ab"
    args = ["NuSMV", "-int"]
    script = completion(name)
    if not audit:
        (d / (name + ".xml")).write_bytes(xml)
        dump(d / (name + ".json"), run(args, d, name, script))
    call = read((d / (name + ".json")).read_bytes())
    require(
        call["cmd"] == args
        and call["code"] == 0
        and (d / (name + ".xml")).read_bytes() == xml,
        "call",
    )
    log = (d / (name + ".log")).read_bytes()
    complete_log(log.decode(), len(order) + 1)
    raw = (d / (name + "-full.xml")).read_bytes()
    pair = frames(raw, m, True)
    preserves(frames(xml, m, False), pair)
    xs, us = pair
    require(
        [int(u["actor"]) - 1 for u in us] == order and all(len(u) == 4 for u in us),
        "inputs",
    )
    require(xs[t]["pc_j1"] == xs[t]["pc_j2"] == "s1", "both pending")
    if prefix:
        require(
            xs[: t + 1] == prefix[0][: t + 1] and us[:t] == prefix[1][:t],
            "common history",
        )
        require(
            {k for k in us[t] if us[t][k] != prefix[1][t][k]} == {"actor"},
            "first difference",
        )
        require((xs[c] == prefix[0][c]) == (not late), "equality at save")
    require(
        xs[c - 1]["object_0"] == "FALSE"
        and xs[c]["pc_j0"] == "s2"
        and xs[c]["pc_j3"] == "waiting",
        "save",
    )
    require(
        all(x["object_0"] == x["object_0_untrusted"] == "TRUE" for x in xs[c:]),
        "persistence",
    )
    owner = "object_2" if swap else "object_1"
    other = "object_1" if swap else "object_2"
    require(
        all(x[owner] == "TRUE" and x[other] == "FALSE" for x in xs[t + 1 :]), "helper"
    )
    require(xs[c][owner] == str(late).upper(), "helper before save")
    require(
        all(x["object_receipt_0_pr_restored"] == "FALSE" for x in xs[:-1])
        and xs[-1]["object_receipt_0_pr_restored"] == str(hit).upper(),
        "receipt",
    )
    labels = []
    for x in xs:
        if x["object_0"] == "FALSE":
            label = "0"
        elif x["pc_j3"] == "waiting":
            label = (
                "2"
                if all(x[f"pc_j{j}"] in ("done", "failed") for j in range(3))
                else "1"
            )
        else:
            label = {"s0": "3", "done": "4", "skipped": "5"}[x["pc_j3"]]
        if not labels or labels[-1] != label:
            labels.append(label)
    word = "".join(labels)
    require(word == ("01234" if hit else "0125"), "words")
    return pair, {
        "steps": order,
        "word": word,
        "common_until": t,
        "save_index": c,
        "variables": len(xs[c]),
        "state": sha(encode(xs[c])),
        "prefix": sha(encode([xs[: c + 1], us[:c]])),
        "log": sha(log),
        "xml": sha(raw),
        "owner": owner,
        "receipt": hit,
    }


def one(src, d, k, r, ref, audit):
    y = files(r["args"], r["late"])
    with zipfile.ZipFile(src / (k + ".zip")) as z:
        require(all(z.read(n) == v for n, v in y.items()), "inputs")
        raw = z.read("pair.smv")
        m = read(z.read("pair.smv.map.json"))
    require(
        sha(raw) == ref["smv"]
        and [j["id"] for j in m["ir"]["jobs"]]
        == ["author0", "author1", "author2", "receive"]
        and [o["name"] for o in m["objects"]] == ["bundle", "report-a", "report-a"],
        "roles",
    )
    if not audit:
        d.mkdir()
        (d / "all.smv").write_bytes(raw)
    require((d / "all.smv").read_bytes() == raw, "identity")
    first, u = record_path(d, m, r, False, None, audit)
    _, v = record_path(d, m, r, True, first, audit)
    require(
        u["receipt"] != v["receipt"]
        and (u["prefix"] == v["prefix"]) == ref["observed"]["branch"],
        "branch",
    )
    return {"model": sha(raw), "ab": u, "ba": v}


def main(src, d, audit):
    table = design()
    data = read((V / "v234/results.json").read_bytes())
    local = read((src / "results.json").read_bytes())
    require(
        sha(Path(shutil.which("NuSMV")).read_bytes()) == local["meta"]["solver"],
        "use the checker that produced the input panel",
    )
    require(
        local["rows"].keys() == data["rows"].keys()
        and all(
            local["rows"][k][field] == item[field]
            for k, item in data["rows"].items()
            for field in ("smv", "probe", "values", "observed")
        ),
        "reference panel",
    )
    keys = [
        k
        for k in table
        if data["rows"][k.rsplit("-", 1)[0] + "-early"]["observed"]["branch"]
    ]
    require(len(keys) == 16, "selected pairs")
    if not audit:
        d.mkdir()
    with ThreadPoolExecutor(4) as pool:
        out = dict(
            zip(
                keys,
                pool.map(
                    lambda k: one(src, d / k, k, table[k], data["rows"][k], audit), keys
                ),
                strict=True,
            )
        )
    if not audit:
        dump(d / "results.json", out)
    require(read((d / "results.json").read_bytes()) == out, "replay")
    print(
        "models",
        len(out),
        "identical at save",
        sum(r["ab"]["state"] == r["ba"]["state"] for r in out.values()),
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), "--audit" in sys.argv)
