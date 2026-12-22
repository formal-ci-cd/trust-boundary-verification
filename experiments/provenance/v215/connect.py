"""Link concrete full states to the exact labels and rule out finite dead ends."""

import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from xml.etree import ElementTree as ET

from late import evaluate, jobs, named, prompt, read, record, require, sha
from proof214 import complete_log, completion, frames


def labels(m):
    target, a, b, j, obj, r = jobs(m)
    flag = m["run_pair"]["object_restorations"][r["received"]]
    saved = m["run_pair"]["artifact_queries"]["saves"][obj]
    done = " & ".join(
        f"(pc_j{i} in {{done,skipped,failed,cancelled}})"
        for i in range(len(m["ir"]["jobs"]))
    )
    return {
        saved: f"fork_r0 & {obj} & {obj}_untrusted",
        "pr_object_restored": flag,
        "pr_object_restored_contents_write": flag,
        "aux_ready": f"{saved} & pc_j{target} = done & pc_j{a} = s1 & pc_j{b} = s1 & pc_j{j} = waiting",
        "aux_later": f"{saved} & pc_j{target} = done & ((pc_j{a} = done & pc_j{b} = s1) | (pc_j{b} = done & pc_j{a} = s1)) & pc_j{j} = waiting",
        "aux_yes": f"({done}) & {flag}",
        "aux_no": f"({done}) & !{flag}",
    }


def obligations(source, m):
    require(
        not re.search(r"(?m)^\s*(?:FAIRNESS|JUSTICE|COMPASSION|INVAR|ISA)\b", source),
        "fairness",
    )
    require("link215" not in source, "fresh")
    tests = labels(m)
    eq = " & ".join(f"({key} <-> ({expr}))" for key, expr in tests.items())
    return source + "DEFINE\n  link215 := (" + eq + ");\n"


def stutter(blob, m):
    xs, _ = frames(blob, m, True)
    original = ET.fromstring(blob).findall("node")
    root = ET.Element(
        "counter-example", type="0", id="1", desc="Actual terminal self loop"
    )
    for i, x in enumerate(xs + [xs[-1]], 1):
        row = ET.SubElement(root, "node")
        state = ET.SubElement(row, "state", id=str(i))
        for k, v in sorted(x.items()):
            ET.SubElement(state, "value", variable=k).text = v
        if i > len(xs):
            break
        u = ET.SubElement(row, "input", id=str(i + 1))
        if i == len(xs):
            for k, value in [("actor", "0"), ("cancel_job", "0")]:
                ET.SubElement(u, "value", variable=k).text = value
        else:
            for tag in original[i - 1].findall("input/value"):
                ET.SubElement(
                    u, "value", variable=tag.attrib["variable"]
                ).text = tag.text
    ET.SubElement(root, "loops").text = " "
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def one(src, d, key, r, audit):
    folder = src / key
    wd = d / key
    if not audit:
        wd.mkdir()
    m = read(folder / "pair.smv.map.json")
    text = (folder / "queries.smv").read_text()
    require(sha(text.encode()) == r["queries"], "binding")
    model = obligations(text, m)

    def artifact(name, blob):
        p = wd / name
        if not audit:
            p.write_bytes(blob)
        require(p.read_bytes() == blob, "file")

    artifact("queries.smv", model.encode())

    def launch(name, cmd):
        artifact(name + ".cmd", cmd)
        rc = wd / (name + ".json")
        log = wd / (name + ".log")
        if not audit:
            record(
                rc,
                named.run_process(
                    ["NuSMV", "-int"], wd, log, wd / (name + ".cmd"), 180
                ),
                False,
            )
        call = read(rc)
        require(
            sha(log.read_bytes()) == call["log"]
            and not call["timeout"]
            and call["exit"] == 0,
            "replay",
        )
        return log.read_text()

    answer = {"queries": r["queries"]}
    try:
        [answer["valid"]] = evaluate(launch("labels", prompt(["link215"])), ["link215"])
        for tag in ["skip", "hit"]:
            if tag not in r:
                continue
            blob = (folder / (tag + "-full.xml")).read_bytes()
            xs, us = frames(blob, m, True)
            artifact(tag + ".xml", stutter(blob, m))
            body = launch(tag, completion(tag).replace(b"all.smv", b"queries.smv"))
            complete_log(body, len(xs) + 1)
            closed = ET.fromstring((wd / (tag + "-full.xml")).read_bytes())
            [marker] = closed.findall("loops")
            require(marker.text.strip() == str(len(xs)), "loop index")
            marker.text = " "
            x, u = frames(ET.tostring(closed), m, True)
            require(
                x == xs + [xs[-1]]
                and u[:-1] == us
                and u[-1]["actor"] == u[-1]["cancel_job"] == "0",
                "loop",
            )
            answer[tag] = len(xs)
    except (OSError, ValueError, KeyError, ET.ParseError) as e:
        answer["unknown"] = repr(e)
    return answer


def main(base, d, audit, pilot):
    rows = read(base / "results.json")
    if pilot:
        rows = {k: r for k, r in rows.items() if k.startswith("03-")}
    if not audit:
        d.mkdir()
    with ThreadPoolExecutor(4) as pool:
        report = dict(
            zip(
                rows,
                pool.map(lambda kv: one(base, d, *kv, audit), rows.items()),
                strict=True,
            )
        )
    record(d / "summary.json", report, audit)
    print(
        len(report),
        [
            (k, r.get("unknown", r.get("valid")))
            for k, r in report.items()
            if "unknown" in r or r["valid"] != "proved"
        ][:4],
    )


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
    )
