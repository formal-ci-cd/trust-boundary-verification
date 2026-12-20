"""Resolve only with positive replay or an explicit negative proof; preserve all first attempts."""

from pathlib import Path
from xml.etree import ElementTree as ET
import sys
from long115 import read, digest, require, emit, check_solver
from receipt77 import solve


def check(d, audit):
    check_solver()
    src = d / "grid"
    require(
        digest(src / "rows.json")
        == "7212aacc6a2a0d3f04e8764cb329dca43f0578f07055127a6c301a50521c2012",
        "base",
    )
    base = read(src / "rows.json")
    cases = read(src / "cases.json")
    replay = read(d / "replay/rows.json")
    require(
        replay.keys() == {k for k, r in base.items() if r["status"] == "timeout"}
        and len(replay) == 4,
        "sample",
    )
    methods = {}
    for k, r in replay.items():
        xml = d / "replay" / k / "trace.xml"
        model = src / k / "pair.smv"
        require(
            digest(model) == base[k]["model"]
            and digest(xml) == r["xml"]
            and r["valid"]
            and r["answer"] == "reach"
            and r["pr"],
            "evidence",
        )
        index = 0
        saved = None
        placed = None
        for _, node in ET.iterparse(xml):
            if node.tag != "node":
                continue
            v = {t.get("variable"): t.text for t in node.find("state")}
            if saved is None and v["pr_member_available"] == "TRUE":
                saved = index
            if placed is None and v["pr_placement"] == "TRUE":
                placed = index
            index += 1
            node.clear()
        require(
            0 < saved < placed == index - 1 == r["depth"]
            and v["pr_placement_context"] == "TRUE",
            "earlier member",
        )
        methods[k] = dict(saved=saved, placed=placed, xml=r["xml"], proof="replay")
        if not r["write"]:
            # This witness alone cannot show that no other path grants the right.
            q = dict(initial="TRUE", write="pr_placement_contents_write")
            answer = solve(d / ("write-" + k), model, q, "sat", 120, audit)
            require(
                answer["answer"] == dict(initial="reach", write="unreachable"),
                "write proof",
            )
            methods[k].update(proof="replay+sat", sat_log=answer["log"])
        require(
            cases[k]["prior"]
            == ["reach"] * 3 + ["reach" if r["write"] else "unreachable"],
            "original",
        )
    require(all(v["match"] for k, v in base.items() if k not in replay), "completed")
    emit(
        d / "certificates.json",
        dict(
            base=digest(src / "rows.json"),
            replay=digest(d / "replay/rows.json"),
            evidence=methods,
        ),
    )
    print([(k, v["saved"], v["placed"], v["proof"]) for k, v in methods.items()])


if __name__ == "__main__":
    check(Path(sys.argv[1]), sys.argv[2:] == ["--audit"])
