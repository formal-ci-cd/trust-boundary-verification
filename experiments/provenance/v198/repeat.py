"""Five-by-five order rotation; command and model identities bound to v189."""

import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v194"))
from factor import PINS, build, design, need, parse_results, read, record, sha, trial

OPTIONS = {
    "full": [],
    "df": ["-df"],
    "coi": ["-coi"],
    "df_coi": ["-df", "-coi"],
    "simple": ["-coi"],
}
LIMIT = {"full": 1800, "df": 360, "coi": 120, "df_coi": 120, "simple": 120}


def orders(i):
    return [
        [list(OPTIONS)[(i % 3 + r + (j if i < 3 else -j)) % 5] for j in range(5)]
        for r in range(5)
    ]


def experiment(i, k, entry, p, d, b, audit):
    base = p / k
    labels, original = build(base, b, entry, True, None)
    saved = read(base / "row.json")
    need(
        saved["totality"] == "total"
        and saved["full"]["status"] == "ok"
        and all(saved[n] == v for n, v in original.items()),
        "model or initial",
    )
    dest = d / k
    if not audit:
        dest.mkdir()
    data = []
    for r, row in enumerate(orders(i)):
        for j, key in enumerate(row):
            path = base / ("simple.smv" if key == "simple" else "all.smv")
            tag = f"r{r}-{j}-{key}"
            cmd = ["NuSMV", "-dynamic", "-dcx", *OPTIONS[key], str(path.resolve())]
            m = trial(dest, cmd, tag, LIMIT[key], audit, None)
            info = parse_results(
                m,
                (dest / (tag + ".log")).read_text(errors="replace"),
                labels[:-1] if key == "simple" else labels,
            )
            result = {"r": r, "position": j, "mode": key, "hash": sha(path), **info}
            data.append(result)
            if not audit:
                print(k, r, j, key, result["ms"], info["status"], flush=True)
        record(dest / f"round{r}.json", data[-5:], audit)
    return data


def summary(rows):
    expected = design([144])
    need(rows.keys() == expected.keys(), "cases")
    totals = Counter()
    table = {}
    for i, (k, rows_k) in enumerate(sorted(rows.items())):
        need(len(rows_k) == 25, k)
        for idx, row in enumerate(rows_k):
            r, j = divmod(idx, 5)
            mode = orders(i)[r][j]
            need((row["r"], row["position"], row["mode"]) == (r, j, mode), "order")
            totals[row["status"]] += 1
            if row["status"] == "ok":
                answers = expected[k]["expected"][: 7 if mode == "simple" else 8]
                if row["answers"] != answers:
                    totals["mismatch"] += 1
        need(
            len({x["hash"] for x in rows_k if x["mode"] != "simple"}) == 1,
            "8 properties",
        )
        need(len({x["hash"] for x in rows_k}) == 2, "7 properties")
        table[k] = {}
        for m in OPTIONS:
            trialset = [x for x in rows_k if x["mode"] == m]
            need({x["position"] for x in trialset} == set(range(5)), "balance")
            values = [
                x["ms"]
                for x in trialset
                if x["status"] == "ok"
                and x["answers"] == expected[k]["expected"][: 7 if m == "simple" else 8]
            ]
            if len(values) == 5:
                table[k][m] = [min(values), median(values), max(values)]
    ratios = {}
    for a, b in [
        ("full", "df"),
        ("full", "coi"),
        ("df", "df_coi"),
        ("coi", "simple"),
        ("coi", "df_coi"),
    ]:
        samples = [v[a][1] / v[b][1] for v in table.values() if a in v and b in v]
        ratios[a + "/" + b] = [len(samples), median(samples) if samples else None]
    return {"counts": totals, "table": table, "ratios": ratios}


def main(p, d, b, audit):
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    if not audit:
        d.mkdir()
    m = read(p / "metadata.json")
    need(
        m["binary"] == sha(b) and m["solver"] == sha(Path(shutil.which("NuSMV"))),
        "tools",
    )
    need(m["pin"] == PINS["short"][0] == sha(p / "plan.json"), "pin")
    labels = design([144])
    cases = sorted(labels)
    with ThreadPoolExecutor(6) as pool:
        tasks = {
            k: pool.submit(experiment, i, k, labels[k], p, d, b, audit)
            for i, k in enumerate(cases)
        }
        rows = {k: v.result() for k, v in tasks.items()}
    record(d / "results.json", rows, audit)
    record(d / "summary.json", summary(rows), audit)
    print(summary(rows)["counts"])


if __name__ == "__main__":
    if len(sys.argv) == 1:
        p = Path(__file__).parent
        print(summary(read(p / "results.json")))
    else:
        main(*map(Path, sys.argv[1:4]), "--audit" in sys.argv)
