"""Complete two concrete executions through an identical, fully assigned state."""

import re
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v189"))
from scaling189 import need


def frames(blob, meta, complete):
    root = ET.fromstring(blob)
    need(
        root.tag == "counter-example" and not root.findtext("loops", "").strip(),
        "format",
    )
    domains = meta["variables"]
    nodes = root.findall("node")
    need(len(nodes) >= 2, "empty trace")
    states = []
    actions = []
    for i, node in enumerate(nodes):
        for tag, sequence in [("state", states), ("input", actions)]:
            groups = node.findall(tag)
            if tag == "input" and i == len(nodes) - 1:
                need(not groups, "extra input")
                continue
            [section] = groups
            need(int(section.attrib["id"]) == i + 1 + (tag == "input"), "position")
            entries = section.findall("value")
            vals = {x.attrib["variable"]: x.text for x in entries}
            need(len(vals) == len(entries), "duplicate")
            allowed = {
                n
                for n, v in domains.items()
                if (v["kind"] == "IVAR") == (tag == "input")
            }
            need(vals.keys() <= allowed, "unknown symbol")
            if complete:
                for n in allowed - vals.keys():
                    only = re.fullmatch(r"\{(\w+)\}", domains[n]["domain"])
                    need(only is not None, "missing " + n)
                    vals[n] = only[1]
                need(vals.keys() == allowed, "coverage")
            sequence.append(vals)
    return states, actions


def preserves(partial, full):
    for x, y in zip(partial, full, strict=True):
        for small, large in zip(x, y, strict=True):
            need(all(large[k] == v for k, v in small.items()), "projection")


def split_point(states):
    return next(
        i
        for i, s in enumerate(states)
        if s["pc_j0"] == "s2"
        and s["pc_j1"] == "waiting"
        and s["object_0"] == s["object_0_untrusted"] == "TRUE"
        and s["object_1"] == "FALSE"
    )


def receipt(st, ac, m):
    [r] = [
        v
        for v in m["object_receipts"]
        if st[-1][m["run_pair"]["object_restorations"][v["received"]]] == "TRUE"
    ]
    history = m["run_pair"]["object_restorations"][r["received"]]
    oid = r["object"]
    [obj] = [o for o in m["objects"] if o["id"] == oid]
    need(
        obj["job"] == 0
        and r["job"] == 1
        and all(
            s["event_r0"] == "v70756c6c5f72657175657374"
            and s["fork_r0"] == "TRUE"
            and s["event_r1"] == "v776f726b666c6f775f72756e"
            for s in st
        ),
        "pair",
    )
    save = next(i for i, s in enumerate(st) if s[oid] == "TRUE")
    get = next(i for i, s in enumerate(st) if s[history] == "TRUE")
    need(
        0 < save < get
        and all(
            s[oid] == "TRUE" and s[oid + "_untrusted"] == "TRUE" for s in st[save:get]
        ),
        "live generation",
    )
    need(
        st[get - 1][r["received"]] == "FALSE"
        and st[get][r["received"]] == st[get][r["untrusted"]] == "TRUE",
        "receipt",
    )
    for i, j, k in [(save, 0, obj["step"]), (get, 1, r["step"])]:
        need(
            st[i - 1][f"pc_j{j}"] == f"s{k}"
            and ac[i - 1]["actor"] == str(j + 1)
            and st[i][f"outcome_j{j}_s{k}"] == "v73756363657373",
            "site",
        )
    return {"object": oid, "save": save + 1, "get": get + 1, "history": history}


def target(seed, m, *, same_actors=False):
    st, ac = frames(seed, m, True)
    at = split_point(st)
    got = receipt(st, ac, m)
    [other] = [
        x for x in m["run_pair"]["object_restorations"].values() if x != got["history"]
    ]
    total = 1 + sum(1 + len(j["steps"]) for j in m["ir"]["jobs"])
    need(at + 1 < total and len(st) == total, "unexpected seed length")
    root = ET.fromstring(seed)
    for i, node in enumerate(root.findall("node")):
        if i < at:
            continue
        if i > at:
            section = node.find("state")
            section[:] = []
            ET.SubElement(section, "value", variable="fork_r0").text = "TRUE"
            if i == total - 1:
                ET.SubElement(section, "value", variable=other).text = "TRUE"
        inp = node.find("input")
        if inp is not None:
            inp[:] = []
            ET.SubElement(inp, "value", variable="cancel_job").text = "0"
            if same_actors:
                ET.SubElement(inp, "value", variable="actor").text = ac[i]["actor"]
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def check(a, b, m):
    x, u = frames(a, m, True)
    y, v = frames(b, m, True)
    t = split_point(x)
    need(
        t == split_point(y) and x[: t + 1] == y[: t + 1] and u[:t] == v[:t],
        "different prefix",
    )
    hits = [receipt(x, u, m), receipt(y, v, m)]
    need({r["object"] for r in hits} == {"object_0", "object_1"}, "wrong target")
    need(all(s[-1]["pc_j1"] == "done" for s in (x, y)), "not done")
    return {
        "checkpoint": t + 1,
        "width": len(x[t]),
        "length": len(x),
        "receipts": hits,
        "first_difference": next(
            i + 1 for i, (s, r) in enumerate(zip(x, y, strict=True)) if s != r
        ),
    }
