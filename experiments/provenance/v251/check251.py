"""Treat the selected site and the historical receipt as distinct audit obligations."""

import resource
import shutil
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from identity251 import V, encode, generate, plan, require, sha

sys.path.insert(0, str(V / "v248"))
from check248 import DENIED, PUBLIC, bits, build_cmd, dump, parse, read, run
from trace165 import decode, step

PLAN = "81bbc0d1d09bd7a853ee6601b39e9a8742390ccffeafcfee3478b9eadd57b185"
MODES = ["position", "tracked", "id"]


def target(r, mode):
    seq = {"position": [1, 0], "tracked": r["index"], "id": ["publish", "inspect"]}[
        mode
    ]
    return {
        "name": "parcel",
        "from_job": "send",
        "from_step": seq[0],
        "to_job": "receive",
        "to_step": seq[1],
    }


def run_trial(d, b, k, r, mode, audit):
    y = generate(*r["args"])
    require({n: sha(v) for n, v in y.items()} == r["hashes"], "fixture")
    rule = target(r, mode)
    m_cfg = read(y["settings.json"])
    m_cfg["denied_artifact_route"] = rule
    y["settings.json"] = encode(m_cfg)
    comp = build_cmd(b)
    cmd = ["NuSMV", "-ctt", "-dynamic", "probe.smv"]
    path = d / (k + "-" + mode + ".zip")
    if not audit:
        with tempfile.TemporaryDirectory(dir=d) as tmp:
            wd = Path(tmp)
            for name, v in y.items():
                (wd / name).write_bytes(v)
            c = run(comp, wd, "compile")
            require(
                c["code"] == 0,
                (k, mode, "compile", (wd / "compile.log").read_text()[:130]),
            )
            (wd / "probe.smv").write_bytes(
                (wd / "pair.smv").read_bytes() + b"CTLSPEC FALSE;\n"
            )
            dump(wd / "calls.json", [c, run(cmd, wd, "ctl")])
            with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED) as z:
                for f in sorted(wd.iterdir()):
                    z.write(f, f.name)
    with zipfile.ZipFile(path) as z:
        require(
            len(set(z.namelist())) == len(z.namelist())
            and all(z.read(n) == v for n, v in y.items()),
            "archive",
        )
        c, a = read(z.read("calls.json"))
        require(c["cmd"] == comp and c["code"] == 0 and a["cmd"] == cmd, "commands")
        raw = z.read("pair.smv")
        require(raw + b"CTLSPEC FALSE;\n" == z.read("probe.smv"), "probe")
        m = read(z.read("pair.smv.map.json"))
        log = z.read("ctl.log")
    q = m["run_pair"]["denied_artifact_route"]
    i, j = [1, 0] if mode == "position" else r["index"]
    require(m["primary_property"] == DENIED[1] and q["rule"] == rule, "rule")
    require(
        [x["code"] for x in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "scope",
    )
    require(
        q["source"] == f"source.yml:jobs.send.steps[{i}]"
        and q["receiver"] == f"reader.yml:jobs.receive.steps[{j}]",
        "step",
    )
    require(
        q["history"] == m["run_pair"]["object_restorations"][q["received"]], "history"
    )
    [o] = [o for o in m["objects"] if o["id"] == q["object"]]
    [t] = [t for t in m["object_receipts"] if t["received"] == q["received"]]
    require(
        (o["job"], o["step"], t["job"], t["step"], t["object"])
        == (0, i, 1, j, q["object"]),
        "binding",
    )
    if mode != "position":
        require(
            m["ir"]["jobs"][0]["steps"][i]["id"] == "publish"
            and m["ir"]["jobs"][1]["steps"][j]["id"] == "inspect",
            "id",
        )
    result = {
        "model": sha(raw),
        "log": sha(log),
        "slot": [i, j],
        "id": [q["object"], q["received"]],
    }
    try:
        require(a["code"] == 0, "execution")
        answers, blocks = parse(log.decode(), m)
        obs = [answers[p] for p in DENIED]
        result.update(any=answers[PUBLIC[1]], values=bits(obs))
        if obs[1]:
            xs, us = decode(blocks[DENIED[1]])
            end = next(n for n, s in enumerate(xs) if s[q["history"]] == "TRUE")
            begin = next(n for n, s in enumerate(xs) if s[o["id"]] == "TRUE")
            step(xs, us, begin, 0, i)
            step(xs, us, end, 1, j)
            require(
                begin < end
                and xs[end - 1][o["id"] + "_untrusted"] == "TRUE"
                and xs[end][t["untrusted"]] == "TRUE",
                "actual",
            )
            require(
                int(us[end - 1][f"choice_j1_s{j}"]) == 1 + m["objects"].index(o),
                "chosen",
            )
            result["path"] = [begin, end]
    except (KeyError, StopIteration, ValueError) as ex:
        result["unknown"] = str(ex)
    return result


def main(d, b, audit, pilot):
    resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))
    ref = plan()
    require(sha(encode(ref)) == PLAN, "design")
    if pilot:
        ref = {
            k: r
            for k, r in ref.items()
            if k in ["0000000", "1111111", "1011110", "1101011"]
        }
    if not audit:
        d.mkdir()

    def tools():
        return {
            "binary": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        }

    meta = tools()

    def job(k):
        return {
            mode: run_trial(d, b.resolve(), k, ref[k], mode, audit) for mode in MODES
        }

    with ThreadPoolExecutor(10) as pool:
        rows = dict(zip(ref, pool.map(job, ref), strict=True))
    require(
        tools() == meta
        and {p.stem for p in d.glob("*.zip")}
        == {k + "-" + m for k in ref for m in MODES},
        "inventory",
    )
    data = {"rows": rows, "meta": meta, "registry": PLAN}
    if not audit:
        dump(d / "results.json", data)
    require(read((d / "results.json").read_bytes()) == data, "results")
    for mode in MODES:
        missing = [r[mode]["unknown"] for r in rows.values() if "unknown" in r[mode]]
        print(
            mode,
            "unknown",
            len(missing),
            missing[:1],
            "matched",
            sum(
                r[mode].get("values")
                == bits(ref[k]["position" if mode == "position" else "intended"])
                for k, r in rows.items()
            ),
        )
        if pilot:
            require(not missing, "pilot")


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
    )
