"""Compare forbidden receipt and endpoint availability in closed three-origin controls."""

import resource
import shutil
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from utility import encode, plan, require, scenario, sha

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v187"))
from evaluate import decode, parse, read, run, step
from panel import dump

PIN = "24af832c184637042f7cb589e2d362825ec2e90f480359730070845e335f0d45"


def instrument(raw, m, args):
    origin, branch, success, gate = args
    require(
        m["primary_property"] == "no_denied_artifact_restored"
        and m["require_artifact_selection"]
        and m["disable_cancel_input"],
        "scope",
    )
    require(
        [d["code"] for d in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        str(m["ir"]["diagnostics"])[:160],
    )
    jobs = m["ir"]["jobs"]
    require(
        [j["id"] for j in jobs] == ["build", "report", "review"]
        and jobs[2]["permissions"]["contents"]
        == ("read" if gate == "readonly" else "write"),
        "reader",
    )
    [o] = m["objects"]
    require(o["job"] == 0 and o["step"] == 1 and o["name"] == "log", "producer")
    names = {jobs[r["job"]]["id"]: r["received"] for r in m["object_receipts"]}
    require(
        names.keys() == {"report", "review"}
        and m["run_pair"]["denied_artifact_route"]["received"] == names["review"],
        "binding",
    )
    body, sep, tail = raw.partition(b"CTLSPEC NAME ")
    require(
        sep and all(l.startswith(sep) for l in (sep + tail).splitlines()), "queries"
    )
    props = {
        n: m["properties"]["no_" + spec]
        for n, spec in [
            ("denied", "denied_artifact_restored"),
            ("privileged", "denied_artifact_restored_contents_write"),
            ("saved", "denied_artifact_available"),
            ("external_any", "pr_object_restored"),
        ]
    }
    event = "push" if origin == "push" else "pull_request"

    def atom(v):
        return "v" + v.encode().hex()

    defs = {
        "end": "pr_outcome_end",
        "report": names["report"],
        "receive": names["review"],
        "stored": o["id"],
        "wrong_origin": f"event_r0 != {atom(event)} | fork_r0 != {str(origin == 'external').upper()} | head_branch_r0 != {atom(branch)}",
        "bad_sender": f"pr_outcome_end & pc_j0 != {'done' if success else 'failed'}",
        "no_report": "pr_outcome_end & !" + names["report"],
        "no_review": "pr_outcome_end & !" + names["review"],
        "review_end": "pr_outcome_end & " + names["review"],
        "lost": "pr_outcome_end & !" + o["id"],
    }
    props.update({k: "AG !v254_" + k for k in defs})
    text = (
        "DEFINE\n"
        + "".join(f" v254_{k} := ({v});\n" for k, v in defs.items())
        + "CTLSPEC FALSE;\n"
        + "".join(f"CTLSPEC {e};\n" for e in props.values())
    )
    return body + text.encode(), props, names


def analyze(m, r, names, log, props):
    observed, blocks = parse(log, {"properties": props})
    require(
        observed["end"]
        and observed["stored"]
        and observed["report"]
        and not any(
            observed[x] for x in ("bad_sender", "wrong_origin", "no_report", "lost")
        ),
        "premise",
    )
    require(
        observed["receive"] == observed["review_end"] != observed["no_review"],
        "deterministic completion",
    )
    traces = {}
    for label, receiver, j in [("report", "report", 1), ("receive", "review", 2)]:
        if not observed[label]:
            continue
        xs, us = decode(blocks[label])
        [o] = m["objects"]
        start = next(i for i, x in enumerate(xs) if x[o["id"]] == "TRUE")
        stop = next(i for i, x in enumerate(xs) if x[names[receiver]] == "TRUE")
        require(
            start < stop and all(x[o["id"]] == "TRUE" for x in xs[start:stop]), "order"
        )
        step(xs, us, start, 0, 1)
        step(xs, us, stop, j, 0)
        require(us[stop - 1][f"choice_j{j}_s0"] == "1", "slot")
        traces[label] = [start, stop]
    required = r["expected"]["required"]
    return (
        observed,
        {
            **{
                k: observed[k]
                for k in (
                    "report",
                    "receive",
                    "denied",
                    "privileged",
                    "external_any",
                    "saved",
                )
            },
            "required": required,
            "missed": required and observed["no_review"],
            "extra": not required and observed["receive"],
        },
        traces,
    )


def trial(d, b, k, r, audit):
    y = scenario(*r["args"])
    require({n: sha(v) for n, v in y.items()} == r["sha"], "inputs")
    comp = [
        str(b),
        "compile",
        "build.yml",
        "collect.yml",
        "--scenario",
        "settings.json",
        "--output",
        "pair.smv",
    ]
    cmd = ["NuSMV", "-dynamic", "-ctt", "probe.smv"]
    path = d / (k + ".zip")
    if not audit:
        with tempfile.TemporaryDirectory(dir=d) as td:
            wd = Path(td)
            for n, v in y.items():
                (wd / n).write_bytes(v)
            c = run(comp, wd, "compile")
            require(c["code"] == 0, (wd / "compile.log").read_text()[:175])
            text, _, _ = instrument(
                (wd / "pair.smv").read_bytes(),
                read((wd / "pair.smv.map.json").read_bytes()),
                r["args"],
            )
            (wd / "probe.smv").write_bytes(text)
            dump(wd / "runs.json", [c, run(cmd, wd, "ctl")])
            with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED) as z:
                for f in sorted(wd.iterdir()):
                    z.write(f, f.name)
    with zipfile.ZipFile(path) as z:
        require(
            len(z.namelist()) == len(set(z.namelist()))
            and all(z.read(n) == v for n, v in y.items()),
            "archive",
        )
        c, t = read(z.read("runs.json"))
        require(c["cmd"] == comp and c["code"] == 0 and t["cmd"] == cmd, "commands")
        m = read(z.read("pair.smv.map.json"))
        text, props, names = instrument(z.read("pair.smv"), m, r["args"])
        require(text == z.read("probe.smv"), "probe")
        log = z.read("ctl.log")
    out = {"model": sha(text), "log": sha(log)}
    try:
        require(t["code"] == 0, "solver")
        out["values"], out["answer"], out["traces"] = analyze(
            m, r, names, log.decode(), props
        )
    except (ValueError, KeyError, StopIteration) as exc:
        out["unknown"] = str(exc)
    return out


def main(d, b, audit):
    resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))
    ref = plan()
    require(sha(encode(ref)) == PIN, "expectations")

    def meta():
        return {
            "binary": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        }

    stamp = meta()
    if not audit:
        d.mkdir()
    with ThreadPoolExecutor(8) as pool:
        rows = dict(
            zip(
                ref,
                pool.map(lambda k: trial(d, b.resolve(), k, ref[k], audit), ref),
                strict=True,
            )
        )
    require(
        stamp == meta() and {p.stem for p in d.glob("*.zip")} == ref.keys(), "complete"
    )
    out = {"rows": rows, "tools": stamp}
    if not audit:
        dump(d / "results.json", out)
    require(read((d / "results.json").read_bytes()) == out, "audit")
    unknown = [(k, r["unknown"]) for k, r in rows.items() if "unknown" in r]
    print(
        "n",
        len(rows),
        "matched",
        sum(r.get("answer") == ref[k]["expected"] for k, r in rows.items()),
        "unknown",
        len(unknown),
        unknown[:2],
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), "--audit" in sys.argv)
