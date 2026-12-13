"""Offline conversion checks and bounded replays for one pinned packet only."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "stage4/historical"))
from standard import FLAGS
from run import decode, sha, read

PIN = "ff1120c0bf124de1a32d4703f2d99f325012cd225d231b2dcf6970e7c56d638e"
SMV = Path(shutil.which("NuSMV")).resolve()
START = "read_model -i model.smv\n"
GATES = START + "go\necho FSM\ncheck_fsm\necho SEED\npick_state -v\necho PICKED\n"
END = "echo COMPLETE\nquit\n"
BAD = re.compile(r"TYPE ERROR|undefined identifier|error:|aborting|syntax error|cannot assign|not well typed|unknown command|must be", re.I)


def execute(d, tag, cmd, limit, stdin=None):
    start = time.monotonic()
    if stdin:
        (d / (tag + ".in")).write_text(stdin)
    with (d / (tag + ".out")).open("xb") as out, (d / (tag + ".err")).open("xb") as err:
        try:
            rc = subprocess.run(cmd, cwd=d, input=stdin, stdout=out, stderr=err,
                                text=True, timeout=limit).returncode
        except subprocess.TimeoutExpired:
            rc = "timeout"
    return dict(status=rc, ms=round(1000 * (time.monotonic() - start)), limit=limit)


def check(d, row, tag, script, seconds, keys=None):
    info = row[tag] = execute(d, tag, [SMV, "-dynamic", "-int"], seconds, script)
    if info["status"] != 0:
        return
    log = "\n".join((d / (tag + ext)).read_text(errors="replace") for ext in (".out", ".err"))
    if BAD.search(log) or log.count("COMPLETE") != 1:
        info["status"] = "invalid"
    elif keys is not None:
        answers = decode(log, keys)
        if answers is None:
            info["status"] = "invalid"
        elif keys:
            row["answers"] = answers


def packet(root):
    index = root / "index.json"
    if sha(index) != PIN:
        raise ValueError("unexpected packet")
    cases = {}
    for f in read(index):
        p = root / f["path"]
        if sha(p) != f["sha256"]:
            raise ValueError(p)
        cases.setdefault(f["case"] + "-" + f["version"], []).append(p)
    return cases


def evaluate(inputs, binary, out, seconds, extended=False, replay=None):
    def one(item):
        key, files = item
        d = out / key
        d.mkdir()
        paths = []
        for f in files:
            p = d / f.stem
            shutil.copyfile(f, p)
            paths.append("./" + p.name if key == "P02-frozen" else p.name)
        opts = ["--repository-visibility", "public", "--send-write-tokens", "false", "--trace-uses"]
        if extended or (replay and "--no-job-limit" in replay[key]["options"]):
            opts += ["--no-job-limit"]
        if key.startswith("cilium-"):
            opts += ["--cache-policy", "github-historical-2025"]
        row = dict(id=key, inputs=[sha(f) for f in files], options=opts)
        if replay and (opts != replay[key]["options"] or row["inputs"] != replay[key]["inputs"]):
            raise ValueError("changed inputs or options")
        row["compile"] = execute(d, "compile", [binary, "compile", *paths, *opts, "--output", "model.smv"], 60)
        if row["compile"]["status"] == 0:
            mapping = read(d / "model.smv.map.json")
            if replay and sha(d / "model.smv") != replay[key]["model"]:
                raise ValueError("model changed")
            row.update(model=sha(d / "model.smv"), objects=len(mapping["objects"]),
                       sites=len(mapping["use_sites"]), jobs=len(mapping["ir"]["jobs"]),
                       diagnostics=sorted(set(x["code"] for x in mapping["ir"]["diagnostics"])))
            check(d, row, "encode", START + "flatten_hierarchy\nencode_variables\n" + END, seconds)
            if row["encode"]["status"] == 0:
                keys = [] if key.endswith("-frozen") else FLAGS
                check(d, row, "fsm", GATES + END, seconds, [])
                if row["fsm"]["status"] == 0 and keys:
                    queries = "".join(f'echo LEFT_{k}\ncheck_ctlspec -p "AG !({k})"\necho RIGHT_{k}\n' for k in keys)
                    check(d, row, "query", GATES + queries + END, seconds, keys)
        print(key, [(k, v["status"]) for k, v in row.items() if isinstance(v, dict) and "status" in v], flush=True)
        (d / "run.json").write_text(json.dumps(row, indent=2) + "\n")
        return row

    out.mkdir()
    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = list(pool.map(one, inputs.items()))
    results = dict(binary=sha(binary), nusmv=sha(SMV), packet=PIN, rows=rows)
    (out / "runs.json").write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    packet_dir, compiler, output = map(Path, sys.argv[1:4])
    inputs = packet(packet_dir)
    limit = int(sys.argv[4])
    replay = None
    more = len(sys.argv) > 5 and sys.argv[5] == "extended"
    if more:
        inputs = {k: inputs[k] for k in ("P02-frozen", "P06-frozen", "P09-frozen")}
    elif len(sys.argv) > 5:
        previous = read(Path(sys.argv[5]))
        if previous["packet"] != PIN or previous["binary"] != sha(compiler) or previous["nusmv"] != sha(SMV):
            raise ValueError("retry binary or packet mismatch")
        replay = {r["id"]: r for r in previous["rows"]
                  if any(r.get(k, {}).get("status") == "timeout" for k in ("encode", "fsm", "query"))}
        inputs = {key: inputs[key] for key in replay}
        if not inputs:
            raise ValueError("no timeouts")
    evaluate(inputs, compiler.resolve(), output.resolve(), limit, more, replay)
