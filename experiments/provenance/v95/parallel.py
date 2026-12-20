"""Two synthetic receivers, independent permissions and identical relative paths."""

from pathlib import Path
from itertools import product
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import sys, argparse, time

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v86"))
from family import (
    BITS,
    merge,
    questions,
    ctl,
    solve,
    require,
    read,
    emit,
    digest,
    check_solver,
    sha,
)
from cases81 import render, fixture
from experiment import build


def inputs(x, bits):
    data = render(
        dict(
            x,
            store0=bits[0],
            store1=bits[1],
            reverse=False,
            get0=True,
            get1=True,
            mid="skip",
            end=False,
            pre=False,
        )
    )
    top = ""
    jobs = []
    for i in range(2):
        reader = fixture(
            dict(
                x,
                create=True,
                save=True,
                after="keep",
                permission="read",
                receive=x["take"][i],
                label="amber",
            )
        )["reader.yml"].decode()
        top, job = reader.split("jobs:\n")
        p = "write" if x["rights"][i] else "read"
        job = job.replace(
            "  reader:",
            f"  reader{i}:\n    permissions: {{actions: read, contents: {p}}}",
        ).replace(": example\n", f": box{i}\n")
        require(f"box{i}\n" in job, "name")
        jobs.append(job)
    data["reader.yml"] = (top + "jobs:\n" + "".join(jobs)).encode()
    return data


def ref(x, bits):
    accessible = x["medium"] == "artifact" or x["origin"] == "main"
    placed = [
        x["enabled"] and bits[i] and x["take"][i] and accessible for i in range(2)
    ]
    pr = [q and x["origin"] == "fork" for q in placed]
    right = any(a and b for a, b in zip(pr, x["rights"], strict=True))
    return dict(
        general=any(placed),
        external=any(pr),
        scoped=right,
        left=pr[0],
        right=pr[1],
        loose=any(pr) and any(x["rights"]),
    )


def derive(x):
    options = {}
    for l, r in BITS:
        key = str(int(l)) + str(int(r))
        raw = inputs(x, (l, r))
        options[key] = dict(
            files={k: sha(v) for k, v in raw.items()}, answers=ref(x, (l, r))
        )
    for name in ["reader.yml", "settings.json", "source.yml"]:
        require(
            len({r["files"][name] for r in options.values()})
            == (4 if name == "source.yml" else 1),
            "frozen",
        )
    return options


def design():
    for idx, (medium, origin, take, rights, equal, enabled) in enumerate(
        product(
            ["artifact", "cache"],
            ["fork", "internal", "main"],
            BITS,
            BITS,
            [True, False],
            [True, False],
        )
    ):
        x = dict(
            medium=medium,
            origin=origin,
            take=list(take),
            rights=list(rights),
            equal=equal,
            enabled=enabled,
        )
        yield f"w{idx:03d}", dict(x=x, options=derive(x))


def trial(b, d, r, audit):
    if not audit:
        d.mkdir()
    texts = []
    symbols = None
    for l, t in BITS:
        key = str(int(l)) + str(int(t))
        data = inputs(r["x"], (l, t))
        require(
            {n: sha(v) for n, v in data.items()} == r["options"][key]["files"], "inputs"
        )
        m = build(b, d / key, data, audit, ["--trace-pr-placement", "contents-write"])
        require(
            isinstance(m, dict)
            and m["primary_property"] == "no_pr_placement_contents_write",
            "model",
        )
        slots = sorted(
            m["run_pair"]["placements"], key=lambda p: p["receipt"]["object"]
        )
        require(
            len(slots) == 2
            and slots[0]["receipt"]["destination"] == slots[1]["receipt"]["destination"]
            and slots[0]["file"] != slots[1]["file"],
            "separate workspace",
        )
        for i, p in enumerate(slots):
            a = p["receipt"]
            require(
                (a["job"], a["step"], a["object"], a["relative_path"])
                == (2 + i, 0, f"object_{i}", "sample.txt"),
                "binding",
            )
        if symbols is None:
            symbols = slots
        require(slots == symbols, "bindings")
        texts.append((d / key / "pair.smv").read_text())
    body, uses = merge(texts)
    m = d / "family.smv"
    if not audit:
        m.write_text(body)
    require(m.read_text() == body, "family")
    terms = dict(
        general="run_pair_placement",
        external="pr_placement",
        scoped="pr_placement_contents_write",
        left=symbols[0]["pr_placed"],
        right=symbols[1]["pr_placed"],
    )
    q = {"initial": "TRUE", **terms}
    expected = {
        "initial": True,
        **{k: any(o["answers"][k] for o in r["options"].values()) for k in terms},
    }
    guard = questions()
    for k, o in r["options"].items():
        label = "option_" + k
        q[label] = guard[label]
        expected[label] = True
        for n, s in terms.items():
            q[n + k] = f"({guard[label]} & {s})"
            expected[n + k] = o["answers"][n]
    methods = dict(
        ctl=ctl(d, body, q, audit), sat=solve(d / "sat", m, q, "sat", 180, audit)
    )
    diff = {
        method: [
            k
            for k, v in expected.items()
            if row["answer"][k] != ("reach" if v else "unreachable")
        ]
        for method, row in methods.items()
    }
    return dict(model=digest(m), uses=uses, difference=diff, methods=methods)


def main(a):
    check_solver()
    b = a.binary.resolve()
    require(
        digest(b) == "7fab76c98c0ad96a4b7bd6cc794c2f7cbf25623373cd473cd46c3538ac6d5e5c",
        "binary",
    )
    plan = dict(design())
    d = a.root
    if a.freeze:
        d.mkdir()
        emit(d / "plan.json", plan)
        print(len(plan), digest(d / "plan.json"))
        return
    require(
        digest(d / "plan.json") == a.pin and read(d / "plan.json") == plan, "inputs"
    )
    out = d / ("pilot" if a.small else "grid")
    if not a.audit:
        out.mkdir()
    keys = [
        k
        for k, x in plan.items()
        if not a.small
        or (
            x["x"]["equal"]
            and x["x"]["enabled"]
            and x["x"]["take"] == [True, True]
            and x["x"]["rights"] == [True, False]
        )
    ]
    rows = {}
    with ThreadPoolExecutor(10) as pool:
        jobs = {pool.submit(trial, b, out / k, plan[k], a.audit): k for k in keys}
        for i, f in enumerate(as_completed(jobs), 1):
            rows[jobs[f]] = f.result()
            if i % 16 == 0:
                print(time.strftime("%X"), i, flush=True)
    emit(out / "rows.json", rows)
    print(
        len(rows),
        Counter(q for r in rows.values() for l in r["difference"].values() for q in l),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "root"):
        p.add_argument(k, type=Path)
    for k in ("freeze", "small", "audit"):
        p.add_argument("--" + k, action="store_true")
    p.add_argument("--pin")
    main(p.parse_args())
