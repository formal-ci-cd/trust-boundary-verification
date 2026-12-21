"""Read run-specific receipt history. No external YAML or repository access."""

import json
import re
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from cases import cases, digest, dump, need, plan
from check import invoke

PIN = "f294044e4cecca88051589e55b0f8b66d7e48961304249bff3aa4a50aed557af"
SITES = ["report", "review"]


def expressions(m):
    names = {}
    for r in m["object_receipts"]:
        job = m["ir"]["jobs"][r["job"]]
        name = job["original_id"]
        need(
            job["run"] == 1
            and not job["matrix"]
            and name in SITES
            and name not in names
            and r["step"] == 0,
            "ambiguous site",
        )
        names[name] = m["run_pair"]["object_restorations"][r["received"]]
    need(set(names) == set(SITES) and len(set(names.values())) == 2, "missing or alias")
    return dict(
        **names,
        both=" & ".join(names.values()),
        any="pr_object_restored",
        write="pr_object_restored_contents_write",
    )


def policy(answers, deny):
    if deny is None:
        return "unspecified"
    if deny not in SITES or answers is None or type(answers.get(deny)) != bool:
        return "unknown"
    return "possible" if answers[deny] else "unreachable"


def one(binary, d, item, audit):
    k, files, _ = item
    wd = d / k
    if not audit:
        wd.mkdir()
        for n, body in files.items():
            (wd / n).write_bytes(body)
        rc, _ = invoke(
            [
                binary,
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
            wd,
            "compile",
        )
        dump(wd / "compile.json", rc)
    need(all((wd / n).read_bytes() == body for n, body in files.items()), k)
    if json.loads((wd / "compile.json").read_text()) != 0:
        return {"answers": None}
    model = (wd / "pair.smv").read_text()
    m = json.loads((wd / "pair.smv.map.json").read_bytes())
    exp = expressions(m)
    text = (
        model
        + "\nDEFINE\n"
        + "".join(f"  site161_{n} := {e};\n" for n, e in exp.items())
        + "CTLSPEC FALSE;\n"
        + "".join(f"CTLSPEC AG !site161_{n};\n" for n in exp)
    )
    if not audit:
        (wd / "audit.smv").write_text(text)
        code, _ = invoke(["NuSMV", "-ctt", "-dynamic", "audit.smv"], wd, "ctl")
        dump(wd / "ctl.json", code)
    need((wd / "audit.smv").read_text() == text, k)
    log = (wd / "ctl.out").read_text()
    ans = None
    if (
        json.loads((wd / "ctl.json").read_text()) == 0
        and "No deadlock state exists" in log
        and re.search(r"-- specification FALSE\s+is false", log)
        and not re.search(r"\b(error|aborting|undefined|fatal)\b", log, re.IGNORECASE)
    ):
        ans = {}
        for name in exp:
            [v] = re.findall(
                r"^-- specification AG !site161_" + name + r"\s+is (true|false)\s*$",
                log,
                re.MULTILINE,
            )
            ans[name] = v == "false"
    return {
        "answers": ans,
        "sha": {p.name: digest(p.read_bytes()) for p in wd.iterdir()},
    }


def score(rows, p):
    metrics = {n: Counter() for n in ["any", "write", "review", "reversed_policy"]}
    flips = unknown = miss = both = 0
    for k, row in rows.items():
        a = row["answers"]
        need(policy(a, None) == "unspecified", k)
        if a is None:
            unknown += 1
        elif a != p["rows"][k]["expected"]:
            miss += 1
        if k.endswith("b"):
            continue
        other = rows[k[:-1] + "b"]["answers"]
        if a is not None and other is not None and a != other:
            flips += 1
        if a and a["both"]:
            both += 1
        for method, c in metrics.items():
            key = "report" if method == "reversed_policy" else "review"
            truth = p["rows"][k]["expected"][key]
            if a is None:
                c["unknown"] += 1
            else:
                pos = (
                    a[method]
                    if method in ("any", "write")
                    else policy(a, key) == "possible"
                )
                c[("T" if pos == truth else "F") + ("P" if pos else "N")] += 1
    return {
        "primary": 128,
        "permuted": 128,
        "pin": PIN,
        "unknown_runs": unknown,
        "wrong_runs": miss,
        "order_changes": flips,
        "both": both,
        "metrics": metrics,
    }


def run(binary, d, audit):
    p = plan()
    need(
        digest((d / "plan.json").read_bytes()) == PIN
        and p == json.loads((d / "plan.json").read_text()),
        "pin",
    )
    items = list(cases())
    with ThreadPoolExecutor(4) as pool:
        rows = dict(
            zip(
                (k for k, *_ in items),
                pool.map(lambda item: one(binary.resolve(), d, item, audit), items),
                strict=True,
            )
        )
    result = score(rows, p)
    result.update(
        binary=digest(binary.read_bytes()),
        solver=digest(Path(shutil.which("NuSMV")).read_bytes()),
    )
    for file, data in [("rows.json", rows), ("results.json", result)]:
        if not audit:
            dump(d / file, data)
        need(data == json.loads((d / file).read_text()), file)
    print(result)


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]), "--audit" in sys.argv)
