"""Transfer the prefix preceding the first failed download between paired models."""

import gzip
import shutil
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / v) for v in ("v483", "v410", "v264", "v427")]
import trial483 as src
from replay427 import normalize, replay, xml
from select410 import receipt
from traces264 import complete_log, completion, frames, preserves
from trial483 import TOOLS, encode, read, require, run_process, sha

NAME = "no_pr_artifact_boundary"
PILOT = ["A-0u-FD-ba-rw-1", "A-0u-FF-ba-rw-0"]
FAIL = "v" + b"failure".hex()
SUCCESS = "v" + b"success".hex()


def pairs():
    reg = src.registered()
    cases = {}
    for g in ("pilot", "rest"):
        doc = src.load(src.D / (g + ".json.gz"))
        require(not src.score(g, doc, reg), g)
        cases.update({k: (g, r) for k, r in doc["rows"].items()})
    result = {}
    for k, (_, r) in cases.items():
        alt = k[:-1] + str(1 - int(k[-1]))
        if r["answers"][2] == "1" and cases[alt][1]["answers"][2] == "0":
            require(k.split("-")[2][-1] == ("D" if k[-1] == "1" else "F"), k)
            result[k] = (alt, cases[k], cases[alt])
    require(len(result) == 30 and set(PILOT) <= result.keys(), "schedule")
    return result


def load_source(archive, k, ref):
    g, r = ref
    folder = archive / g / k
    raw = (folder / "pair.smv").read_bytes()
    meta = (folder / "pair.smv.map.json").read_bytes()
    require(sha(raw) == r["model"] and sha(meta) == r["mapping"], k)
    return raw, meta


def verify(d, b, k, pair, positive):
    d.mkdir()
    raw, meta = pair
    m = read(meta)
    (d / "pair.smv").write_bytes(raw)
    (d / "pair.smv.map.json").write_bytes(meta)
    rec = run_process(
        [
            str(b),
            "verify",
            "pair.smv",
            "--property",
            NAME,
            "--monolithic",
            "--job-order",
            "--log",
            "solver.log",
            "--timeout",
            "180",
        ],
        d,
        d / "call.log",
        limit=200,
    )
    require(not rec["exit"] and not rec["timeout"], k)
    doc = read((d / "call.log").read_bytes())
    require(
        doc["initial_states_nonempty"] is doc["ctl_initial_states_nonempty"] is True
        and doc["properties"]
        == [{"expression": m["properties"][NAME], "value": not positive}]
        and b"No deadlock state exists" in (d / "solver.log").read_bytes(),
        k,
    )
    require(len(doc["witnesses"]) == int(positive), k)
    require(
        doc.pop("seconds") > 0
        and doc["exit_code"] == 0
        and doc["selected_properties"] == {NAME: m["properties"][NAME]},
        k,
    )
    return doc["witnesses"], sha(encode(doc))


def transfer(d, src_model, dst_model, states, k, traces):
    raw, m = src_model[0], read(src_model[1])
    other, alt = dst_model[0], read(dst_model[1])
    require(m["variables"] == alt["variables"] and raw != other, "domains")
    xs, us, loops = normalize(states, m)
    require(not loops and states[-1]["values"]["pr_artifact_boundary"] == "TRUE", k)
    order = k.split("-")[3]
    obj, a, step, j, perm, save, take = receipt(m, states, True, "report-" + order[1])
    require(
        a == "ab".index(order[1])
        and obj == f"object_{a}"
        and step == 1
        and j == 3
        and perm == "write"
        and take == len(us),
        k,
    )
    require(
        xs[0]["fork_r0"] == "TRUE"
        and (a == 0 or xs[0]["send_write_tokens"] == "FALSE"),
        k,
    )
    t = next(i for i, x in enumerate(xs) if x["outcome_j2_s0"] == FAIL)
    good = k[-1] == "1"
    require(
        save < t < take
        and us[t - 1]["actor"] == "3"
        and xs[t]["pc_j2"] == ("done" if good else "failed")
        and xs[t]["conclusion_j2_s0"] == (SUCCESS if good else FAIL)
        and xs[t]["pc_j3"] == "waiting",
        k,
    )
    require(us[t]["actor"] == "4" and xs[t + 1]["pc_j3"] == "s0", k)
    with TemporaryDirectory(dir=d) as tmp:
        w = Path(tmp)
        (w / "pair.smv").write_bytes(raw)
        orig = replay(w, xs, us, False)[:2]
        (w / "all.smv").write_bytes(other)
        seed = w / "switch.xml"
        xml(seed, xs[:t] + [{"outcome_j2_s0": FAIL}, {"pc_j3": "skipped"}], us[: t + 1])
        (w / "commands").write_bytes(completion("switch"))
        log = w / "switch.log"
        rec = run_process(["NuSMV", "-int"], w, log, w / "commands", limit=180)
        require(not rec["exit"] and not rec["timeout"], (k, log.read_text()[-320:]))
        complete_log(log.read_text(), t + 2)
        blob = (w / "switch-full.xml").read_bytes()
        ys, vs = frames(blob, alt, True)
        preserves(frames(seed.read_bytes(), alt, False), (ys, vs))
        require(
            xs[:t] == ys[:t]
            and us[: t + 1] == vs
            and ys[t]["pc_j2"] == ("failed" if good else "done")
            and ys[t]["conclusion_j2_s0"] == (FAIL if good else SUCCESS)
            and ys[t]["outcome_j2_s0"] == FAIL
            and ys[-1]["pc_j3"] == "skipped",
            k,
        )
        traces[k] = {"original": [xs, us], "alternate": [ys, vs]}
        diff = sorted(n for n in xs[t] if xs[t][n] != ys[t][n])
        require(
            all(
                y[r["received"]] == "FALSE" for r in alt["object_receipts"] for y in ys
            ),
            k,
        )
        return {
            "model": sha(raw),
            "alternate": sha(other),
            "fixed": orig,
            "partial": sha(seed.read_bytes()),
            "completed": sha(blob),
            "sat": rec["log"],
            "source": a,
            "steps": [save, t, t + 1, take],
            "token": xs[0]["send_write_tokens"],
            "first_available": xs[t - 1][f"object_{1 - a}"] == "TRUE",
            "difference": diff,
            "conclusion": [xs[t]["pc_j2"], ys[t]["pc_j2"]],
            "stored": obj,
        }


def group(g):
    require(g in ("pilot", "rest"), g)
    return {k: y for k, y in pairs().items() if (k in PILOT) == (g == "pilot")}


def check(g, doc):
    selected = group(g)
    require(doc["tools"] == TOOLS and doc["rows"].keys() == selected.keys(), g)
    tally = Counter()
    for k, r in doc["rows"].items():
        _, (_, left), (_, right) = selected[k]
        save, first, nxt, take = r["steps"]
        require(
            0 < save < first
            and nxt == first + 1 < take
            and r["model"] == left["model"]
            and r["alternate"] == right["model"]
            and r["conclusion"]
            == (["done", "failed"] if k[-1] == "1" else ["failed", "done"]),
            k,
        )
        require(
            all(
                len(bytes.fromhex(h)) == 32
                for h in r["fixed"]
                + [r["partial"], r["completed"], r["sat"], *r["checks"]]
            ),
            k,
        )
        require(
            r["source"] == "ab".index(k.split("-")[3][1])
            and (not r["source"] or r["token"] == "FALSE")
            and set(r["difference"]) >= {"conclusion_j2_s0", "pc_j2"},
            k,
        )
        tally.update(
            pairs=1,
            positive_steps=take,
            negative_steps=nxt,
            available=r["first_available"],
        )
    print(g, tally)


def run(root, archive, b, g, audit):
    def tools():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    require(tools() == TOOLS, "tools")
    if g == "rest":
        check("pilot", read((root / "pilot/results.json").read_bytes()))
    stage = root / g
    if not audit:
        stage.mkdir()
    rows = {}
    traces = {}
    for k, (alt, p, q) in group(g).items():
        left = load_source(archive, k, p)
        right = load_source(archive, alt, q)
        with TemporaryDirectory(dir=stage) as tmp:
            w = Path(tmp)
            [witness], plus = verify(w / "yes", b, k, left, True)
            _, minus = verify(w / "no", b, alt, right, False)
            rows[k] = {
                **transfer(w, left, right, witness["states"], k, traces),
                "checks": [plus, minus],
            }
    doc = {"tools": tools(), "rows": rows}
    require(traces.keys() == rows.keys(), g)
    payload = encode(traces)
    doc["traces"] = sha(payload)
    if not audit:
        with (stage / "paths.json.gz").open("xb") as out:
            out.write(gzip.compress(payload, mtime=0))
    require(
        gzip.decompress((stage / "paths.json.gz").read_bytes()) == payload, "path audit"
    )
    path = stage / "results.json"
    if not audit:
        with path.open("xb") as out:
            out.write(encode(doc))
    require(read(path.read_bytes()) == doc, "audit")
    check(g, doc)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for g in ("pilot", "rest"):
            check(g, read((D / (g + ".json")).read_bytes()))
    else:
        root, archive, b, g, *opts = sys.argv[1:]
        require(opts in ([], ["--audit"]), "flags")
        run(Path(root), Path(archive), Path(b).resolve(), g, bool(opts))
