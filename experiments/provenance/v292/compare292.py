"""Compare actual domain and query inputs. A timed-out phase is never an answer."""

import re
import sys
from collections import Counter
from pathlib import Path
from statistics import median

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v290"))
from single290 import TARGETS, dump, read, require, sha


def files(folder):
    return read((folder / "results.json").read_bytes())


def verify_logs(folders, pilot):
    a, b, c = map(files, folders)
    ledger = {}
    for k, v in b.items():
        ledger[k] = {}
        for name, line in v.items():
            hashes = []
            for n, (path, doc, limit) in enumerate(
                [(folders[0], a, 8400), (folders[2], c, 4920)]
            ):
                sub = path / (k + "-" + name)
                raw = (sub / "solver.log").read_bytes()
                record = doc["rows"][k][name]
                call = read((sub / "call.json").read_bytes())
                require(sha(raw) == record["log"] and call["exit"] == record["exit"], k)
                args = call["args"]
                require(
                    args[3:]
                    == [
                        "--ctl-decision",
                        name,
                        "--ctl-forward",
                        *(["--ctl-static-domain"] if n else []),
                        "--timeout",
                        str(limit),
                        "--log",
                        "solver.log",
                    ],
                    k,
                )
                body = raw.decode(errors="replace")
                got = re.findall(
                    r"^NuSMV (.*?) (domain|decision)\.smv\nsha256=([0-9a-f]{64})$",
                    body,
                    re.MULTILINE,
                )
                expected = [
                    (
                        "-df -dcx -ctt" if n else "-dynamic -df -dcx -ctt",
                        "domain",
                        line["domain"]["model"],
                    )
                ]
                if record["query"] is not None:
                    expected.append(
                        ("-dynamic -dcx -coi", "decision", line["decision"]["model"])
                    )
                require(expected == got, (k, name, "inputs"))
                hashes.append([t[-1] for t in got])
            ledger[k][name] = hashes
    return ledger


def recount(a, b, c, ledger, pilot):
    ref = files(V / "v276")
    wanted = {
        k for k, r in ref["rows"].items() if r["dynamic"].get("unknown") == "timeout"
    }
    if pilot:
        wanted = {"01-wide-K", "01-wide-R"}
    require(
        a["meta"]["solver"] == ref["meta"]["solver"] == c["meta"]["solver"]
        and a["rows"].keys() == b.keys() == c["rows"].keys() == ledger.keys() == wanted,
        "selection",
    )
    totals = {}
    for method in ["dynamic", "grouped", "static"]:
        cnt = Counter()
        times = []
        queries = []
        combined = []
        for k in sorted(wanted):
            before, group, after = a["rows"][k], b[k], c["rows"][k]
            gold = ref["rows"][k]
            require(
                before.keys()
                == group.keys()
                == after.keys()
                == ledger[k].keys()
                == TARGETS.keys(),
                k,
            )
            for name, i in TARGETS.items():
                x, y, z = before[name], group[name], after[name]
                require(
                    x["model"] == y["model"] == z["model"] == gold["model"]
                    and x["map"] == z["map"]
                    and y["order"] == gold["order"],
                    "model",
                )
                for row, hashes in zip((x, z), ledger[k][name], strict=True):
                    require(
                        hashes
                        == [y["domain"]["model"]]
                        + (
                            [y["decision"]["model"]] if row["query"] is not None else []
                        ),
                        "query",
                    )
                if method == "grouped":
                    d = y["domain"]["elapsed_ms"] / 1000
                    q = y["decision"]["elapsed_ms"] / 1000 if "decision" in y else None
                    row = y
                    require(
                        y["domain"]["args"]
                        == [
                            "NuSMV",
                            "-i",
                            "byjob.ord",
                            "-df",
                            "-dcx",
                            "-ctt",
                            "domain.smv",
                        ],
                        "flags",
                    )
                    if q is not None:
                        require(
                            y["decision"]["args"]
                            == ["NuSMV", "-dynamic", "-dcx", "-coi", "decision.smv"],
                            "flags",
                        )
                else:
                    row = x if method == "dynamic" else z
                    d, q = row["domain"], row["query"]
                cnt["attempted"] += 1
                if "unknown" in row:
                    require("reachable" not in row, "unresolved")
                    cnt["unknown_domain" if q is None else "unknown_query"] += 1
                    continue
                require(
                    q is not None
                    and type(row["reachable"]) is bool
                    and row["reachable"] == gold["grouped"]["answers"][i],
                    (method, k, name),
                )
                cnt["answered"] += 1
                cnt[name + "_positive"] += row["reachable"]
                times.append(d)
                queries.append(q)
                combined.append(d + q)
        for tag, t in [("domain", times), ("query", queries), ("combined", combined)]:
            if t:
                cnt[tag + "_completed_median_s"] = round(median(t), 4)
                cnt[tag + "_completed_max_s"] = round(max(t), 4)
        totals[method] = dict(cnt)
    return totals


if __name__ == "__main__":
    if len(sys.argv) > 1:
        folders = list(map(Path, sys.argv[1:4]))
        pilot = "--pilot" in sys.argv
        ledger = verify_logs(folders, pilot)
        results = recount(*map(files, folders), ledger, pilot)
        dest = Path(sys.argv[4])
        dest.mkdir()
        dump(dest / "input-hashes.json", ledger)
        dump(dest / "summary.json", results)
    else:
        current = V / "v292"
        ledger = read((current / "input-hashes.json").read_bytes())
        results = recount(*[files(V / f"v{n}") for n in (290, 291, 292)], ledger, False)
        require(results == read((current / "summary.json").read_bytes()), "summary")
    for mode, cnt in results.items():
        print(mode, cnt.get("answered", 0), "/", cnt["attempted"])
