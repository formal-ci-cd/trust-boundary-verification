"""Audit existing local receipts. Export counts, not source files or SARIF."""
from collections import Counter
import csv
import hashlib
from pathlib import Path
import sys
import json

from check import BAD, FLAGS, PIN, decode, packet, sha, read

HERE = Path(__file__).resolve().parent
STAGE = HERE.parents[2] / "stage4"
sys.path.insert(0, str(STAGE / "holdout"))
from compare import checked_run, require


def report(d, name, value):
    with (d / name).open("x") as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write("\n")


def historical(o, inputs):
    pilot = read(HERE.parent / "pilot.json")
    require(read(o / "provenance.json")["snapshot_manifest_sha256"] == pilot["manifest"], "sample")
    names = {p["key"]: p["id"] + "-frozen" for p in pilot["pilot"]}
    checked = {}
    for r in read(o / "results.json"):
        key = hashlib.sha256(("tbv-pilot-v1\n" + r["repository"].lower() + "\n" + r["commit"]).encode()).hexdigest()
        if key not in names:
            continue
        k = names[key]
        src = o / "cases" / r["case"]
        expected = {f.stem: sha(f) for f in inputs[k]}
        paths = src / "source/.github/workflows"
        require({f.name: sha(f) for f in paths.glob("*.y*ml")} == expected, k)
        for tool in ("codeql", "zizmor"):
            t = read(src / tool / "status.json")
            require(t == r[tool] and t["exit_code"] == 0 and t["status"] == "completed", k)
        n = len(expected)
        require(f"CodeQL scanned {n} out of {n} " in (src / "codeql/tool.log").read_text(), k)
        require(k not in checked, k)
        checked[k] = n
    require(set(checked) == set(names.values()), "pilot ids")
    return checked


def scans(root, key, inputs):
    files = list((root / "inputs" / key / ".github/workflows").iterdir())
    require({p.name: sha(p) for p in files} == {p.stem: sha(p) for p in inputs}, key)
    require((root / "zizmor" / (key + ".ok")).exists(), key)
    result = {}
    for suite in ("default", "broad", "zizmor"):
        run = checked_run(root, key, files, suite)
        result[suite] = len(run["results"])
    return result


def receipt(d, row, files):
    need = list(FLAGS) if not row["id"].endswith("-frozen") else []
    require(row["inputs"] == [sha(f) for f in files] == [sha(d / f.stem) for f in files], d)
    require(sha(d / "model.smv") == row["model"], d)
    m = read(d / "model.smv.map.json")
    ir = m["ir"]
    require(len(ir["workflows"]) == len(files), d)
    ops = [o for job in ir["jobs"] for s in job["steps"] for o in s["operations"]]
    result = dict(id=row["id"], files=len(files), jobs=len(ir["jobs"]), coverage=m["verdict"],
                  objects=len(m["objects"]), members=len(m["members"]),
                  uploads=sum(o["kind"] == "Upload" for o in ops),
                  downloads=sum(o["kind"] == "Download" for o in ops),
                  reads=sum(s["kind"] == "file-read" for s in m["use_sites"]),
                  model=row["model"], extended="--no-job-limit" in row["options"])
    if need:
        result["opaque_acquisition"] = any(
            o["kind"] == "Unsupported" and "download-artifact" in o.get("action", "") for o in ops)
        result["destinations"] = [o["path"] for o in ops if o["kind"] == "Download"]
        result["consumer_explicit_sites"] = sum(
            s["job"] > 0 and s["kind"] != "opaque-may-read" for s in m["use_sites"]
        ) if len(files) == 2 else None
    for k in ["encode", "fsm"] + (["query"] if need else []):
        status = row[k]["status"]
        result[k] = status
        if status == "timeout":
            require("answers" not in row, d)
            break
        log = "\n".join((d / (k + ext)).read_text() for ext in (".out", ".err"))
        require(status == 0 and not BAD.search(log) and log.count("COMPLETE") == 1, d)
        if k == "fsm":
            require(decode(log, []) == {}, d)
        if k == "query":
            for name in need:
                require(f'check_ctlspec -p "AG !({name})"' in (d / "query.in").read_text(), d)
            require(decode(log, need) == row["answers"], d)
            result["answers"] = row["answers"]
    return result


def controls(root):
    x = STAGE / "transfer"
    for name in ("local.json", "models.json", "audit.json"):
        require(sha(root / "synthetic" / name) == sha(x / "results" / name), name)
    out = []
    scans = read(x / "results/scans.json")["cases"]
    expected = read(x / "expected.json")
    for key, row in read(root / "synthetic/models.json").items():
        kind, mode = key.split("-", 1)
        def label(bits):
            return {"11": "両方", "10": "aのみ", "01": "bのみ", "00": "なし"}[bits]
        obs = scans[key]
        require(row["status"] == "agree" and row["joint"] and obs["privileged"] == row["actual"][-1], key)
        out.append([key, label(row["actual"][-1]), len(obs["default"]["alerts"]),
                    len(obs["zizmor"]["alerts"]), label(expected[mode][-1])])
    require(len(out) == 20, "controls")
    return out


def reference(root):
    prior = read(STAGE / "composite/comparison.json")
    rows = read(root / "tan/results.json")
    require(set(rows) == {"pre-incident", "mitigation"}, "TanStack pair")
    result = {}
    for key, run in rows.items():
        c = prior["current"][key]
        for f, h in c["files"].items():
            require(sha(root / "tan/inputs" / key / f) == h, key)
        expected = prior["models"][key + "-bound"]
        for field in ("model", "answers", "queries"):
            require(run[field] == expected[field], field)
        result[key] = {k: run.get(k) for k in ("model", "verdict", "states", "answers")}
    return result


def main(root, archive, dest):
    inputs = packet(root / "packet")
    old = historical(archive, inputs)
    base = read(root / "first/runs.json")
    meta = {k: base[k] for k in ("packet", "binary", "nusmv")}
    require(meta["packet"] == PIN, "index")
    outputs = {}
    failed = set()
    queue = []
    for version in ("first", "extended"):
        bundle = read(root / version / "runs.json")
        require(all(bundle[k] == v for k, v in meta.items()), version)
        require([r["id"] for r in bundle["rows"]] == (list(inputs) if version == "first" else sorted(failed)), version)
        for row in bundle["rows"]:
            key = row["id"]
            d = root / version / key
            require(read(d / "run.json") == row, key)
            if version == "first" and row["compile"]["status"] == 1:
                if key == "P02-frozen" and (root / "corrected").exists():
                    d = root / "corrected" / key
                    corrected = read(d / "run.json")
                    require(corrected["inputs"] == row["inputs"] and corrected["compile"]["status"] == 1, key)
                require("job数32の上限" in (d / "compile.err").read_text(), key)
                failed.add(key)
                continue
            require(key not in outputs and row["compile"]["status"] == 0, key)
            info = receipt(d, row, inputs[key])
            if key not in old:
                info["alerts"] = scans(root, key, inputs[key])
            if "timeout" in info.values():
                queue.append({k: row[k] for k in ("id", "inputs", "options", "model", "fsm")})
            outputs[key] = info
    require(set(outputs) == set(inputs), "incomplete")
    tan = reference(root)
    rows = controls(root)
    dest.mkdir()
    with (dest / "controls.csv").open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["合成条件", "提案手法", "CodeQL全警告数", "zizmor全警告数", "事前期待（実効write付き利用）"])
        writer.writerows(rows)
    report(dest, "results.json", dict(**meta, archive_completions=old, rows=[outputs[k] for k in inputs], tanstack=tan))
    report(dest, "retry.json", dict(**meta, rows=queue))
    for label, selected in (("paired", False), ("pilot", True)):
        rr = [r for k, r in outputs.items() if (k in old) == selected]
        print(label, len(rr), sum(r["files"] for r in rr), Counter(r["fsm"] for r in rr),
              Counter(r["coverage"] for r in rr), sum(r["extended"] for r in rr))


if __name__ == "__main__":
    main(*(Path(p) for p in sys.argv[1:]))
