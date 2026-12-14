"""Recheck the fixed packet, site answers, and the order of events in individual witnesses."""
import csv
from pathlib import Path
import re
import sys

from boundary import CONTRACTS, HERE, decode, induction, packet, read, request, scenarios, sha, strengthen


def require(valid, context):
    if not valid:
        raise ValueError(str(context))


def witness(log, site, manifest):
    """Only for the three named two-job, one-object pairs. Inputs are for the following state."""
    obs = site["direct_artifact"]
    k = obs["privileged_symbol"]
    body = log.split("LEFT_" + k + " ")[1].split("RIGHT_" + k + " ")[0]
    parts = re.split(r"-> (State|Input): (\d+)\.(\d+) <-", body)
    states, inputs = [], [{}]
    for kind, trace, step, data in zip(parts[1::4], parts[2::4], parts[3::4], parts[4::4], strict=True):
        seq = states if kind == "State" else inputs
        require(trace == parts[2] and len(seq) + 1 == int(step), (k, step))
        require(len(inputs) == len(states) + (kind == "State"), (k, kind))
        seq.append({**(seq[-1] if seq else {}), **dict(re.findall(r"^    (\w+) = (\w+) *$", data, re.M))})
    require(len(states) == len(inputs) and len(states) >= 3 and states[0][k] == "FALSE", k)
    used = next(i for i,s in enumerate(states) if s[k] == "TRUE")
    before = states[used-1]
    tag = obs["tag"]
    member = obs["members"][before[tag]]
    m, = [m for m in manifest["members"] if m["presence"] == member]
    obj, = manifest["objects"]
    require(m["object"] == obj["id"] == "object_0" and site["job"] == 1, k)
    file = "file_j1_v" + site["file"].encode().hex()
    require(all(before[file+t] == "TRUE" for t in ("", "_untrusted", "_shared")), k)
    require(before["pc_j1"] == "s" + str(site["step"]) and inputs[used]["actor"] == "2", k)
    candidate = f'candidate_read_j1_s{site["step"]}_' + site["symbol"].split("_")[-1]
    require(inputs[used][candidate] == inputs[used]["may_read_j1"] == "TRUE", k)
    require(states[used][site["privileged_symbol"]] == "TRUE", k)
    restored = next(i for i,s in enumerate(states) if s[tag] != "0")
    saved = next(i for i,s in enumerate(states) if s[member] == "TRUE")
    require(0 < saved < restored < used and all(s[tag] == before[tag] for s in states[restored:used]), k)
    require(states[saved-1]["pc_j0"] == f's{obj["step"]}' and inputs[saved]["actor"] == "1", k)
    require(all(states[saved][v] == "TRUE" for v in (m["origin"], "object_0", "untrusted_saved")), k)
    pc = states[restored-1]["pc_j1"]
    require(inputs[restored]["actor"] == "2" and inputs[restored]["choice_j1_" + pc] == "1", k)
    step = manifest["ir"]["jobs"][1]["steps"][int(pc[1:])]
    download, = [op for op in step["operations"] if op["kind"] == "Download"]
    require(download["path"].rstrip("/") + "/" + m["relative_path"] == site["file"], k)
    require(states[restored]["privileged_untrusted_download"] == "TRUE", k)
    if any(a.get("relative") == m["relative_path"] for a in manifest.get("artifact_assumptions", [])):
        require(inputs[saved][member + "_fork_choice"] == states[saved]["fork_r0"] == "TRUE", k)
    return saved + 1, restored + 1, used + 1


def verify_log(d, tag, commands, parse):
    info = read(d / (tag + ".json"))
    log = d / (tag + ".log")
    req = d / (tag + ".in")
    require(info["status"] == 0 and info["sha"] == sha(log) and info["request"] == sha(req)
            and req.read_text() == commands, log)
    raw = log.read_text()
    a = parse(raw)
    require(a is not None and a == info["answers"], log)
    return raw, a


def scope(k, m, row, assumptions):
    """Reconstruct extra names and permission sites from the IR, independently of the table."""
    jobs = m["ir"]["jobs"]
    require(len(m["objects"]) == int(row["objects"]) and row["coverage"] == m["verdict"], k)
    selectors = [s["external_artifact_selector"] for j in jobs for s in j["steps"]
                 if "external_artifact_selector" in s]
    require(len(selectors) == int(row["selectors"]), k)
    require(row["events"] == ("|".join(sorted({s.get("event","omitted") for s in selectors})) or "NA"), k)
    require(int(row["branches"]) == len({s["branch"] for s in selectors if "branch" in s}), k)
    if k.rsplit("-",1)[0] not in CONTRACTS:
        return
    require(len(jobs) == 2, k)
    obj, = m["objects"]
    (si, op), = [(i, op) for i, step in enumerate(jobs[1]["steps"]) for op in step["operations"]
                 if op["kind"] == "Download"]
    require(op["upstream"] and op["authenticated"] and op["name"] == obj["name"], k)
    required = {site["file"].removeprefix("/workspace/") for site in m.get("use_sites", [])
                if site["job"] == 1 and site["step"] > si and site["kind"] == "candidate-module-read"
                and site["file"].startswith("/workspace/")}
    permissions = jobs[1]["permissions"]
    require(permissions is not None, k)
    _, up, down, relative = CONTRACTS[k.rsplit("-",1)[0]]
    require(required == ({relative} if relative else set()), k)
    require((down is None) == (permissions.get("actions") in ("read","write")), k)
    require((up is None or up == obj["step"]) and (down is None or down == si), k)
    require(all(a["name"] == obj["name"] for a in assumptions), k)


def audit(source, folder, csv_path):
    files = packet(source)
    plan = read(folder / "plan.json")
    require(plan["packet"] == sha(source / "index.json"), source)
    for p in ("boundary.py", "induction.py", "strengthen.py"):
        require(plan["scripts"][p] == sha(HERE / p), p)
    expected = [[k, mode, a] for k in sorted(files) for mode, a in scenarios(k.rsplit("-", 1)[0])]
    expected += [[k, "direct-"+mode, a] for k, mode, a in expected if k.rsplit("-",1)[0] in CONTRACTS]
    require(expected == plan["plan"] and len(expected) == 46, folder)
    rows = list(csv.DictReader((folder / "results.csv").open()))
    refs = {r["id"]: r for r in csv.DictReader((HERE / "induction-results.csv").open())}
    pins = {r["id"]: r["model_sha256"] for r in csv.DictReader((HERE / "xeon-results.csv").open())}
    answers, observations = {}, []
    checked = unchanged = strengthened = 0
    for (k, mode, assumptions), row in zip(expected, rows, strict=True):
        d = folder / (k + "." + mode)
        model = d / "model.smv"
        m = read(d / "model.smv.map.json")
        c = read(d / "compile.json")
        scope(k,m,row,assumptions)
        require(len(files[k]) == int(row["yaml"]) == len(m["ir"]["workflows"]), d)
        if assumptions:
            require(read(d / "scenario.json") == dict(artifact_assumptions=assumptions), d)
        flags = ["./" + p.stem for p in files[k]] + ["--repository-visibility", "public",
                 "--send-write-tokens", "false", "--no-job-limit", "--trace-uses", "--output", "model.smv"]
        if mode.startswith("direct-"):
            flags += ["--trace-artifact-origins"]
        if k.startswith("cilium-"):
            flags += ["--cache-policy", "github-historical-2025"]
        if assumptions:
            flags += ["--scenario", "scenario.json"]
        require(c["args"] == flags, d)
        require(row == {n: str(v) for n,v in read(d / "result.json").items()}, d)
        require(row["id"] == k and row["mode"] == mode and m.get("artifact_assumptions", []) == assumptions, d)
        require(c["mapping"] == sha(d / "model.smv.map.json") and sha(model) == c["model"] == row["model_sha256"], d)
        require(c["inputs"] == [sha(f) for f in files[k]] == [sha(d / f.stem) for f in files[k]], d)
        require((sha(model) == pins[k]) == (row["original_bytes"] == "True"), d)
        sites = [s for s in m.get("use_sites", []) if s["kind"].startswith("candidate-") and s["job"] == 1]
        keys = list(induction.KEYS)
        direct = mode.startswith("direct-")
        if k.rsplit("-",1)[0] in CONTRACTS:
            keys += ["untrusted_transfer", "privileged_untrusted_download"] + [s["privileged_symbol"] for s in sites]
        extra = [s["direct_artifact"]["privileged_symbol"] for s in sites] if direct else []
        keys += extra
        log, a = verify_log(d, "induction", request(keys), lambda raw: decode(raw, keys))
        if a[strengthen.TARGET] is None:
            proposals = strengthen.candidates(model.read_text())
            _, proofs = verify_log(d, "extra", strengthen.request(proposals), lambda raw: strengthen.decode(raw, proposals))
            require(any(set(r.values()) == {"proved"} for r in proofs), d)
            a[strengthen.TARGET] = False
            strengthened += 1
        require(None not in a.values(), d)
        checked += len(a)
        if mode == "base":
            require(all(row[j] == refs[k][j] for j in ("possible","explicit")), d)
            unchanged += int(row["original_bytes"] == "True")
        for label, key in zip(("explicit","possible","transfer","privileged_download"),
                              [*induction.KEYS,"untrusted_transfer","privileged_untrusted_download"],strict=True):
            require(row[label] == ("NA" if key not in a else "reachable" if a[key] else "unreachable"), d)
        for label, symbols in [("sites",[s["privileged_symbol"] for s in sites]),("direct",extra)]:
            text = "|".join(f'{s["step"]}:{s["kind"]}:' + ("reachable" if a[sym] else "unreachable")
                            for s,sym in zip(sites,symbols))
            require(row[label] == (text or "NA"), d)
        if not direct:
            answers[k,mode] = a
            continue
        prior = answers[k,mode.removeprefix("direct-")]
        require(prior == {sym:a[sym] for sym in a if sym not in extra}, d)
        if not extra:
            continue
        dual, b = verify_log(d, "dual", request(extra).replace("-a zigzag ","-a dual -s forward "),
                             lambda raw: decode(raw,extra))
        for site, sym in zip(sites,extra,strict=True):
            require(b[sym] == a[sym], d)
            seq = witness(log,site,m) if a[sym] else ("NA",)*3
            if b[sym]:
                witness(dual,site,m)
            observations.append(dict(id=k,mode=mode,step=site["step"],kind=site["kind"],file=site["file"],
                                     general=a[site["privileged_symbol"]], direct=a[sym], dual=b[sym],
                                     saved=seq[0],restored=seq[1],used=seq[2]))
    require(len(observations)==36, len(observations))
    with csv_path.open("x") as f:
        w = csv.DictWriter(f,observations[0],lineterminator="\n")
        w.writeheader()
        w.writerows(observations)
    print(dict(models=len(rows), unchanged=unchanged, checked=checked, strengthened=strengthened,
               direct=len(observations), positive=sum(x["direct"] for x in observations)))


if __name__ == "__main__":
    audit(*(Path(p).resolve() for p in sys.argv[1:]))
