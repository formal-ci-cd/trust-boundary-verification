"""Check XML against the archived model and require exact replay logs before counting."""

import re
from xml.etree import ElementTree

import certify
from cohort import digest, read, require


def final_state(path, base, depth):
    domains = {"state": set(), "input": set()}
    section = None
    for line in base.read_text().splitlines():
        if not line.startswith(" "):
            section = {"IVAR": "input", "VAR": "state", "FROZENVAR": "state"}.get(line)
        elif section and line.strip():
            key, raw = line.strip()[:-1].split(" : ", 1)
            if not re.fullmatch(r"\{\w+\}|(\d+)\.\.\1", raw):
                domains[section].add(key)
    n = 0
    state = None
    for _, node in ElementTree.iterparse(path):
        if node.tag != "node":
            continue
        n += 1
        require(
            [x.tag for x in node] == (["state", "input"] if n <= depth else ["state"]),
            "XML frames",
        )
        for block in node:
            require(int(block.get("id")) == n + (block.tag == "input"), "XML order")
            values = {x.get("variable"): x.text for x in block}
            require(
                len(values) == len(block) and values.keys() == domains[block.tag],
                "XML incomplete",
            )
            if block.tag == "state":
                state = values
        node.clear()
    require(n == depth + 1, "XML length")
    return state


def evidence(d, base, key, m, case, terms):
    r = read(d / "record.json")
    h = digest(base)
    require(r["key"] == key and h == r["model"], key)
    accepted = set()
    for trial in r["trials"]:
        if not trial.get("replay", {}).get("accepted"):
            continue
        q = d / str(trial["rank"]) / trial["goal"]
        require(
            read(q / "attempt.json") == trial and digest(q / "model.smv") == h,
            "wrong model",
        )
        info = trial["replay"]
        require(
            read(q / "replay.json") == info
            and h == info["model"]
            and trial["depth"] == info["steps"],
            "wrong replay",
        )
        for name, field in (
            ("trace.xml", "xml"),
            ("replay.in", "commands"),
            ("replay.log", "log"),
        ):
            require(digest(q / name) == info[field], "replay hash")
        require(
            (q / "replay.in").read_text()
            in {
                certify.stop(
                    "read_model -i model.smv\ngo_bmc\necho BEGIN\nread_trace trace.xml\nexecute_traces -v -e sat\necho COMPLETE\nquit\n",
                    fast,
                )
                for fast in (True, False)
            },
            "replay commands",
        )
        require(
            certify.accepts(
                (q / "replay.log").read_text(errors="replace"), info, trial["depth"]
            ),
            "replay rejected",
        )
        final = final_state(q / "trace.xml", base, trial["depth"])
        labels = certify.evaluate(m, case, terms, final)
        require(labels == trial["hits"] and trial["goal"] in labels, "probe drift")
        accepted.update(labels)
    require(sorted(accepted) == r["accepted"], "replay count")
    return dict.fromkeys(accepted, "reach")
