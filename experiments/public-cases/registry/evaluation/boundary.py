"""Offline sensitivity checks on pinned input bytes. Never execute a workflow."""
from concurrent.futures import ThreadPoolExecutor
import csv
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

import induction
import strengthen
from check import packet, SMV
from xeon import read, save, sha

HERE = Path(__file__).resolve().parent
LIMIT = 43200
# (upstream name, upload index, download index, additional archive member)
CONTRACTS = {
    "rsshub": ("docker-image", 7, 4, "scripts/workflow/test-route/test.mjs"),
    "spire": ("assign-reviewer-review", 1, None, ".github/workflows/scripts/assign_reviewer_lib.js"),
    "attest": ("rebuilt-dist", None, 0, None),
}


def request(keys, depth=induction.BOUND):
    if not keys or len(set(keys)) != len(keys) or not all(re.fullmatch(r"\w+", k) for k in keys):
        raise ValueError("invalid invariant names")
    cmds = ["read_model -i model.smv", "go_bmc", "echo SEED",
            'check_invar_bmc_inc -a zigzag -k 1 -p "FALSE"', "echo PICKED"]
    for k in keys:
        cmds += [f"echo LEFT_{k}", f'check_invar_bmc_inc -a zigzag -k {depth} -p "!{k}"',
                 f"echo RIGHT_{k}"]
    return "\n".join(cmds + ["echo COMPLETE", "quit", ""])


def decode(log, keys, depth=induction.BOUND):
    """Require an initial state, explicit proofs or concrete counterexamples. Null means unknown."""
    clean = log.replace("NuSMV > ", "")
    expected = ["SEED", "PICKED"] + [s+k for k in keys for s in ("LEFT_", "RIGHT_")] + ["COMPLETE"]
    markers = re.findall(r"^(SEED|PICKED|LEFT_\w+|RIGHT_\w+|COMPLETE) *$", clean, re.M)
    if markers != expected or induction.BAD.search(clean) or re.search(r"not built|cannot build|fatal error", clean, re.I):
        return None
    seed = re.search(r"^SEED *$(.*?)^PICKED *$", clean, re.M | re.S)[1]
    if not re.search(r"^-- invariant FALSE +is false *$", seed, re.M) or "-> State: 1.1 <-" not in seed:
        return None
    answers = {}
    for key in keys:
        block = re.search(rf"^LEFT_{key} *$(.*?)^RIGHT_{key} *$", clean, re.M | re.S)[1]
        results = re.findall(rf"^-- invariant !{key} +is (true|false) *$", block, re.M)
        states = re.findall(r"-> State: \d+\.(\d+) <-", block)
        if not results and not states and re.search(
                rf"^-- no proof or counterexample found with bound {depth} *$", block, re.M):
            answers[key] = None
        elif results == ["true"] and not states:
            answers[key] = False
        elif results == ["false"] and states and states[0] == "1" and re.search(
                rf"^ +{key} = TRUE *$", block, re.M):
            answers[key] = True
        else:
            return None
    if clean.count("-- invariant ") != 1 + sum(v is not None for v in answers.values()):
        return None
    return answers


def scenarios(key):
    yield "base", []
    if key not in CONTRACTS:
        return
    name, upload, download, relative = CONTRACTS[key]
    grant = [dict(kind="upstream_read", job=1, step=download, name=name)] if download is not None else []
    extra = [dict(kind="fork_member", job=0, step=upload, name=name, relative=relative)] if relative else []
    if grant:
        yield "read", grant
    if extra:
        yield "extra", extra
    if grant and extra:
        yield "both", grant + extra


def solve(d, tag, request, parse):
    (d / (tag + ".in")).write_text(request)
    log = d / (tag + ".log")
    start = time.monotonic()
    with log.open("xb") as f:
        try:
            proc = subprocess.run([SMV, "-int"], cwd=d, input=request.encode(), timeout=LIMIT,
                                  stdout=f, stderr=subprocess.STDOUT)
            status = proc.returncode
        except subprocess.TimeoutExpired:
            status = "timeout"
    info = dict(status=status, seconds=round(time.monotonic()-start, 3),
                sha=sha(log), request=sha(d / (tag + ".in")))
    if status == 0:
        info["answers"] = parse(log.read_text(errors="replace"))
        if info["answers"] is None:
            raise ValueError(f"rejected log {log}")
    save(d / (tag + ".json"), info)
    return info.get("answers")


def measure(binary, files, key, mode, assumptions, d, pin):
    d.mkdir()
    args = []
    for f in files:
        dest = d / f.stem
        if dest.exists():
            raise ValueError(dest)
        shutil.copyfile(f, dest)
        if sha(dest) != sha(f):
            raise ValueError(dest)
        args.append("./" + dest.name)
    args += ["--repository-visibility", "public", "--send-write-tokens", "false",
             "--no-job-limit", "--trace-uses", "--output", "model.smv"]
    pair = key.rsplit("-", 1)[0]
    if pair in CONTRACTS and mode.startswith("direct-"):
        args += ["--trace-artifact-origins"]
    if key.startswith("cilium-"):
        args += ["--cache-policy", "github-historical-2025"]
    if assumptions:
        save(d / "scenario.json", dict(artifact_assumptions=assumptions))
        args += ["--scenario", "scenario.json"]
    start = time.monotonic()
    with (d / "compile.log").open("xb") as log:
        subprocess.run([binary, "compile", *args], cwd=d, stdout=log, stderr=subprocess.STDOUT, check=True)
    model = d / "model.smv"
    m = read(d / "model.smv.map.json")
    if m.get("artifact_assumptions", []) != assumptions or len(m["ir"]["workflows"]) != len(files):
        raise ValueError(d)
    save(d / "compile.json", dict(args=args, mapping=sha(d / "model.smv.map.json"), inputs=[sha(p) for p in files], model=sha(model),
                                  seconds=round(time.monotonic()-start, 3)))
    sites = [s for s in m.get("use_sites", []) if s["kind"].startswith("candidate-") and s["job"] == 1]
    keys = list(induction.KEYS)
    if pair in CONTRACTS:
        keys += ["untrusted_transfer", "privileged_untrusted_download"]
        keys.extend(s["privileged_symbol"] for s in sites)
        if mode.startswith("direct-"):
            keys.extend(s["direct_artifact"]["privileged_symbol"] for s in sites)
    answers = solve(d, "induction", request(keys),
                    lambda log: decode(log, keys))
    ans = answers or dict.fromkeys(keys)
    if mode.startswith("direct-") and sites:
        direct = [s["direct_artifact"]["privileged_symbol"] for s in sites]
        dual = solve(d, "dual", request(direct).replace("-a zigzag ", "-a dual -s forward "),
                     lambda log: decode(log, direct))
        if dual and any(ans[k] is not None and v is not None and ans[k] != v for k, v in dual.items()):
            raise ValueError(f"contradiction {d}")
    target = strengthen.TARGET
    if answers and ans[target] is None:
        extra = strengthen.candidates(model.read_text())
        if extra:
            rows = solve(d, "extra", strengthen.request(extra), lambda log: strengthen.decode(log, extra))
            if rows and any(set(row.values()) == {"proved"} for row in rows):
                ans[target] = False

    def label(k):
        return {None: "unknown", True: "reachable", False: "unreachable"}[ans[k]] if k in ans else "NA"

    sources = [s["external_artifact_selector"] for j in m["ir"]["jobs"] for s in j["steps"]
               if "external_artifact_selector" in s]
    save(d / "selectors.json", sources)
    row = dict(id=key, mode=mode, yaml=len(files), objects=len(m["objects"]), coverage=m["verdict"],
               explicit=label(induction.KEYS[0]), possible=label(target),
               transfer=label("untrusted_transfer"), privileged_download=label("privileged_untrusted_download"),
               sites="|".join(f'{s["step"]}:{s["kind"]}:{label(s["privileged_symbol"])}' for s in sites) or "NA",
               direct="|".join(f'{s["step"]}:{s["kind"]}:{label(s["direct_artifact"]["privileged_symbol"])}'
                               for s in sites if "direct_artifact" in s) or "NA",
               selectors=len(sources), events="|".join(sorted({s.get("event", "omitted") for s in sources})) or "NA",
               branches=len({s["branch"] for s in sources if "branch" in s}),
               original_bytes=sha(model) == pin, model_sha256=sha(model))
    save(d / "result.json", row)
    print(key, mode, row["possible"], row["transfer"], row["direct"], flush=True)
    return row


def main(binary, source, out):
    cases = packet(source)
    with (HERE / "xeon-results.csv").open() as f:
        pins = {r["id"]: r["model_sha256"] for r in csv.DictReader(f)}
    if len(cases) != 20 or pins.keys() != cases.keys():
        raise ValueError("input set")
    out.mkdir()
    plan = [(k, mode, a) for k in sorted(cases) for mode, a in scenarios(k.rsplit("-", 1)[0])]
    plan += [(k, "direct-" + mode, a) for k, mode, a in plan if k.rsplit("-", 1)[0] in CONTRACTS]
    save(out / "plan.json", dict(plan=plan, binary=sha(binary), solver=sha(SMV), packet=sha(source / "index.json"),
                                 scripts={p: sha(HERE / p) for p in ("boundary.py","induction.py","strengthen.py")}))
    def trial(item):
        k, mode, a = item
        return measure(binary, cases[k], k, mode, a, out / (k + "." + mode), pins[k])
    with ThreadPoolExecutor(max_workers=len(plan)) as pool:
        rows = list(pool.map(trial, plan))
    with (out / "results.csv").open("x") as f:
        w = csv.DictWriter(f, rows[0], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main(*(Path(p).resolve() for p in sys.argv[1:]))
