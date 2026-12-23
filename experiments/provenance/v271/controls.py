"""Check trigger binding, receiver outcome, repository assumptions and permissions."""

import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v253"))
from choices import encode, require, sample, sha
from multi253 import dump, parse, read, run


def fixture(
    second=False,
    partial=False,
    src="topic",
    dst="topic",
    push=False,
    token=True,
    repo="",
    access="write",
    default=False,
    collection=False,
    version="v4",
    unscoped=False,
):
    data = sample("ok", "ok", "all", "either", 0, True, False)
    cfg = read(data["settings.json"])
    reader = data.pop("reader.yml").decode()
    if not second:
        del data["source1.yml"]
        del cfg["runs"][1]
        if not partial:
            reader = reader.replace("[Alpha, Beta]", "[Alpha]")
    reporter = len(cfg["runs"]) - 1
    cfg["trace_run_pair"] = [0, reporter]
    cfg["repository_default_write"] = default
    if src is None:
        del cfg["runs"][0]["head_branch"]
    else:
        cfg["runs"][0]["head_branch"] = src
    if second:
        cfg["runs"][1]["head_branch"] = "other"
    receiver = cfg["runs"][-1]
    receiver["run"] = f"run{reporter}"
    if dst is None:
        del receiver["head_branch"]
    else:
        receiver["head_branch"] = dst
    if push:
        reader = reader.replace("on:\n", "on:\n  push:\n")
        receiver["event"] = "push"
        receiver["base_branch"] = "main"
        receiver["head_branch"] = "main"
    if unscoped or collection:
        del cfg["denied_artifact_route"]
    if collection:
        reader = reader.replace("name: parcel", "pattern: 'parcel*'")
    reader = reader.replace(
        "actions/download-artifact@v4", "actions/download-artifact@" + version
    )
    if repo:
        reader = reader.replace(
            "          path: inbox",
            "          repository: " + repo + "\n          path: inbox",
        )
    if not token:
        reader = reader.replace("          github-token: ${{ github.token }}\n", "")
    if access != "write":
        reader = reader.replace(
            "permissions: {actions: read, contents: write}\n",
            {
                "read": "permissions: {actions: read, contents: read}\n",
                "contents": "permissions: {contents: write}\n",
                "omitted": "",
            }[access],
        )
    data.update({"reader.yml": reader.encode(), "settings.json": encode(cfg)})
    return data


def inputs():
    out = {}
    for second in (False, True):
        for src, dst in [
            ("topic", "topic"),
            ("topic", "main"),
            ("topic", None),
            (None, "main"),
            (None, None),
        ]:
            out[f"head-{1 + second}-{src}-{dst}"] = fixture(
                second=second, src=src, dst=dst
            )
    for name, repo in [
        ("self", "${{ github.repository }}"),
        ("literal", "synthetic/other"),
        ("expression", "${{ inputs.destination }}"),
    ]:
        out["repo-" + name] = fixture(repo=repo)
        out["repo-unscoped-" + name] = fixture(repo=repo, unscoped=True)
    for event in ("push", "workflow_run"):
        for version in ("v4", "v8"):
            for coll in (False, True):
                out[f"event-{event}-{version}-{'group' if coll else 'single'}"] = (
                    fixture(push=event == "push", collection=coll, version=version)
                )
    out["partial"] = fixture(partial=True)
    out["both"] = fixture(second=True)
    for access in ("omitted", "contents", "read", "write"):
        for default in (False, True):
            out[f"permission-{access}-{int(default)}"] = fixture(
                access=access, default=default
            )
    return out


def design():
    return {k: {n: sha(y) for n, y in files.items()} for k, files in inputs().items()}


def atom(t):
    return "v" + t.encode().hex()


def trial(d, b, y, audit):
    cmd = [
        str(b),
        "compile",
        *[k for k in y if k.endswith(".yml")],
        "--scenario",
        "settings.json",
        "--output",
        "pair.smv",
    ]

    def call(tag, args):
        p = d / (tag + ".json")
        log = d / (tag + ".log")
        if not audit:
            r = run(args, d, tag)
            dump(p, {**r, "log": sha(log.read_bytes())})
        r = read(p.read_bytes())
        require(r["cmd"] == args and r["log"] == sha(log.read_bytes()), tag)
        return r["code"], log.read_text(errors="replace")

    if not audit:
        d.mkdir()
        for n, f in y.items():
            (d / n).write_bytes(f)
    require(all((d / n).read_bytes() == f for n, f in y.items()), "inputs")
    rc, log = call("compile", cmd)
    if rc:
        return {
            "status": "rejected" if type(rc) is int and rc > 0 else "error",
            "reason": log.splitlines()[0][:300],
        }
    raw = (d / "pair.smv").read_bytes()
    m = read((d / "pair.smv.map.json").read_bytes())
    cfg = read(y["settings.json"])
    j = cfg["trace_run_pair"][1]
    require(m["ir"]["jobs"][j]["id"] == "receive", "job")
    name = (
        "denied_artifact_restored"
        if "denied_artifact_route" in cfg
        else "pr_object_restored"
    )
    defs = {
        "received": name,
        "write": name + "_contents_write",
        "succeeded": f"outcome_j{j}_s0 = {atom('success')}",
        "failed": f"outcome_j{j}_s0 = {atom('failure')}",
        "done": f"pc_j{j} in {{done,failed,skipped,cancelled}}",
        "phantom": "t271_succeeded & !t271_received",
        "saved": "object_0 & object_0_untrusted",
    }
    if j == 1:
        defs.update(
            mismatch=f"(event_r1 = {atom('workflow_run')}) & (head_branch_r0 != head_branch_r1)"
        )
    body, sep, footer = raw.partition(b"CTLSPEC NAME ")
    require(
        sep and all(s.startswith(sep) for s in (sep + footer).splitlines()), "footer"
    )
    props = {k: "AG !t271_" + k for k in defs}
    txt = (
        body
        + (
            "DEFINE\n"
            + "".join(f"  t271_{k} := ({v});\n" for k, v in defs.items())
            + "CTLSPEC FALSE;\n"
            + "".join(f"CTLSPEC {q};\n" for q in props.values())
        ).encode()
    )
    path = d / "query.smv"
    if not audit:
        path.write_bytes(txt)
    require(path.read_bytes() == txt, "query")
    rc, log = call("check", ["NuSMV", "-ctt", "-dynamic", "-dcx", "query.smv"])
    result = {
        "model": sha(raw),
        "query": sha(txt),
        "raw": sha(log.encode()),
        "diagnostics": sorted({e["code"] for e in m["ir"]["diagnostics"]}),
    }
    if rc != 0:
        return {**result, "status": "error", "reason": log[-280:]}
    if (
        "-- specification FALSE  is true" in log
        or "-- specification FALSE is true" in log
    ):
        return {**result, "status": "empty"}
    try:
        answers, _ = parse(log, {"properties": props})
        return {**result, "status": "measured", "answers": answers}
    except (KeyError, ValueError) as e:
        return {**result, "status": "error", "reason": str(e) + log[-200:]}


def main(d, b, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    y = inputs()
    if not audit:
        d.mkdir()

    def stamp():
        return {
            "binary": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        }

    before = stamp()
    with ThreadPoolExecutor(5) as pool:
        rows = dict(
            zip(y, pool.map(lambda k: trial(d / k, b, y[k], audit), y), strict=True)
        )
    out = {"meta": before, "design": sha(encode(design())), "rows": rows}
    if not audit:
        dump(d / "results.json", out)
    require(
        before == stamp() and read((d / "results.json").read_bytes()) == out, "audit"
    )
    print(out["design"], Counter(r["status"] for r in rows.values()))
    for k, r in rows.items():
        print(
            k,
            r["status"],
            r.get("reason", ""),
            ",".join(t for t, v in r.get("answers", {}).items() if v),
        )


if __name__ == "__main__":
    if len(sys.argv) == 1:
        print(len(inputs()), sha(encode(design())))
    else:
        main(Path(sys.argv[1]), Path(sys.argv[2]).resolve(), "--audit" in sys.argv)
