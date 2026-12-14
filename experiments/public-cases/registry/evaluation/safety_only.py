"""Direct CTL replay on the 20 frozen offline models. No totality or state counting."""
from concurrent.futures import ThreadPoolExecutor
import csv
from pathlib import Path
import re
import shutil
import sys

from xeon import BAD, FLAGS, SMV, read, run, save, sha

KEYS = FLAGS[-2:]
LIMIT = 43200
HERE = Path(__file__).resolve().parent


def request():
    lines = ["read_model -i model.smv", "flatten_hierarchy", "encode_variables",
             "echo ENCODED", "go", "echo BUILT", "print_usage", "echo SEED",
             "pick_state -v", "echo PICKED"]
    for k in KEYS:
        lines += ["echo LEFT_" + k, f'check_ctlspec -p "AG !({k})"', "echo RIGHT_" + k]
    return "\n".join(lines + ["echo COMPLETE", "quit", ""])


def decode(text, keys=KEYS):
    clean = text.replace("NuSMV > ", "")
    marks = ["ENCODED", "BUILT", "SEED", "PICKED"]
    for k in keys:
        marks.extend(["LEFT_" + k, "RIGHT_" + k])
    actual = re.findall(r"^(ENCODED|BUILT|SEED|PICKED|LEFT_\w+|RIGHT_\w+|COMPLETE) *$", clean, re.M)
    if BAD.search(clean) or actual != marks + ["COMPLETE"]:
        return None
    if not re.search(r"^SEED *$.*?-> State: 1\.1 <-.*?^PICKED *$", clean, re.M | re.S):
        return None
    if clean.count("-- specification ") != len(keys):
        return None
    ans = {}
    for k in keys:
        part = re.search(rf"^LEFT_{k} *$(.*?)^RIGHT_{k} *$", clean, re.M | re.S)[1]
        values = re.findall(rf"^-- specification AG !{k}\s+is (true|false) *$", part, re.M)
        if len(values) != 1:
            return None
        ans[k] = values[0] == "false"
    return ans


def solve(d, limit=LIMIT):
    proc = run(d, "nusmv", [SMV, "-dynamic", "-int"], limit, request())
    log = (d / "nusmv.log").read_text(errors="replace")
    answers = None if proc["rc"] or proc["timeout"] else decode(log)
    status = "timeout" if proc["timeout"] else "answered" if answers else "invalid"
    return dict(id=d.name, solver=proc, status=status, answers=answers, totality_checked=False,
                request_sha=sha(d / "request.txt"), model=sha(d / "model.smv"),
                log_sha=sha(d / "nusmv.log"), coverage="unknown-coverage")


def frozen(source):
    with (HERE / "xeon-results.csv").open() as f:
        frozen_rows = list(csv.DictReader(f))
    rows = {r["id"]: r for r in frozen_rows}
    plans = [read(p) for p in source.glob("slot?/work/plan.json")]
    files = sorted(source.glob("slot?/work/*/model.smv"))
    if len(plans) != 2 or len(files) != len(rows) or len(rows) != 20 or len(frozen_rows) != 20:
        raise ValueError("incomplete frozen input set")
    if {p["solver"] for p in plans} != {sha(SMV)} or {f.parent.name for f in files} != set(rows):
        raise ValueError("solver or inputs changed")
    for f in files:
        if sha(f) != rows[f.parent.name]["model_sha256"]:
            raise ValueError(f.name)
    return rows, files


def main(source, out):
    rows, files = frozen(source)
    out.mkdir()
    save(out / "plan.json", dict(models={k: r["model_sha256"] for k, r in rows.items()},
                                 keys=KEYS, request=request(), limit=LIMIT,
                                 script=sha(Path(__file__)), solver=sha(SMV)))

    def one(f):
        k = f.parent.name
        d = out / k
        d.mkdir()
        shutil.copyfile(f, d / "model.smv")
        result = solve(d)
        if result["model"] != rows[k]["model_sha256"]:
            raise ValueError(k)
        if rows[k]["verification"] == "answered":
            result["same_as_full"] = result["answers"] == {q: rows[k][q] == "True" for q in KEYS}
        save(d / "run.json", result)
        print(k, result["status"], result["solver"]["wall_s"], flush=True)
        return result

    with ThreadPoolExecutor(max_workers=len(files)) as pool:
        results = list(pool.map(one, files))
    save(out / "end.json", {r["id"]: r["status"] for r in results})


if __name__ == "__main__":
    main(*(Path(x).resolve() for x in sys.argv[1:]))
