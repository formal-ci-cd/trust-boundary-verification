"""A shared concrete sender history and four branches varying only receiver outcomes."""

import gzip
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import repeat
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / n) for n in ("v435", "v264", "v353")]
from audit435 import decode, read_panel, require, sha
from public353 import SOLVER
from traces264 import complete_log, completion, dump, frames, preserves, read, run, xml

BRANCHES = ("11", "10", "01", "00")


def samples(stage):
    require(stage in ("pilot", "rest"), "stage")
    panel, observed = read_panel()
    reps = set()
    selected = {}
    for k in sorted(observed):
        y, _, pilot = panel[k]
        a = decode(k, y, observed[k])
        for i in range(3):
            if not a.get(f"no_delivery_object_{i}_sent_entry_both_received"):
                continue
            key = (k.split("-")[0], k.split("-")[2], i)
            if (key not in reps) == (stage == "pilot"):
                selected[k + "-" + str(i)] = (
                    k,
                    i,
                    "pilot" if pilot else "rest",
                    observed[k],
                )
            reps.add(key)
    return selected


def targets(m, i):
    roles = {
        j["permissions"]["contents"]: a
        for a, j in enumerate(m["ir"]["jobs"])
        if j["run"] == 1
    }
    reader, writer = roles["read"], roles["write"]
    require({reader, writer} == {1, 2}, "roles")
    grid = {}
    for j in (reader, writer):
        [rc] = [
            v
            for v in m["object_receipts"]
            if v["job"] == j and v["object"] == f"object_{i}"
        ]
        grid[j] = rc["received"] + "_pr_restored"
    return reader, writer, grid


def execute(path, m, k, i):
    readjob, writejob, hist = targets(m, i)
    # Idle is permitted. The prefix may absorb a variable number of split-delete transitions.
    cut = 2 + len(m["ir"]["jobs"][0]["steps"]) + 3
    actors = [str(j + 1) for j in (readjob, writejob, readjob, writejob)]
    key = "delivery_object_" + str(i) + "_"
    timeline = None
    records = {}
    for code in BRANCHES:
        if timeline is None:
            us = [{} for _ in range(cut)] + [
                {"actor": a, "operation_success": "TRUE"} for a in actors
            ]
            req = ET.fromstring(xml(us, 0, None))

            def force(index, n, v, req=req):
                node = req.findall("node")[index].find("state")
                ET.SubElement(node, "value", variable=n).text = v

            force(cut, "send_write_tokens", "FALSE")
            force(cut, f"object_{i}", "TRUE")
            for j in (readjob, writejob):
                force(cut, f"pc_j{j}", "waiting")
                force(cut + 2, f"pc_j{j}", "s0")
                force(cut + 4, hist[j], "TRUE")
            seed = ET.tostring(req, encoding="utf-8", xml_declaration=True)
        else:
            us = [u.copy() for u in timeline[1]]
            for t, bit in enumerate(code):
                us[cut + 2 + t]["operation_success"] = "TRUE" if bit == "1" else "FALSE"
            seed = xml(us, cut + 2, timeline[0])
        (path / (code + ".xml")).write_bytes(seed)
        cmd = completion(code).replace(
            b"quit -x", f"show_traces -p 4 -o {code}-defs.xml 2\nquit -x".encode()
        )
        runlog = run(["NuSMV", "-int"], path, code, cmd)
        txt = (path / (code + ".log")).read_bytes()
        require(runlog["code"] == 0, (k, i, code, txt[-260:]))
        try:
            complete_log(txt.decode(), cut + 5)
        except ValueError as exc:
            raise ValueError((k, i, code, txt[-280:])) from exc
        trace = (path / (code + "-full.xml")).read_bytes()
        xs, actual = frames(trace, m, True)
        preserves(frames(seed, m, False), (xs, actual))
        if timeline is None:
            timeline = (xs, actual)
        else:
            require(
                xs[: cut + 3] == timeline[0][: cut + 3] and us == actual,
                "shared prefix",
            )
        require(
            [u["actor"] for u in actual[-4:]] == actors
            and all(x[f"object_{i}"] == "TRUE" for x in xs[cut:]),
            "source",
        )
        defs = []
        for x, node in zip(
            xs,
            ET.fromstring((path / (code + "-defs.xml")).read_bytes()).findall("node"),
            strict=True,
        ):
            data = {el.attrib["variable"]: el.text for el in node.find("state")}
            require(all(data.get(n, v) == v for n, v in x.items()), "trace identity")
            defs.append(
                {
                    n: data[key + n] == "TRUE"
                    for n in ("sent", "end", "gain", "plain", "missing")
                }
            )
        first = next(t for t, s in enumerate(defs) if s["sent"])
        require(
            0 < first <= cut and defs[cut]["sent"] and defs[-1]["end"],
            "sender completion",
        )
        got = "".join(
            "1" if xs[-1][hist[j]] == "TRUE" else "0" for j in (readjob, writejob)
        )
        require(
            got == code and all(xs[cut + 2][hist[j]] == "FALSE" for j in hist),
            "deliveries",
        )
        outcome = [n for n in ("gain", "plain", "missing") if defs[-1][n]]
        require(
            outcome
            == [{"00": "missing", "10": "plain", "01": "gain", "11": "gain"}[code]],
            "end",
        )
        records[code] = [first, cut, got, outcome[0], sha(trace), sha(txt)]
    require(len({r[0] for r in records.values()}) == 1, "entry")
    return records


def one(root, previous, item):
    label, (k, i, stage, ref) = item
    src = previous / stage / k
    smv = (src / "pair.smv").read_bytes()
    meta = (src / "pair.smv.map.json").read_bytes()
    require(sha(smv) == ref["model"] and sha(meta) == ref["map"], k)

    def act(d):
        (d / "all.smv").write_bytes(smv)
        return execute(d, read(meta), k, i)

    if k == "NN-010-AF-wr-0":
        d = root / label
        d.mkdir()
        records = act(d)
    else:
        with TemporaryDirectory(dir=root) as d:
            records = act(Path(d))
    return label, records


def verify(stage, result):
    require(result.keys() == samples(stage).keys(), "inventory")
    for k, arms in result.items():
        require(
            set(arms) == set(BRANCHES)
            and len({tuple(t[:2]) for t in arms.values()}) == 1,
            k,
        )
        for code, (first, cut, got, ending, trace, log) in arms.items():
            require(
                got == code
                and 0 < first <= cut
                and ending
                == {"00": "missing", "10": "plain", "01": "gain", "11": "gain"}[code]
                and all(len(bytes.fromhex(t)) == 32 for t in (trace, log)),
                k,
            )
    print(stage, len(result), len(result) * 4, flush=True)


def main(root, previous, stage):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    require(sha(Path(shutil.which("NuSMV")).read_bytes()) == SOLVER, "solver")
    if stage == "rest":
        verify("pilot", read((root / "pilot/results.json").read_bytes()))
    d = root / stage
    d.mkdir()
    with ProcessPoolExecutor(10) as pool:
        results = dict(
            pool.map(one, repeat(d), repeat(previous), samples(stage).items())
        )
    verify(stage, results)
    dump(d / "results.json", results)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
    else:
        result = {}
        for g in ("pilot", "rest"):
            r = read(gzip.decompress((D / (g + ".json.gz")).read_bytes()))
            verify(g, r)
            result.update(r)
        require(len(result) == 456, "total")
        print(Counter(k.split("-")[2] for k in result))
