"""Check named CTL subsets and the same-generation evidence in each receipt witness."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v396"))
from layout396 import FIRST, SOLVER, cases, digest, dump, encode, read, require, run

BIN = "1818d8d5b0a4aad553493091694ea4e9083ec869fdd4522fa58b386d52d513c4"
NAMES = [
    "no_pr_object_restored",
    "no_pr_artifact_boundary",
    "no_boundary_outcome_saved_entry_branch",
]
SUCCESS = "v73756363657373"


def receipt(m, states, privileged, name="report"):
    start, end = states[0]["values"], states[-1]["values"]
    [rc] = [
        v for v in m["object_receipts"] if end[v["received"] + "_pr_restored"] == "TRUE"
    ]
    obj = rc["object"]
    [src] = [o for o in m["objects"] if o["id"] == obj]
    who = rc["job"]
    a = src["job"]
    j = m["ir"]["jobs"]
    permission = j[who]["permissions"]["contents"]
    require(
        j[who]["run"] == 1
        and j[a]["run"] == 0
        and src["name"] == name
        and not src["cache"]
        and (not privileged or permission == "write"),
        "binding",
    )
    target = rc["received"]

    def rise(key):
        require(start[key] == "FALSE" and end[key] == "TRUE", key)
        [pos] = [
            i
            for i in range(1, len(states))
            if states[i]["values"][key] != states[i - 1]["values"][key]
        ]
        return pos

    save = rise(obj)
    take = rise(target)
    require(
        save < take
        and rise(target + "_pr_restored") == take
        and rise(rc["untrusted"]) == take,
        "lifetime",
    )

    def step(pos, job, index):
        key = f"outcome_j{job}_s{index}"
        require(
            states[pos - 1]["values"][key] == "v70656e64696e67"
            and states[pos]["values"][key] == SUCCESS,
            "step",
        )

    step(save, a, src["step"])
    step(take, who, rc["step"])
    require(
        all(t["values"][obj + "_untrusted"] == "TRUE" for t in states[save : take + 1]),
        "origin",
    )
    file = f"file_j{who}_v" + rc["destination"].encode().hex()
    require(
        all(rise(file + s) == take for s in ("", "_untrusted", "_shared")), "placement"
    )
    return [obj, a, src["step"], who, permission, save, take]


def one(b, d, k, case, prior, idx, audit):
    y, r, raw, meta = case
    if not audit:
        d.mkdir()
        for n, v in y.items():
            (d / n).write_bytes(v)

    def call(args, tag):
        cmd = [str(b), *args]
        p = d / (tag + ".json")
        if not audit:
            dump(p, run(cmd, d, tag))
        obs = read(p.read_bytes())
        require(obs["cmd"] == cmd and obs["code"] == 0, (k, tag, obs))

    call(
        [
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--output",
            "pair.smv",
        ],
        "build",
    )

    def check_model():
        require(
            all((d / n).read_bytes() == v for n, v in y.items())
            and digest((d / "pair.smv").read_bytes()) == raw
            and digest((d / "pair.smv.map.json").read_bytes()) == meta,
            "sources",
        )

    check_model()
    m = read((d / "pair.smv.map.json").read_bytes())
    focus = {n: m["properties"][n] for n in NAMES}
    require(
        len(set(focus.values())) == 3
        and [v["code"] for v in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "scope",
    )
    row = {
        "times": {},
        "logs": {},
        "proof": {},
        "first": "all" if idx % 2 == 0 else "some",
    }
    for tag in ["all", "some"] if idx % 2 == 0 else ["some", "all"]:
        log = tag + ".out"
        flags = [] if tag == "all" else [t for n in NAMES for t in ("--property", n)]
        call(
            [
                "verify",
                "pair.smv",
                "--job-order",
                "--monolithic",
                "--timeout",
                "300",
                "--log",
                log,
                *flags,
            ],
            tag,
        )
        txt = (d / log).read_bytes()
        data = read((d / (tag + ".log")).read_bytes())
        require(
            data["status"] == "completed-with-unknown-coverage"
            and data["initial_states_nonempty"] is True
            and data["ctl_initial_states_nonempty"] is True
            and b"No deadlock state exists" in txt
            and b" -mono -ctt " in txt,
            "admission",
        )
        props = data["properties"]
        result = {v["expression"]: v["value"] for v in props}
        require(len(props) == len(result), "expression collision")
        if tag == "all":
            require(
                digest(encode(props)) == prior["answers"]
                and "selected_properties" not in data
                and "completions" in data,
                "full answers",
            )
            row["all"] = digest(encode(props))
        else:
            require(
                data["selected_properties"] == focus
                and set(result) == set(focus.values())
                and "completions" not in data,
                "selection",
            )
        observed = [result[focus[n]] for n in NAMES]
        require(
            all(
                x is (not r["expected"][n])
                for x, n in zip(observed, NAMES, strict=True)
            ),
            "prediction",
        )
        row["times"][tag] = data["seconds"]
        row["logs"][tag] = digest(txt)
        row["proof"][tag] = []
        for i, n in enumerate(NAMES):
            ws = [w for w in data["witnesses"] if w["property"] == focus[n]]
            require(len(ws) == int(not observed[i]), "witness")
            if i < 2 and ws:
                row["proof"][tag].append(receipt(m, ws[0]["states"], i == 1))
        require(row.setdefault("values", observed) == observed, "agreement")
        check_model()
    return row


def setup(group):
    part = cases()
    ids = sorted(FIRST if group == "pilot" else set(part) - FIRST)
    prior = read((D.parent / "v396" / (group + ".json")).read_bytes())["rows"]
    require(group in ("pilot", "rest") and ids == sorted(prior), "keys")
    return part, ids, prior


def check(group, out):
    part, ids, prior = setup(group)
    require(out["tools"] == [BIN, SOLVER] and sorted(out["rows"]) == ids, "inventory")
    for i, k in enumerate(ids):
        r = out["rows"][k]
        expected = [not part[k][1]["expected"][n] for n in NAMES]
        require(
            encode(r["values"]) == encode(expected)
            and r["first"] == ("all" if i % 2 == 0 else "some")
            and prior[k]["answers"] == r["all"],
            "answers",
        )
        for tag in ("all", "some"):
            require(
                len(bytes.fromhex(r["logs"][tag])) == 32
                and r["times"][tag] > 0
                and len(r["proof"][tag]) == expected[:2].count(False),
                "witness count",
            )
            for t, (obj, a, step, who, perm, save, take) in enumerate(r["proof"][tag]):
                require(
                    obj.startswith("object_")
                    and a != who
                    and step > 0
                    and 0 < save < take
                    and (not t or perm == "write"),
                    "binding",
                )


def main(root, b, group, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [digest(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    require(tools() == [BIN, SOLVER], "tools")
    if group == "rest":
        check("pilot", read((root / "pilot/results.json").read_bytes()))
    d = root / group
    if not audit:
        d.mkdir()
    part, ids, prior = setup(group)

    def work(pair):
        i, k = pair
        return k, one(b, d / k, k, part[k], prior[k], i, audit)

    with ThreadPoolExecutor(4) as pool:
        rows = dict(pool.map(work, enumerate(ids)))
    out = {"tools": tools(), "rows": rows}
    check(group, out)
    if not audit:
        dump(d / "results.json", out)
    require(read((d / "results.json").read_bytes()) == out, "replay")
    print(group, len(ids), audit, flush=True)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main(
            Path(sys.argv[1]),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
    else:
        joined = []
        for g in ("pilot", "rest"):
            doc = read((D / (g + ".json")).read_bytes())
            check(g, doc)
            joined += list(doc["rows"].values())
        print(len(joined), [sum(not v["values"][i] for v in joined) for i in range(3)])
        for field in ("all", "some"):
            print(field, median(v["times"][field] for v in joined))
        print("paired", median(v["times"]["all"] / v["times"]["some"] for v in joined))
