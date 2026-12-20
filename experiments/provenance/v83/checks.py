"""Check replay sensitivity on copies only. Never alter stored witnesses."""

import sys
from pathlib import Path
from collections import Counter
from replay import (
    ET,
    execute,
    certify,
    digest,
    read,
    validate,
    require,
    emit,
    DESIGN,
    MODELS,
    inspect,
)


def main(b, d, s, audit):
    validate(b)
    require(
        digest(s / "models.json") == MODELS and digest(s / "design.json") == DESIGN,
        "snapshot",
    )
    inputs = read(s / "models.json")
    cases = read(s / "design.json")
    healthy = read(d / "grid-choice-1/rows.json")
    blocked = read(d / "grid-choice-0/rows.json")
    trials = read(d / "grid/rows.json")
    require(
        trials.keys() == cases.keys()
        and healthy.keys()
        == blocked.keys()
        == {k for k in cases if k.endswith("artifact-1")},
        "groups",
    )
    counts = {}
    merged = Counter()
    artifacts = Counter()
    for phase, rows in [
        ("grid", trials),
        ("grid-choice-0", blocked),
        ("grid-choice-1", healthy),
    ]:
        counts[phase] = dict(
            answers=Counter(record["status"] for record in rows.values()),
            max_simulation_ms=max(
                record["simulation"]["elapsed_ms"] for record in rows.values()
            ),
            max_replay_ms=max(
                record["replay"]["elapsed_ms"] for record in rows.values()
            ),
            max_rss_bytes=max(
                max(record[x]["rss_bytes"] for x in ["simulation", "replay"])
                for record in rows.values()
            ),
            table=digest(d / phase / "rows.json"),
        )
        for k, v in rows.items():
            require(
                inputs[k]["model"] == v["model"]
                and v["xml"] == digest(d / phase / k / "trace.xml")
                and v["depth"] == cases[k]["n"] + 5,
                "record",
            )
    for k, row in trials.items():
        if k in healthy:
            require(
                healthy[k]["status"] == "witness"
                and blocked[k]["status"] == "not-observed",
                "control",
            )
            artifacts[row["status"]] += 1
        hit = row["status"] == "witness" or (
            k in healthy and healthy[k]["status"] == "witness"
        )
        require(hit == (cases[k]["expected"] == "reach"), "positive coverage")
        merged["replayed_witness" if hit else "control_trace_only"] += 1
    sensitivity = {}
    for k in (
        "000-before_save-artifact-1",
        "004-before_receive-artifact-1",
        "004-before_save-cache-main-1",
    ):
        phase = "grid-choice-1" if k in healthy else "grid"
        src = d / phase / k
        model = s / "models" / k / "pair.smv"
        m = read(model.with_suffix(".smv.map.json"))
        n0, n1 = [len(j["steps"]) for j in m["ir"]["jobs"]]
        n0 += 1
        xml = src / "trace.xml"
        for which in ("initial", "final", "omitted"):
            dest = d / "sensitivity" / k / which
            tree = ET.parse(xml)
            nodes = tree.findall("node")
            if which == "initial":
                node = nodes[0].find("state/value[@variable='object_0']")
                require(node.text == "FALSE", "initial false")
                node.text = "TRUE"
            if which == "final":
                node = nodes[-1].find("state/value[@variable='run_pair_placed_0']")
                require(node.text == "TRUE", "final true")
                node.text = "FALSE"
            if which == "omitted":
                root = nodes[-1].find("state")
                root.remove(root.find("value[@variable='run_pair_placed_0']"))
            altered = dest / "trace.xml"
            if not audit:
                dest.mkdir(parents=True)
                tree.write(altered, encoding="utf-8", xml_declaration=True)
            require(
                ET.tostring(ET.parse(altered).getroot()) == ET.tostring(tree.getroot()),
                "same edit",
            )
            try:
                inspect(altered, model, m, n0, n1)
            except ValueError as e:
                reason = str(e)
            else:
                raise ValueError("observer accepted edit")
            cmd = (src / "execute.cmd").read_text()
            log, rep = execute(dest, "execute", cmd, 90, audit)
            require(
                not rep["timeout"] and not certify.accepts(log, rep, n0 + n1),
                "edit accepted",
            )
            sensitivity[k + "/" + which] = dict(
                observer=reason, log=rep["log"], exit=rep["exit"], xml=digest(altered)
            )
    emit(
        d / "summary.json",
        dict(
            counts=counts,
            baseline_artifacts=artifacts,
            combined=merged,
            sensitivity=sensitivity,
        ),
    )
    print(dict(merged), dict(artifacts), len(sensitivity))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:4]), sys.argv[4:] == ["--audit"])
