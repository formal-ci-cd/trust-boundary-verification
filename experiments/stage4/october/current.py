"""Connect the October matrix to the later Rust two-workflow fixtures by content."""
import csv
import json
from pathlib import Path
import re
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / "historical"))
from probes import FLAGS, queries_for, scenarios, sha
from standard import read

BUNDLE = ROOT / "outputs/rust/fixed-evaluation-53f3550"
GROUPS = ["artifact-single-axis", "artifact-boolean-4", "artifact-digest-guard-3",
          "a5-sink", "tanstack-cache-control"]


def check(base, d, ys, scenario, number=None):
    d.mkdir()
    (d / "scenario.json").write_text(json.dumps(scenario, indent=2) + "\n")
    cmd = [base / "current", "compile", *ys, "--scenario", "scenario.json", "--output", "model.smv"]
    if number:
        cmd.append("--trace-uses")
    started = time.monotonic()
    with (d / "compile.log").open("wb") as log:
        proc = subprocess.run(cmd, cwd=d, stdout=log, stderr=subprocess.STDOUT)
    r = dict(files={y.name: sha(y) for y in ys}, scenario=sha(d / "scenario.json"),
             compile_s=round(time.monotonic()-started, 4), compile_rc=proc.returncode, answers=None)
    if proc.returncode:
        return r
    mapping = read(d / "model.smv.map.json")
    smv = d / "model.smv"
    qs = queries_for(number, mapping, smv.read_text(), scenario) if number else {k: k for k in FLAGS}
    r.update(model=sha(smv), objects=len(mapping["objects"]), coverage=mapping["verdict"],
             diagnostics=sorted(set(x["code"] for x in mapping["ir"]["diagnostics"])), queries=qs)
    lines = ["read_model -i model.smv", "go", "echo SEED", "pick_state -v", "echo PICKED"]
    for key, expr in qs.items():
        lines.extend([f"echo LEFT_{key}", f'check_ctlspec -p "AG !({expr})"', f"echo RIGHT_{key}"])
    text = "\n".join(lines + ["echo COMPLETE", "quit", ""])
    (d / "query.txt").write_text(text)
    started = time.monotonic()
    with (d / "nusmv.log").open("wb") as log:
        try:
            p = subprocess.run(["NuSMV", "-dynamic", "-int"], input=text.encode(), cwd=d,
                               stdout=log, stderr=subprocess.STDOUT, timeout=300)
            r["rc"] = p.returncode
        except subprocess.TimeoutExpired:
            r["rc"] = "timeout"
    r.update(solver_s=round(time.monotonic()-started, 4), log_sha=sha(d / "nusmv.log"),
             request_sha=sha(d / "query.txt"))
    raw = (d / "nusmv.log").read_text().replace("NuSMV > ", "")
    if r["rc"] != 0 or re.search("error:|type error|undefined identifier|aborting|cannot assign|not well typed", raw, re.I):
        return r
    markers = ["SEED", "PICKED"] + [tag + k for k in qs for tag in ("LEFT_", "RIGHT_")] + ["COMPLETE"]
    if re.findall(r"^(SEED|PICKED|LEFT_\w+|RIGHT_\w+|COMPLETE) *$", raw, re.M) != markers:
        return r
    if not re.search(r"^SEED *$.*?-> State: 1\.1 <-.*?^PICKED *$", raw, re.M | re.S):
        return r
    answers = {}
    for key in qs:
        block = re.search(rf"^LEFT_{key} *$(.*?)^RIGHT_{key} *$", raw, re.M | re.S)[1]
        specs = re.findall(r"^-- specification (.+?)\s+is (true|false) *$", block, re.M)
        if len(specs) != 1 or (key in FLAGS and specs[0][0] != "AG !" + key):
            return r
        answers[key] = specs[0][1] == "false"
    if raw.count("-- specification ") == len(qs):
        r["answers"] = answers
    return r


def main(base):
    if not __debug__:
        raise ValueError("Requires assertions")
    pins = read(HERE.parent / "historical/versions.json")["inputs"]
    for filename in ("input-sha256.txt", "results-68.tsv"):
        assert sha(BUNDLE / filename) == pins[filename]
    for line in (BUNDLE / "input-sha256.txt").read_text().splitlines():
        digest, name = line.split(None, 1)
        assert sha(BUNDLE / name) == digest
    rows = sorted(read(base / "captured/rows.json"), key=lambda r: GROUPS.index(r["group"]))
    old = list(csv.DictReader((BUNDLE / "results-68.tsv").open(), delimiter="\t"))
    assert len(rows) == len(old) == 68
    output = base / "rust"
    output.mkdir()
    for i, (r, ref) in enumerate(zip(rows, old), 1):
        idx = f"{i:02}"
        assert idx == ref["id"]
        src = BUNDLE / "cases" / idx
        files = [src / name for name in (src / "workflow-order.txt").read_text().splitlines()]
        assert len(files) == 2 and all(y.parent == src and r["files"][y.name] == sha(y) for y in files)
        d = output / idx
        result = check(base, d, files, read(src / "old-scenario.json"))
        result.update(id=idx, group=r["group"], variant=r["variant"], october=r["observed"],
                      previous={k: ref[k] == "reachable" for k in FLAGS}, original_run=r["run"])
        (d / "result.json").write_text(json.dumps(result, indent=2) + "\n")
        print(idx, r["variant"], result.get("rc"), result["answers"], flush=True)
    a = base / "old/.github/workflows"
    for n in range(1, 6):
        producer, = a.glob(f"artifact-a{5 if n == 5 else 1}-*-producer.yml")
        consumer, = a.glob(f"artifact-a{n}-*-consumer.yml")
        for label, scenario in scenarios(n):
            d = output / f"A{n}-{label}"
            result = check(base, d, [producer, consumer], scenario, n)
            (d / "result.json").write_text(json.dumps(result, indent=2) + "\n")
            print(d.name, result["answers"], flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
