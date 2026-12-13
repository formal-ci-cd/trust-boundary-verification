"""One offline Linux worker for the frozen registry. All raw data stay in the run directory."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import time

from check import BAD, FLAGS, PIN, SMV, decode, packet, read

HERE = Path(__file__).resolve().parent
STAGES = ("ENCODED", "BUILT", "FSM", "SEED", "PICKED", "COMPLETE", "COUNTED")


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def save(p, data):
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(p)


def size(model):
    """Cartesian product of VAR and FROZENVAR domains, before constraints. IVARs are inputs."""
    counts = dict(VAR=0, FROZENVAR=0, IVAR=0)
    product, section = 1, None
    for line in model.read_text().splitlines():
        if not line.startswith(" "):
            section = line if line in counts else None
            continue
        if not section:
            continue
        match = re.fullmatch(r"\s*\w+\s*:\s*(.*);", line)
        if not match:
            raise ValueError("unsupported declaration")
        domain = match[1]
        if domain == "boolean":
            n = 2
        elif domain.startswith("{") and domain.endswith("}"):
            n = len(domain.split(","))
        elif interval := re.fullmatch(r"(-?\d+)\.\.(-?\d+)", domain):
            n = int(interval[2]) - int(interval[1]) + 1
        else:
            raise ValueError("unsupported domain")
        counts[section] += 1
        if section != "IVAR":
            product *= n
    if not counts["VAR"] or product <= 0:
        raise ValueError("empty model")
    return dict(variables=counts, log2_upper=math.log2(product), upper=str(product) if product.bit_length() < 13000 else None)


def script(keys):
    cmds = ["read_model -i model.smv", "flatten_hierarchy", "encode_variables",
            "echo ENCODED", "go", "echo BUILT", "print_usage", "echo FSM",
            "check_fsm", "echo SEED", "pick_state -v", "echo PICKED"]
    for k in keys:
        if not re.fullmatch(r"\w+", k):
            raise ValueError(k)
        cmds.extend([f"echo LEFT_{k}", f'check_ctlspec -p "AG !({k})"', f"echo RIGHT_{k}"])
    return "\n".join(cmds + ["echo COMPLETE", "print_usage", "print_reachable_states", "echo COUNTED", "quit", ""])


def summarize(text, keys, stop):
    text = text.replace("NuSMV > ", "")
    marks = re.findall(r"^(ENCODED|BUILT|FSM|SEED|PICKED|COMPLETE|COUNTED) *$", text, re.M)
    result = dict(last_marker=marks[-1] if marks else None, verification=stop or "invalid",
                  bdd_samples=[int(x) for x in re.findall(r"BDD nodes allocated:\s*(\d+)", text)],
                  count_status=stop or "unknown", reachable=None)
    boundary = re.search(r"^COMPLETE *$", text, re.M)
    if not boundary or marks[:6] != list(STAGES[:6]) or marks.count("COMPLETE") != 1:
        return result
    prefix = text[:boundary.end()]
    if BAD.search(prefix) or stop not in (None, "timeout"):
        return result
    answers = decode(prefix, keys)
    specs = re.findall(r"^-- specification (.*?)\s+is (?:true|false)\s*$", prefix, re.M)
    if answers is None or [s.strip() for s in specs] != ["AG !" + k for k in keys]:
        return result
    result.update(verification="answered" if keys else "fsm-only", answers=answers)
    tail = text[boundary.end():]
    counts = re.findall(r"^reachable states:\s*(\S+) .*?out of (\S+)", tail, re.M)
    if not stop and marks == list(STAGES) and not BAD.search(tail) and len(counts) == 1:
        result.update(count_status="reported", reachable=counts[0][0], nusmv_total=counts[0][1])
    return result


def memory(pid):
    try:
        text = Path(f"/proc/{pid}/status").read_text()
    except (FileNotFoundError, ProcessLookupError):
        return {}
    return {k: int(v) for k, v in re.findall(r"^(VmRSS|VmHWM|VmSwap):\s*(\d+)", text, re.M)}


def run(d, phase, cmd, limit=None, request=None):
    """Reap exactly this Linux child. Save progress even if the container is stopped."""
    start = time.monotonic()
    if request:
        (d / "request.txt").write_text(request)
    log = d / (phase + ".log")
    with log.open("xb") as output, (d / "telemetry.jsonl").open("a") as samples, \
            (d / "request.txt" if request else Path(os.devnull)).open("rb") as inp:
        child = subprocess.Popen(cmd, stdin=inp, cwd=d, stdout=output, stderr=subprocess.STDOUT,
                                 start_new_session=True)
        next_tick, offset, last, elapsed_marks = 0, 0, "", {}
        timed_out, peak, observations = False, 0, 0
        with log.open("rb") as stream:
            while True:
                pid, status, usage = os.wait4(child.pid, os.WNOHANG)
                elapsed = time.monotonic() - start
                fragment = stream.read().decode(errors="replace")
                if fragment:
                    for mark in re.findall(r"(?:^|> )([A-Z]+|(?:LEFT|RIGHT)_\w+) *$", last + fragment, re.M):
                        if mark in STAGES or mark.startswith(("LEFT_", "RIGHT_")):
                            elapsed_marks.setdefault(mark, round(elapsed, 3))
                    last = (last + fragment)[-128:]
                    offset = stream.tell()
                if pid:
                    child.returncode = os.waitstatus_to_exitcode(status)
                    break
                # wait4 can include a pre-exec high-water mark. Sample the executable
                # itself until it exits. A fast child may finish between observations.
                if elapsed >= .005:
                    status_mem = memory(child.pid)
                    if "VmHWM" in status_mem:
                        observations += 1
                        peak = max(peak, status_mem["VmHWM"])
                else:
                    status_mem = {}
                if elapsed >= next_tick:
                    sample = dict(phase=phase, seconds=round(elapsed, 2), unix=time.time(),
                                  last=next(reversed(elapsed_marks), None), bytes=offset,
                                  memory_kib=status_mem, sampled_peak_kib=peak or None)
                    save(d / "progress.json", sample)
                    samples.write(json.dumps(sample) + "\n")
                    samples.flush()
                    next_tick = elapsed + (1 if elapsed < 60 else 15)
                if limit and elapsed >= limit and not timed_out:
                    timed_out = True
                    try:
                        os.killpg(child.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                delay = .01 if elapsed < 2 else (.1 if elapsed < 60 else 1)
                time.sleep(min(delay, max(.01, limit - elapsed)) if limit else delay)
    return dict(rc=child.returncode, timeout=timed_out, wall_s=round(elapsed, 3),
                wait4_maxrss_kib=usage.ru_maxrss, sampled_peak_kib=peak or None, samples=observations,
                user_s=usage.ru_utime, system_s=usage.ru_stime, observed_s=elapsed_marks)


def one(key, files, binary, d, limit):
    d.mkdir()
    paths = []
    for f in files:
        shutil.copyfile(f, d / f.stem)
        paths.append("./" + f.stem)
    args = ["--repository-visibility", "public", "--send-write-tokens", "false",
            "--no-job-limit", "--trace-uses"]
    if key.startswith("cilium-"):
        args += ["--cache-policy", "github-historical-2025"]
    row = dict(id=key, inputs=[sha(f) for f in files], options=args, limit=limit, verification="compile-error")
    row["compile"] = run(d, "compile", [binary, "compile", *paths, *args, "--output", "model.smv"])
    if row["compile"]["rc"]:
        return row
    model = d / "model.smv"
    m = read(d / "model.smv.map.json")
    if len(m["ir"]["workflows"]) != len(files):
        raise ValueError("workflow count")
    sites = {s["privileged_symbol"]: s["kind"] for s in m["use_sites"] if s["kind"].startswith("candidate-")}
    keys = [] if key.endswith("-frozen") else list(FLAGS) + list(sites)
    row.update(model=sha(model), bytes=model.stat().st_size, jobs=len(m["ir"]["jobs"]),
               steps=sum(len(j["steps"]) for j in m["ir"]["jobs"]), objects=len(m["objects"]),
               members=len(m["members"]), coverage=m["verdict"], sites=sites,
               diagnostics=sorted({i["code"] for i in m["ir"]["diagnostics"]}), **size(model))
    save(d / "compiled.json", row)
    row["solver"] = run(d, "nusmv", [SMV, "-dynamic", "-int"], limit, script(keys))
    result = row["solver"]
    stop = "timeout" if result["timeout"] else ("process-error" if result["rc"] else None)
    row.update(summarize((d / "nusmv.log").read_text(errors="replace"), keys, stop))
    row["request_sha"] = sha(d / "request.txt")
    row["log_sha"] = sha(d / "nusmv.log")
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("packet", type=Path)
    ap.add_argument("binary", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--seconds", type=int, required=True)
    ap.add_argument("--worker", type=int, choices=[0, 1], required=True)
    args = ap.parse_args()
    if not 1 <= args.seconds <= 43200:
        ap.error("1..43200 seconds per solver process")
    source = packet(args.packet)
    # Interleave short pairs first. Split the earlier ten timeouts five per worker.
    before = read(HERE / "results.json")["rows"]
    if set(source) != {r["id"] for r in before}:
        raise ValueError("id mismatch")
    todo = [r["id"] for slow in (False, True) for r in before if (r["fsm"] == "timeout") == slow][args.worker::2]
    out = args.output.resolve()
    out.mkdir()
    save(out / "plan.json", dict(keys=todo, limit=args.seconds, packet=PIN, binary=sha(args.binary),
                                 solver=sha(SMV), runner=sha(Path(__file__)), started=time.time()))
    failed = []
    for key in todo:
        print(time.ctime(), "start", key, flush=True)
        d = out / key
        try:
            row = one(key, source[key], args.binary.resolve(), d, args.seconds)
        except Exception as exc:
            row = dict(id=key, verification="worker-error", detail=str(exc))
        if row["verification"] not in ("answered", "fsm-only", "timeout"):
            failed.append(key)
        save(d / "run.json", row)
        print(time.ctime(), key, row["verification"], flush=True)
    save(out / "end.json", dict(errors=failed, ended=time.time()))
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
