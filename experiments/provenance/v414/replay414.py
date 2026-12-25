"""SAT-complete and replay a fork in the same concrete single-generation prefix."""

import shutil
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / n) for n in ("v412", "v264")]
from traces264 import complete_log, completion, frames, preserves, run, xml
from verify412 import dump, group_data, need, read, sha, tools_pin

CASE = "after-0-rw-variable"
PREFIX = "delivery_object_0_"
DEFS = [
    "pr_artifact_boundary",
    "pr_object_restored",
    *[PREFIX + n for n in ("saved", "sent", "end", "gain", "plain", "missing")],
]
ROUTES = ("gain", "plain", "missing")


def actions(route):
    # publish=1, prepare=0, onfailure=2, onsuccess=3; the consumer not taken is skipped.
    good = route != "gain"
    schedule = [1, 1, 1, 0, 0, 2, 3, 3 if good else 2]
    return [
        {
            "actor": str(j + 1),
            "operation_success": str(
                not (t == 4 and not good or t == 7 and route == "missing")
            ).upper(),
            "cancel_job": "0",
            "choice_j2_s0": "1" if t == 7 else "0",
            "choice_j3_s0": "1" if t == 7 else "0",
            "shell_io_success_j1_s0_0": "TRUE",
        }
        for t, j in enumerate(schedule)
    ]


def single(d, m, label, cut, prefix, audit):
    seq = actions(label)
    seed = xml(seq, cut, prefix)
    p = d / (label + ".xml")
    if not audit:
        p.write_bytes(seed)
    need(p.read_bytes() == seed, "seed")
    script = completion(label).replace(
        b"quit -x", f"show_traces -p 4 -o {label}-defs.xml 2\nquit -x".encode()
    )
    invoke(d, ["NuSMV", "-int"], label, audit, script)
    log = (d / (label + ".log")).read_bytes()
    complete_log(log.decode(), len(seq) + 1)
    raw = (d / (label + "-full.xml")).read_bytes()
    xs, us = frames(raw, m, True)
    preserves(frames(seed, m, False), (xs, us))
    need(us == seq, "inputs")
    defs = []
    for state, n in zip(
        xs,
        ET.fromstring((d / (label + "-defs.xml")).read_bytes()).findall("node"),
        strict=True,
    ):
        obs = {v.attrib["variable"]: v.text for v in n.find("state")}
        need(all(obs.get(k, v) == v for k, v in state.items()), "state")
        defs.append({k: obs[k] for k in DEFS})
    return {
        "states": xs,
        "inputs": us,
        "observations": defs,
        "log": sha(log),
        "trace": sha(raw),
    }


def invoke(d, cmd, tag, audit, script=None):
    p = d / (tag + ".json")
    if not audit:
        dump(p, run(cmd, d, tag, script))
    call = read(p.read_bytes())
    need(call["cmd"] == cmd and call["code"] == 0, tag)


def baseline():
    return read((V / "v412/pilot.json").read_bytes())["rows"][CASE]


def verify(data):
    raw = baseline()
    need(
        data["model"] == raw["model"]
        and data["map"] == raw["map"]
        and data["tools"] == tools_pin(),
        "model",
    )
    need(
        raw["answers"]["no_delivery_object_0_saved_entry_three"] is True
        and raw["answers"]["no_delivery_object_0_sent_entry_three"] is False,
        "CTL evidence",
    )
    arms = data["arms"]
    need(set(arms) == set(ROUTES), "labels")
    for route in ROUTES:
        d = arms[route]
        xs, us, ds = d["states"], d["inputs"], d["observations"]
        need(
            len(xs) == len(ds) == 9
            and us == actions(route)
            and all(x.keys() == xs[0].keys() for x in xs),
            "length",
        )
        for i, (x, obs) in enumerate(zip(xs, ds, strict=True)):
            need(
                set(obs) == set(DEFS) and set(obs.values()) <= {"TRUE", "FALSE"},
                "labels",
            )
            need(
                x["object_0"] == str(i >= 3).upper()
                and obs[PREFIX + "saved"] == str(3 <= i <= 5).upper()
                and obs[PREFIX + "sent"] == str(i == 5).upper(),
                "checkpoint",
            )
            need(obs[PREFIX + "end"] == str(i == 8).upper(), "end")
            for label in ROUTES:
                need(
                    obs[PREFIX + label] == str(label == route and i == 8).upper(),
                    "outcome",
                )
        need(
            ds[-1]["pr_artifact_boundary"] == str(route == "gain").upper()
            and ds[-1]["pr_object_restored"] == str(route != "missing").upper(),
            "restored",
        )
        need(xs[5]["pc_j0"] == ("failed" if route == "gain" else "done"), "prepare")
        need(
            xs[-1]["pc_j2"] == ("done" if route == "gain" else "skipped")
            and xs[-1]["pc_j3"]
            == {"gain": "skipped", "plain": "done", "missing": "failed"}[route],
            "receiver",
        )
    for a, b, pos in [
        ("gain", "plain", 4),
        ("gain", "missing", 4),
        ("plain", "missing", 7),
    ]:
        x, y = arms[a], arms[b]
        need(
            x["states"][: pos + 1] == y["states"][: pos + 1]
            and x["states"][pos + 1] != y["states"][pos + 1],
            "common history",
        )
        need(
            x["inputs"][:pos] == y["inputs"][:pos]
            and {k for k, v in x["inputs"][pos].items() if y["inputs"][pos][k] != v}
            == {"operation_success"},
            "change",
        )
    print(
        len(arms["gain"]["states"][0]),
        "state values",
        len(actions("gain")[0]),
        "inputs",
        flush=True,
    )


def main(root, b, audit):
    def tools():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    need(tools() == tools_pin(), "versions")
    y = group_data("pilot")[CASE][0]
    if not audit:
        root.mkdir()
        for n, v in y.items():
            (root / n).write_bytes(v)
    need(all((root / n).read_bytes() == v for n, v in y.items()), "input")
    invoke(
        root,
        [
            str(b),
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--classify-receipts",
            "--output",
            "all.smv",
        ],
        "build",
        audit,
    )
    meta = (root / "all.smv.map.json").read_bytes()
    m = read(meta)
    need(
        [j["id"] for j in m["ir"]["jobs"]]
        == ["prepare", "publish", "onfailure", "onsuccess"],
        "jobs",
    )
    out = {
        "tools": tools(),
        "model": sha((root / "all.smv").read_bytes()),
        "map": sha(meta),
        "arms": {},
    }
    need(
        out["model"] == baseline()["model"] and out["map"] == baseline()["map"],
        "same pair",
    )
    arms = out["arms"]
    arms["gain"] = single(root, m, "gain", 4, None, audit)
    arms["plain"] = single(root, m, "plain", 4, arms["gain"]["states"], audit)
    arms["missing"] = single(root, m, "missing", 7, arms["plain"]["states"], audit)
    verify(out)
    if not audit:
        dump(root / "results.json", out)
    need(read((root / "results.json").read_bytes()) == out, "receipt")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main(Path(sys.argv[1]), Path(sys.argv[2]).resolve(), "--audit" in sys.argv)
    else:
        verify(read((D / "results.json").read_bytes()))
