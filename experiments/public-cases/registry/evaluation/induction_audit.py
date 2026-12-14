"""Audit complete, pinned invariant runs against the direct CTL logs and rebuilt models."""
import csv
from pathlib import Path
import re
import sys

import induction
import induction_dual
import safety_only
import strengthen
from check import packet
from xeon import read, sha

HERE = Path(__file__).resolve().parent
KEYS = induction.KEYS
SOLVER = "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f"


def require(value, label):
    if not value:
        raise ValueError(label)


def verify_run(folder, module, pins, partial=False):
    p = read(folder / "plan.json")
    require(p["models"] == pins and p["solver"] == SOLVER and p["limit"] == induction.LIMIT, folder)
    require(p["request"] == module.request(), folder)
    if partial:
        require(p["script"] == sha(Path(module.__file__)), folder)
    else:
        require(p["runner"] == sha(Path(module.__file__)), folder)
        require(set(read(folder / "end.json")) == set(pins), folder)
    rows = {}
    for name, digest in pins.items():
        d = folder / name
        if partial and not (d / "run.json").exists():
            continue
        r = read(d / "run.json")
        proc = r["solver"]
        require(r["id"] == name and r["model"] == digest and not proc["timeout"] and proc["rc"] == 0, d)
        require(r["log_sha"] == sha(d / "nusmv.log") and r["request_sha"] == sha(d / "request.txt"), d)
        require((d / "request.txt").read_text() == p["request"], d)
        text = (d / "nusmv.log").read_text()
        if partial:
            ans = module.decode(text)
        else:
            ans = induction.decode(text, module.BOUND)
            require(read(folder / "end.json")[name] == r["status"], d)
            # Double-check each true/false verdict and polarity directly against its formula.
            verdicts = re.findall(r"^-- invariant !(\w+) +is (true|false) *$",
                                  text.replace("NuSMV > ", ""), re.M)
            require(ans and verdicts == [(k, "false" if ans[k] else "true")
                                          for k in KEYS if ans[k] is not None], d)
        require(ans and ans == r["answers"], d)
        require(r["status"] == ("inconclusive" if None in ans.values() else "answered"), d)
        rows[name] = r
    return rows


def label(value):
    return "unknown" if value is None else "reachable" if value else "unreachable"


def verify_strengthening(base, first, zigzag):
    folder = base / "final-induction-v3/run"
    plan = read(folder / "plan.json")
    ids = {k: r["model"] for k, r in zigzag.items() if r["answers"][KEYS[1]] is not False}
    require(plan["models"] == ids and plan["solver"] == SOLVER and plan["limit"] == induction.LIMIT, folder)
    require(plan["prior"] == sha(first / "plan.json") and plan["runner"] == sha(Path(strengthen.__file__)), folder)
    receipts = read(folder / "end.json")
    require(set(receipts) == set(ids), folder)
    results = {}
    for key, digest in sorted(ids.items()):
        d = folder / key
        model = base / "compile" / key / "model.smv"
        r = read(d / "run.json")
        require(r["id"] == key and r["model"] == sha(model) == digest, key)
        require(r["solver"]["rc"] == 0 and not r["solver"]["timeout"], key)
        require(r["log_sha"] == sha(d / "nusmv.log") and r["request_sha"] == sha(d / "request.txt"), key)
        extra = strengthen.candidates(model.read_text())
        require(read(d / "proposals.json") == extra and extra, key)
        require((d / "request.txt").read_text() == strengthen.request(extra), key)
        answers = strengthen.decode((d / "nusmv.log").read_text(), extra)
        require(answers == r["answers"], key)
        proofs = [i for i, a in enumerate(answers) if a == {"zigzag": "proved", "dual": "proved"}]
        require(proofs == r["proofs"] == receipts[key], key)
        require(not proofs or zigzag[key]["answers"][KEYS[1]] is None, "positive control")
        results[key] = r
    return results


def audit(base, sources, ctl, use_dual):
    with (HERE / "xeon-results.csv").open() as f:
        prior = {r["id"]: r for r in csv.DictReader(f)}
    pins = {key: r["model_sha256"] for key, r in prior.items()}
    packet_files = packet(sources)
    require(len(pins) == 20 and pins.keys() == packet_files.keys(), "input set")
    first = base / "final-induction-v1/run"
    direct = verify_run(ctl, safety_only, pins, True)
    passes = {"zigzag": verify_run(first, induction, pins)}
    strengthened = verify_strengthening(base, first, passes["zigzag"])
    if use_dual:
        second = base / "final-induction-v2/run"
        plan = read(second / "plan.json")
        require(plan["prior"] == sha(first / "plan.json") and plan["coi"] is True, second)
        passes["dual"] = verify_run(second, induction_dual, pins)
    out = []
    for key, digest in sorted(pins.items()):
        d = base / "compile" / key
        m = read(d / "model.smv.map.json")
        require(sha(d / "model.smv") == digest, key)
        require(len(m["ir"]["workflows"]) == len(packet_files[key]) == int(prior[key]["yaml"]), key)
        require(all(sha(d / p.stem) == sha(p) for p in packet_files[key]), key)
        require(not re.search(r"^\s*(FAIRNESS|JUSTICE|COMPASSION)\b", (d / "model.smv").read_text(), re.M), key)
        row = dict(id=key, yaml=len(packet_files[key]), objects=len(m["objects"]), coverage=m["verdict"])
        proof = strengthened.get(key)
        row["strengthened_indices"] = ("|".join(str(i) for i in proof["proofs"]) or "none") if proof else "NA"
        checks = {"ctl": direct.get(key)}
        checks.update({mode: trial[key] for mode, trial in passes.items()})
        for k, short in zip(KEYS, ["explicit", "possible"], strict=True):
            found = set()
            for mode, result in checks.items():
                val = result["answers"][k] if result else None
                row[short + "_" + mode] = label(val) if result else "pending"
                if val is not None:
                    found.add(val)
            if prior[key]["verification"] == "answered":
                require(key in direct and str(direct[key]["answers"][k]) == prior[key][k], key)
            if k == KEYS[1] and proof and proof["proofs"]:
                found.add(False)
            require(len(found) <= 1, (key, k, "conflicting answers"))
            row[short] = label(next(iter(found), None))
        for mode, result in {**checks, "strengthened": proof}.items():
            row[mode + "_s"] = result["solver"]["wall_s"] if result else "NA"
            row[mode + "_peak_kib"] = (result["solver"]["sampled_peak_kib"] or "NA") if result else "NA"
            row[mode + "_log_sha"] = result["log_sha"] if result else "NA"
        row["model_sha"] = digest
        out.append(row)
    return out


if __name__ == "__main__":
    data = audit(*(Path(p) for p in sys.argv[1:4]), use_dual=sys.argv[4:] == ["--dual"])
    w = csv.DictWriter(sys.stdout, fieldnames=list(data[0]), lineterminator="\n")
    w.writeheader()
    w.writerows(data)
