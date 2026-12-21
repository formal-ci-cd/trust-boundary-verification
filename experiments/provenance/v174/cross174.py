"""Only the two fixed synthetic SMV populations from v158 and v160 are accepted."""

import json
import re
import shutil
import sys
import tempfile
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v165"))
from panel import STAGES, commands, dump, model, need, read, run, sha
from score import answer_logs
from trace165 import decode, witness

PIN = "48836db708055fec46dae8cdc8991ad7274bdbf4d0f02a9344202cf155847f88"


def registry(src):
    dirs = (src / "provenance-v158/full", src / "provenance-v160")

    def entries(file, n):
        lines = file.read_bytes().splitlines()
        rows = dict(map(read, lines))
        need(len(lines) == len(rows) == n, "registry")
        return rows

    old = entries(dirs[0] / "trials.jsonl", 4960)
    new = entries(dirs[1] / "rows.jsonl", 2336)
    selection = {
        k: [old[k]["model"], r["model"], r["before"], r["after"]]
        for k, r in new.items()
    }
    need(sha(json.dumps(selection, sort_keys=True).encode()) == PIN, "body and answers")
    return {
        k: [(dirs[0] / (k + ".zip"), old[k]), (dirs[1] / (k + ".zip"), new[k])]
        for k in sorted(new)
    }


def project(text):
    # The projected fields may retain a bit or read a new free input. Neither kind
    # of update restricts choices of any old variable. No other reference is allowed.
    fresh = re.findall(r"(?m)^  (upload_filtered_j\d+_\d+) : boolean;$", text)
    for flag in fresh:
        pick = "choose_" + flag
        for line in [
            f"  {flag} : boolean;",
            f"  {pick} : boolean;",
            f"  init({flag}) := FALSE;",
        ]:
            need(text.count(line + "\n") == 1, "extra field")
            text = text.replace(line + "\n", "")
        pattern = (
            rf"(?m)^  next\({flag}\) := case\n"
            + rf"(?:    [^:;\n]+ : {pick};\n)+"
            + rf"    TRUE : {flag};\n  esac;\n"
        )
        text, n = re.subn(pattern, "", text)
        need(n == 1 and flag not in text, "unproven extension")
    return text, len(fresh)


def prepared(pair):
    texts = []
    m = None
    for path, row in pair:
        need(sha(path.read_bytes()) == row["archive"], "archive sha")
        with zipfile.ZipFile(path) as z:
            data = z.read("pair.smv")
            need(sha(data) == row["model"], "model sha")
            texts.append(data.decode())
            if m is None:
                need(sha(z.read("pair.smv.map.json")) == row["map"], "map")
                m = read(z.read("pair.smv.map.json"))
    text, base = texts
    sites = m["upload_presence"]
    need(len(sites) in (1, 2) and all(s["assumed"] for s in sites), "sites")
    cond = []
    for s in sites:
        name = s["input_empty"]
        actor = s["job"] + 1
        rule = f"TRANS actor = {actor} -> !{name}\n"
        need(text.count(rule) == 1, "transition")
        text = text.replace(rule, "")
        cond.append(f"(actor = {actor} & {name})")
    for line in text.splitlines():
        if line.startswith("  upload_j"):
            need(
                re.fullmatch(r"  upload_j[0-9]+_s[0-9]+_\w+ := .+;", line),
                "unrecognized observation",
            )
        if line.startswith("CTLSPEC NAME no_upload_j"):
            need(
                re.fullmatch(
                    r"CTLSPEC NAME no_(upload_j[0-9]+_s[0-9]+_\w+) := AG !\1;", line
                ),
                "unrecognized property",
            )
    stripped = "".join(
        l
        for l in text.splitlines(keepends=True)
        if not l.startswith(("  upload_j", "CTLSPEC NAME no_upload_j"))
    )
    core, extra = project(stripped)
    need(core == base, "projection")
    need(
        text.count("\nVAR\n") == text.count("\nASSIGN\n") == 1
        and "lost174" not in text,
        "layout",
    )
    text = text.replace("\nVAR\n", "\nVAR\n  lost174 : boolean;\n").replace(
        "\nASSIGN\n",
        "\nASSIGN\n  init(lost174) := FALSE;\n  next(lost174) := lost174 | "
        + " | ".join(cond)
        + ";\n",
    )
    spec = {
        n + str(i): v if n == "free" else f"({v} & !lost174)"
        for n in ("free", "kept")
        for i, v in enumerate(STAGES)
    }
    spec.update(via="(pr_object_restored & lost174)", cut="lost174")
    return model(text, {"no_cancel": False}, spec), spec, m, extra


def inspect_case(z, txt, spec, m, extra, pair):
    need(
        z.read("query.smv").decode() == txt and z.read("commands") == commands(spec),
        "inputs",
    )
    rc = read(z.read("exit.json"))
    need(all(rc[x]["code"] == 0 for x in ("ctl", "bdd")), "unfinished")
    a, blocks = answer_logs(
        z.read("ctl.log").decode(), z.read("bdd.log").decode(), spec
    )

    def answer(prefix):
        return "".join(str(int(a[prefix + str(i)])) for i in range(4))

    for n in ["free2", "kept2", "via"]:
        if a[n]:
            hits = witness(blocks[n], m, n)
            states, _ = decode(blocks[n])
            if n == "kept2":
                need(all(s["lost174"] == "FALSE" for s in states), "history")
            if n == "via":
                need(
                    all(states[h[3] - 1]["lost174"] == "TRUE" for h in hits),
                    "receipt before cut",
                )
    return {
        "free": answer("free"),
        "kept": answer("kept"),
        "via": a["via"],
        "cut": a["cut"],
        "inputs": len(m["upload_presence"]),
        "extension": extra,
        "agrees": answer("free") == pair[1][1]["after"]
        and answer("kept") == pair[1][1]["before"],
        "partition": a["free2"] == (a["via"] or a["kept2"]),
    }


def one(k, pair, d, audit):
    text, spec, m, extra = prepared(pair)
    path = d / (k + ".zip")
    if not audit:
        with tempfile.TemporaryDirectory(dir=d) as tmp:
            wd = Path(tmp)
            (wd / "query.smv").write_text(text)
            control = commands(spec)
            (wd / "commands").write_bytes(control)
            dump(
                wd / "exit.json",
                {
                    "ctl": run(["NuSMV", "-dynamic", "-ctt", "query.smv"], wd, "ctl"),
                    "bdd": run(["NuSMV", "-dynamic", "-int"], wd, "bdd", control),
                },
            )
            with zipfile.ZipFile(
                path, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=2
            ) as archive:
                for p in sorted(wd.iterdir()):
                    archive.write(p, p.name)
    with zipfile.ZipFile(path) as z:
        return dict(
            archive=sha(path.read_bytes()),
            **inspect_case(z, text, spec, m, extra, pair),
        )


def main(src, d, audit):
    work = registry(src)
    if not audit:
        d.mkdir()

    def worker(k):
        try:
            return one(k, work[k], d, audit)
        except (ValueError, KeyError) as e:
            return {"unknown": str(e)}

    rows = {}
    stats = {}
    missing = {}
    with ThreadPoolExecutor(4) as pool:
        for i, (k, r) in enumerate(zip(work, pool.map(worker, work), strict=True), 1):
            rows[k] = r
            if i % 250 == 0:
                print(i, flush=True)
            if "unknown" in r:
                missing[k] = r["unknown"]
                continue
            c = stats.setdefault(
                "extension" if r["extension"] else "plain" + str(r["inputs"]), Counter()
            )
            c["n"] += 1
            c["agree"] += r["agrees"]
            c["partition"] += r["partition"]
            for tag in ["free", "kept"]:
                c[tag] += r[tag][2] == "1"
            c["via"] += r["via"]
            c["cut"] += r["cut"]
    report = {
        "pin": PIN,
        "groups": stats,
        "missing": Counter(missing.values()),
        "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
    }
    for name, item in [("rows", rows), ("results", report)]:
        p = d / (name + ".json")
        if not audit:
            dump(p, item)
        need(read(p.read_bytes()) == item, "recount")
    print(report)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), "--audit" in sys.argv)
