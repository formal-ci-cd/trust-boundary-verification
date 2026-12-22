"""Recount raw observations, classification and time with censored rows retained."""

import json
import sys
from collections import Counter
from pathlib import Path
from statistics import median

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v194"))
from factor import PINS, design, need, read, sha
from scaling189 import dump


def collect(root):
    data = {}
    for name in ["short", "long"]:
        first = root / "provenance-v189" / (name + "-recovered")
        second = first if name == "short" else root / "provenance-v201/long-recovered"
        extra = root / "provenance-v194" / (name + "-recovered")
        for base in [first, second]:
            need(sha(base / "plan.json") == PINS[name][0], "plan")
        data[name] = {
            "first": read(first / "results.json"),
            "meta": read(first / "metadata.json"),
            "factor": read(extra / "results.json"),
        }
        if second != first:
            data[name]["recheck"] = read(second / "results.json")
            data[name]["recheck_meta"] = read(second / "metadata.json")
    return data


def score(data):
    need(set(data) == set(PINS), "groups")

    def validate(x, labels):
        need(x["status"] in {"ok", "timeout", "invalid", "empty"}, "status")
        need(x["ms"] > 0 and x["rss"] > 0, "cost")
        if x["status"] == "ok":
            need(
                x["answers"] == labels and all(type(v) is bool for v in x["answers"]),
                "answer",
            )
            return True
        need(x["answers"] is None, "unscored")
        return False

    costs = {}
    metadata = data["short"]["meta"]
    for name, values in data.items():
        pin, sizes = PINS[name]
        expected = design(sizes)
        early = values["first"]
        fast = values.get("recheck", early)
        extra = values["factor"]
        need(
            expected.keys() == early.keys() == fast.keys() == extra.keys(), "population"
        )
        for attr in ["meta", "recheck_meta"]:
            m = values.get(attr, values["meta"])
            need(
                m["pin"] == pin
                and all(m[k] == metadata[k] for k in ("binary", "solver")),
                "tool",
            )
        for k, e in expected.items():
            a, f, z = early[k], fast[k], extra[k]
            labels = e["expected"]
            need(
                a["totality"] == f["totality"] == "total"
                and a["probe"] == f["probe"] == z["probe"],
                "model",
            )
            need(
                all(
                    a[t] == f[t]
                    for t in ("model", "mapping", "vars", "states_bits", "size")
                ),
                "model drift",
            )
            for i in (196, 197, 199):
                obs = read(V / f"v{i}/{name}.json")[k]
                need(obs["probe"] == a["probe"], "trace binding")
                verdicts = obs["verdicts"] if i == 199 else [obs["branch"]]
                need(all(x == labels[-1] for x in verdicts), "branch")
            full_ok = validate(a["full"], labels)
            early_initial = full_ok or validate(a["initial"], [])
            need(early_initial == ("coi" in a["accepted"]), "early coverage")
            for x in (a, f):
                need(
                    validate(x["coi"], labels) and validate(x["simple"], labels[:-1]),
                    "coi",
                )
            if name == "long":
                need(
                    validate(f["initial"], [])
                    and f["full"]["status"] == "not-measured",
                    "independent initial",
                )
            else:
                need(full_ok, "short full")
            need(
                validate(z["df"], labels)
                and validate(z["df_coi"], labels)
                and z["initial_ok"],
                "paired",
            )
            costs[k] = {
                "full": a["full"],
                "baseline_coi": a["coi"],
                "coi": f["coi"],
                "simple": f["simple"],
                "df": z["df"],
                "df_coi": z["df_coi"],
                "compile": f["compile_ms"],
                "initial": f.get("initial"),
                "first_domain": early_initial,
                "size": a["size"],
                "vars": a["vars"],
            }
    rpt = {}
    for size in sorted({k[:3] for k in costs}):
        group = [r for k, r in costs.items() if k.startswith(size)]
        values = {
            "n": len(group),
            "first_domain": sum(v["first_domain"] for v in group),
        }
        for method in ("full", "coi", "simple", "df", "df_coi", "initial"):
            trials = [v[method] for v in group if v[method] is not None]
            ok = [v for v in trials if v["status"] == "ok"]
            if trials:
                values[method] = {
                    "ok": len(ok),
                    "timeout": sum(v["status"] == "timeout" for v in trials),
                    "median_seconds_complete_only": round(
                        median(v["ms"] for v in ok) / 1000, 3
                    )
                    if ok
                    else None,
                    "max_mib_including_timeouts": round(
                        max(v["rss"] for v in trials) / (2**20), 2
                    ),
                }
        rpt[size] = values
    totals = Counter(v["full"]["status"] for v in costs.values())
    totals["first_domain"] = sum(r["first_domain"] for r in costs.values())
    totals["checked"] = len(costs)
    return {
        "rows": rpt,
        "totals": totals,
        "max_compile_ms": max(v["compile"] for v in costs.values()),
        "max_model_bytes": max(v["size"] for v in costs.values()),
    }


if __name__ == "__main__":
    d = Path(__file__).parent
    if len(sys.argv) > 1:
        data = collect(Path(sys.argv[1]))
        if "--record" in sys.argv:
            result = score(data)
            for name, v in data.items():
                with (d / (name + ".json")).open("x") as stream:
                    json.dump(v, stream, sort_keys=True, separators=(",", ":"))
                    stream.write("\n")
            dump(d / "summary.json", result)
        need(data == {name: read(d / (name + ".json")) for name in PINS}, "originals")
    report = score({name: read(d / (name + ".json")) for name in PINS})
    need(report == read(d / "summary.json"), "summary")
    print(report["totals"], report["max_compile_ms"], report["max_model_bytes"])
    for k, row in report["rows"].items():
        print(
            k,
            row["full"]["ok"],
            [
                row[m]["median_seconds_complete_only"]
                for m in ("full", "df", "coi", "df_coi", "simple")
            ],
        )
