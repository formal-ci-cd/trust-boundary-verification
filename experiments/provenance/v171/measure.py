"""Run controlled micro-models and re-read traces independently of fixture labels."""

import shutil
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v165"))
from panel import STAGES, commands, dump, model, need, read, run, sha
from score import answer_logs
from trace165 import witness


def evaluate(src, d, b, audit, pin, document, binder, check_answer, timeout_workers=4):
    need(sha(src.read_bytes()) == pin, "unexpected plan")
    rows = read(src.read_bytes())

    def inspect(f, rec):
        blobs = document(*rec["params"])
        for n, h in rec["files"].items():
            need(blobs[n] == f.read(n) and sha(blobs[n]) == h, "fixture")
        meta = read(f.read("exit.json"))
        if meta["compile"]["code"] != 0:
            return {"unknown": "compile"}
        m = read(f.read("pair.smv.map.json"))
        spec = binder(m, rec)
        need(
            f.read("query.smv").decode()
            == model(f.read("pair.smv").decode(), {"no_cancel": True}, spec),
            "model",
        )
        need(f.read("commands") == commands(spec), "commands")
        if any(meta[k]["code"] != 0 for k in ("ctl", "bdd")):
            return {"unknown": "solver"}
        answers, blocks = answer_logs(
            f.read("ctl.log").decode(), f.read("bdd.log").decode(), spec
        )
        return {
            "answers": answers,
            "traces": check_answer(m, answers, blocks),
            "diagnostics": sorted({x["code"] for x in m["ir"]["diagnostics"]}),
        }

    def one(k):
        path = d / (k + ".zip")
        r = rows[k]
        if not audit:
            with tempfile.TemporaryDirectory(dir=d) as tmp:
                work = Path(tmp)
                for name, data in document(*r["params"]).items():
                    need(sha(data) == r["files"][name], k)
                    (work / name).write_bytes(data)
                result = {
                    "compile": run(
                        [
                            b,
                            "compile",
                            "source.yml",
                            "reader.yml",
                            "--scenario",
                            "settings.json",
                            "--trace-run-pair",
                            "0:1",
                            "--trace-pr-placement",
                            "objects",
                            "--output",
                            "pair.smv",
                        ],
                        work,
                        "build",
                    )
                }
                if result["compile"]["code"] == 0:
                    m = read((work / "pair.smv.map.json").read_bytes())
                    spec = binder(m, r)
                    text = model(
                        (work / "pair.smv").read_text(), {"no_cancel": True}, spec
                    )
                    ctrl = commands(spec)
                    (work / "query.smv").write_text(text)
                    (work / "commands").write_bytes(ctrl)
                    result.update(
                        ctl=run(
                            ["NuSMV", "-ctt", "-dynamic", "query.smv"], work, "ctl"
                        ),
                        bdd=run(["NuSMV", "-dynamic", "-int"], work, "bdd", ctrl),
                    )
                dump(work / "exit.json", result)
                with zipfile.ZipFile(
                    path, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=2
                ) as archive:
                    for p in sorted(work.iterdir()):
                        archive.write(p, p.name)
        with zipfile.ZipFile(path) as f:
            try:
                res = inspect(f, r)
            except (ValueError, KeyError) as ex:
                res = {"unknown": "evidence " + str(ex)}
        return {**res, "archive": sha(path.read_bytes())}

    if not audit:
        d.mkdir()
    with ThreadPoolExecutor(timeout_workers) as pool:
        results = dict(zip(rows, pool.map(one, rows), strict=True))
    out = {
        "pin": pin,
        "binary": sha(b.read_bytes()),
        "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        "rows": results,
    }
    p = d / "rows.json"
    if not audit:
        dump(p, out)
    need(out == read(p.read_bytes()), "recount")
    return rows, results


def stages():
    return dict(zip(["start", "save", "p2", "write"], STAGES, strict=True))


def verify(m, answers, blocks):
    return {n: witness(blocks[n], m, n) for n in ["p2", "write"] if answers[n]}
