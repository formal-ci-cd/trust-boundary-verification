"""Compare alerts with property answers, not labels of vulnerability or intent."""

import json
import subprocess
import sys
import zipfile
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

from prepare203 import V, digest, dump, need, plan, prepare, read, series

sys.path[:0] = [str(V / "v185"), str(V / "v202")]
from compare185 import checked_signals, signature
from evaluate import evaluate, panel

PIN = "1f4f85cf8c5a8b0f32bc18653f978dfdd319732c063f64c8b051cc92fb95f651"


def alert(d, k, row, z):
    key = row["scanner"]
    cd = d / "codeql" / key
    lines = [line.split() for line in (cd / "hashes.txt").read_text().splitlines()]
    need(
        len(lines) == 2
        and {n: h for h, n in lines}
        == {f"/tmp/{key}/.github/workflows/{n}": h for n, h in row["hashes"].items()},
        k,
    )
    need(
        type(z["runs"][key]["status"]) is int and z["runs"][key]["status"] == 0,
        "no zizmor status",
    )
    observed = {
        "zizmor": checked_signals(d / "zizmor" / (key + ".sarif"), "zizmor", key)
    }
    for suite, n in [("default", 17), ("broad", 27)]:
        need(
            (cd / (suite + ".ok")).is_file()
            and "CodeQL scanned 2 out of 2 GitHub Actions files"
            in (cd / (suite + ".log")).read_text(),
            "coverage " + suite,
        )
        observed[suite] = checked_signals(cd / (suite + ".sarif"), suite, key, n)
    return observed


def portable(d, archive, b):
    rows = prepare(d, True)
    need(digest((d / "plan.json").read_bytes()) == PIN, "registry")
    z = read((d / "zizmor.json").read_bytes())
    need(
        z["runs"].keys() == {x["scanner"] for x in rows.values()}
        and z["binary"] == read((V / "v185/results.json").read_bytes())["zizmor"],
        "zizmor registry",
    )
    names = {}
    details = {}
    failed = {}
    for k, r in sorted(rows.items()):
        try:
            obs = alert(d, k, r, z)
        except (OSError, KeyError, ValueError, IndexError) as e:
            failed[k] = type(e).__name__
            continue
        text = json.dumps(obs, sort_keys=True)
        key = digest(text.encode())[:16]
        need(names.setdefault(key, obs) == obs, "signature clash")
        details[k] = key
    return {
        "registry": PIN,
        "signatures": names,
        "signature_by_pair": details,
        "failed": failed,
        "v186": archived(archive, b),
        "zizmor": z["binary"],
    }


def archived(archive, b):
    subprocess.run(
        [
            sys.executable,
            "-B",
            str(V / "v202/cli202.py"),
            str(archive),
            str(b),
            "--audit",
        ],
        check=True,
    )
    previous = read((archive / "rows.json").read_bytes())
    small = {}
    for row in panel():
        k, f, t, g, _exp = row
        if not k.startswith("v186-"):
            continue
        if "unknown" in previous[k]:
            small[k] = None
            continue
        need(
            previous[k]["identical"] and previous[k]["df"]["matched"],
            "unconfirmed v186",
        )
        # Retain the actual verdict from the archived log, never a label copied from the expected column.
        with zipfile.ZipFile(archive / (k + ".zip")) as arc:
            meta = read(arc.read("pair.smv.map.json"))
            log = (
                arc.read("df.log")
                .decode()
                .rpartition("--- verification summary ---")[0]
            )
            obs, _ = evaluate(meta, t, g, log)
            need(all(arc.read(n) == raw for n, raw in f.items()), "input mismatch")
            small[k] = obs["P2"]
    return small


def truth():
    rows = plan()
    entries = [l.split("\t") for l in (V / "v191/answers.tsv").read_text().splitlines()]
    need(
        len(entries) == len(rows) and dict(entries).keys() == rows.keys(),
        "answer membership",
    )
    out = {}
    for k, bits in entries:
        need(not set(bits) - {"0", "1"}, "answer bit")
        out[k] = dict(
            zip(sorted(rows[k]["expected"]), [x == "1" for x in bits], strict=True)
        )
    return out


def contrast(keys, files, data, truth):
    dims = {}
    views = {}
    for k in keys:
        codes, gate, write = k.split("-")
        dims[k] = [*codes, gate, write]
        a = truth[k]
        views[k] = {
            prefix: tuple(a[n] for n in sorted(a) if n.startswith(prefix))
            for prefix in ("save", "get", "write", "at", "pair")
        }
    groups = defaultdict(Counter)
    examples = []
    for pos in range(len(next(iter(dims.values())))):
        by = defaultdict(list)
        for k, v in dims.items():
            by[tuple(v[:pos] + v[pos + 1 :])].append(k)
        for group in by.values():
            for x, y in combinations(group, 2):
                a, b = views[x], views[y]
                line_diff = sum(c != d for c, d in zip(files[x], files[y], strict=True))
                need(line_diff >= 1, (x, y))
                for n in ["all", "one_line"] if line_diff == 1 else ["all"]:
                    c = groups[n]
                    c["pairs"] += 1
                    if x in data["failed"] or y in data["failed"]:
                        c["unknown"] += 1
                        continue
                    c["scored"] += 1
                    ix, iy = (data["signature_by_pair"][k] for k in (x, y))
                    alerts = ix != iy
                    for tool in ("default", "broad", "zizmor"):
                        left, right = (data["signatures"][h][tool] for h in (ix, iy))
                        c[tool + "_change"] += left != right
                        c[tool + "_rule_file"] += signature(left) != signature(right)
                    c["alerts"] += alerts
                    reach = any(a["get"]) != any(b["get"])
                    write = any(a["write"]) != any(b["write"])
                    gen = a["get"] != b["get"]
                    branch = any(
                        u and v and p != q
                        for u, v, p, q in zip(
                            a["at"], b["at"], a["pair"], b["pair"], strict=True
                        )
                    )
                    fixed = all(a[p] == b[p] for p in ("save", "get", "write", "at"))
                    for label, diff in (
                        ("p2", reach),
                        ("p2w", write),
                        ("generation", gen),
                        ("branch", branch),
                        ("branch_only", branch and fixed),
                    ):
                        c[label] += diff
                        c[label + "_same_alerts"] += diff and not alerts
                    if n == "one_line" and branch and fixed and not alerts:
                        examples.append([x, y])
    return {"metrics": dict(groups), "branch_only_one_line": examples}


def summarize(d):
    truth_table = truth()
    files = {
        k: f["source.yml"].splitlines() + f["reader.yml"].splitlines()
        for k, f in series()
    }
    ids = d["signature_by_pair"]
    need(
        set(ids).isdisjoint(d["failed"])
        and set(ids) | set(d["failed"]) == files.keys()
        and d["registry"] == PIN,
        "coverage",
    )
    need(
        len(d["v186"]) == 20
        and d["v186"].keys() == {k for k in files if k.startswith("v186-")},
        "v186",
    )
    out = {}
    for label in ["v186", "3", "4"]:
        keys = (
            sorted(d["v186"])
            if label == "v186"
            else sorted(
                k for k in truth_table if len(k.split("-")[0]) + 1 == int(label)
            )
        )
        counts = Counter()
        groups = defaultdict(Counter)
        for k in keys:
            counts["inputs"] += 1
            if k not in ids:
                counts["missing"] += 1
                continue
            p = (
                d["v186"][k]
                if label == "v186"
                else any(v for n, v in truth_table[k].items() if n.startswith("get"))
            )
            tag = "unknown" if p is None else "reach" if p else "unreachable"
            counts[tag] += 1
            groups[ids[k]][tag] += 1
            for tool, items in d["signatures"][ids[k]].items():
                counts[tool + "_alerts"] += len(items)
                counts[tool + "_flagged_inputs"] += bool(items)
        out[label] = {"counts": counts, "classes": dict(groups)}
        if label != "v186":
            diff = contrast(keys, files, d, truth_table)
            need(
                diff["metrics"]["all"]["pairs"] == {"3": 1404, "4": 11664}[label],
                "contrasts",
            )
            out[label].update(diff)
    return out


def main():
    p = Path(__file__).parent
    if len(sys.argv) > 1:
        d = portable(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]).resolve())
        counts = summarize(d)
        if "--record" in sys.argv:
            dump(p / "signatures.json", d)
            dump(p / "results.json", counts)
        need(read((p / "signatures.json").read_bytes()) == d, "signatures")
    data = read((p / "signatures.json").read_bytes())
    rows = summarize(data)
    need(read((p / "results.json").read_bytes()) == rows, "counts")
    for k, v in rows.items():
        print(k, v["counts"], len(v["classes"]))
        if "metrics" in v:
            print(v["metrics"])


if __name__ == "__main__":
    main()
