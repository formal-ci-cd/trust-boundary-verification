"""Compare the prior and updated order selectors on existing Cache inventories."""

import shutil
import sys
from collections import Counter
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v515"))
from order515 import encode, invoke, read, require, sha, tools

BINS = [tools()[0], (D / "compiler.sha256").read_text().strip(), tools()[1]]
MODES = ["ordinary", "job", "dependency"]
OBS = {
    "after_restore": "AG !(pc_j0 = s1 & conclusion_j0_s0 = v73756363657373)",
    "exact_hit": "AG !((pc_j0 = s1 & conclusion_j0_s0 = v73756363657373) & cache_hit_j0_s0 = v74727565)",
}


def inputs(mask, match):
    y = """on: pull_request
jobs:
  read:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/restore@v4
        with: {key: test-key, path: deps-store}
      - run: cat deps-store/marker.txt
"""
    entries = [
        {
            "id": name,
            "scope": scope,
            "key": "test-key" if match else "other",
            "path": "deps-store",
            "created_order": i,
            "untrusted": False,
            "members": [{"relative_path": "marker.txt", "contents": [name + "\n"]}],
        }
        for i, (name, scope) in enumerate(
            [("base", {"branch": "main"}), ("pr", {"run": "run0"})]
        )
        if mask >> i & 1
    ]
    cfg = {
        "operation_outcome": True,
        "cache_inventory_complete": True,
        "runs": [
            {
                "run": "run0",
                "event": "pull_request",
                "base_branch": "main",
                "default_branch": "main",
                "fork": False,
            }
        ],
        "cache_inventory": entries,
    }
    return {"input.yml": y.encode(), "settings.json": encode(cfg)}


def cases():
    return {f"{i}-{j}": (i, j) for i, j in product(range(4), range(2))}


def registration():
    return {
        "pins": BINS,
        "plan": sha((D / "plan.md").read_bytes()),
        "inputs": {
            n: {s: sha(v) for s, v in inputs(*a).items()} for n, a in cases().items()
        },
    }


def check(doc):
    require(
        doc["register"] == registration() and doc["rows"].keys() == cases().keys(),
        "plan",
    )
    cnt = Counter()
    for name, (mask, match) in cases().items():
        x = doc["rows"][name]
        require(x.keys() == {"old", "new"}, name)
        for tag, v in x.items():
            require(
                v["model"] == x["old"]["model"]
                and v["mapping"] == x["old"]["mapping"]
                and set(v["modes"]) == set(MODES),
                name,
            )
            for mode, r in v["modes"].items():
                require(
                    not r["timeout"] and len(bytes.fromhex(r["solver"])) == 32, name
                )
                if tag == "old" and mask and mode != "ordinary":
                    require(
                        r["exit"]
                        and r["stage"] == "order-unconfirmed"
                        and "answers" not in r,
                        name,
                    )
                    cnt["refused"] += 1
                else:
                    require(
                        not r["exit"]
                        and r["answers"] == x["old"]["modes"]["ordinary"]["answers"]
                        and r["answers"][OBS["after_restore"]] is False
                        and r["answers"][OBS["exact_hit"]] is not bool(mask and match),
                        name,
                    )
                    cnt.update(complete=1, answers=len(r["answers"]))
    print(cnt)


def measure(d, b, mask, match, audit):
    if not audit:
        d.mkdir()

    def bind(n, v):
        if not audit:
            (d / n).write_bytes(v)
        require((d / n).read_bytes() == v, n)

    for n, v in inputs(mask, match).items():
        bind(n, v)
    c = invoke(
        d,
        "compile",
        [
            str(b),
            "compile",
            "input.yml",
            "--scenario",
            "settings.json",
            "--output",
            "pair.smv",
        ],
        audit,
    )
    require(not c["exit"], d)
    raw = (d / "pair.smv").read_bytes()
    meta = (d / "pair.smv.map.json").read_bytes()
    m = read(meta)
    require(
        len([r for r in m["objects"] if r.get("initial") and "job" not in r])
        == mask.bit_count(),
        "inventory",
    )
    props = {**m["properties"], **OBS}
    bind(
        "probe.smv",
        raw
        + "".join(f"CTLSPEC NAME {key} := {q};\n" for key, q in OBS.items()).encode(),
    )
    bind("probe.smv.map.json", encode({**m, "properties": props}))
    rows = {}
    for mode in MODES:
        flags = [] if mode == "ordinary" else [f"--{mode}-order"]
        cmd = [
            str(b),
            "verify",
            "probe.smv",
            *flags,
            "--answers-only",
            "--timeout",
            "90",
            "--log",
            mode + ".txt",
        ]
        r = rows[mode] = invoke(d, mode, cmd, audit, 120)
        log = (d / (mode + ".txt")).read_text()
        r["solver"] = sha(log.encode())
        if r["exit"]:
            require(
                "job_order_error: job-order: 対応表から変数の所属を特定できません"
                in log
                and "job_order_sha256:" not in log,
                (d, mode, log[-180:]),
            )
            r["stage"] = "order-unconfirmed"
            continue
        doc = read((d / (mode + ".log")).read_bytes())
        require(
            doc["initial_states_nonempty"]
            is doc["ctl_initial_states_nonempty"]
            is doc["answers_only"]
            is True
            and "No deadlock state exists" in log
            and ("job_order_sha256:" in log) == bool(flags)
            and ("job_order_mode: dependency" in log) == (mode == "dependency"),
            mode,
        )
        table = {x["expression"]: x["value"] for x in doc["properties"]}
        require(
            len(table) == len(doc["properties"]) == len(props)
            and set(table) == set(props.values())
            and all(type(a) is bool for a in table.values()),
            d,
        )
        r["answers"] = table
    return {"model": sha(raw), "mapping": sha(meta), "modes": rows}


def run(work, old, new, audit):
    require(
        [sha(p.read_bytes()) for p in (old, new, Path(shutil.which("NuSMV")))] == BINS,
        "tools",
    )
    rows = {
        name: {
            tag: measure(work / (name + tag), binary, *args, audit)
            for tag, binary in zip(["old", "new"], [old, new], strict=True)
        }
        for name, args in cases().items()
    }
    doc = {"register": registration(), "rows": rows}
    check(doc)
    path = work / "results.json"
    if not audit:
        with path.open("xb") as f:
            f.write(encode(doc))
    require(doc == read(path.read_bytes()), "results")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check(read((D / "results.json").read_bytes()))
    else:
        d, old, new, *opts = sys.argv[1:]
        require(opts in ([], ["--audit"]), "opts")
        run(Path(d), Path(old).resolve(), Path(new).resolve(), bool(opts))
