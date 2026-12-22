"""Check that two COI explanations really can share a full reachable state."""

import argparse
import re
import resource
import shutil
import sys
import tempfile
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from xml.etree import ElementTree as ET

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v196"))
from paths196 import frames, need, preserves, split_point
from replay196 import SIZES, complete_log, completion, ctl
from scaling189 import build, design, dump, named, read, record, sha


def point(x, race):
    if not race:
        return split_point(x)
    return next(
        i
        for i, s in enumerate(x)
        if s["pc_j0"] == s["pc_j1"] == "s1" and s["pc_j2"] == "waiting"
    )


def merge(left, right, m, race):
    x, _ = frames(left, m, True)
    y, _ = frames(right, m, False)
    i, j = point(x, race), point(y, race)
    need(all(x[i][n] == z for n, z in y[j].items()), "different visible checkpoint")
    first = ET.fromstring(left)
    other = ET.fromstring(right)
    old = first.findall("node")
    suffix = other.findall("node")[j:]
    suffix[0][0] = old[i].find("state")
    for k, row in enumerate(suffix, i):
        row.find("state").set("id", str(k + 1))
        if row.find("input") is not None:
            row.find("input").set("id", str(k + 2))
    first[:] = old[:i] + suffix + [first.find("loops")]
    return ET.tostring(first, encoding="utf-8", xml_declaration=True)


def validate(full, m, race):
    xs, us = zip(*full, strict=True)
    t = point(xs[0], race)
    need(
        t == point(xs[1], race)
        and xs[0][: t + 1] == xs[1][: t + 1]
        and us[0][:t] == us[1][:t],
        "prefix",
    )
    receipt = []
    for x, u in full:
        hits = m["run_pair"]["object_restorations"]
        [rec] = [
            r for r in m["object_receipts"] if x[-1][hits[r["received"]]] == "TRUE"
        ]
        [obj] = [o for o in m["objects"] if o["id"] == rec["object"]]
        oid = obj["id"]
        need(
            all(
                s["fork_r0"] == "TRUE"
                and s["event_r0"] == "v70756c6c5f72657175657374"
                and s["event_r1"] == "v776f726b666c6f775f72756e"
                for s in x
            ),
            "events",
        )
        start = next(i for i, s in enumerate(x) if s[oid] == "TRUE")
        stop = next(i for i, s in enumerate(x) if s[hits[rec["received"]]] == "TRUE")
        need(
            0 < start < stop
            and t < stop
            and all(s[oid] == s[oid + "_untrusted"] == "TRUE" for s in x[start:stop]),
            "saved",
        )
        need(
            x[stop][rec["received"]] == x[stop][rec["untrusted"]] == "TRUE"
            and x[stop - 1][rec["received"]] == "FALSE",
            "restored",
        )
        for index, item in [(start, obj), (stop, rec)]:
            j, s = item["job"], item["step"]
            need(
                x[index - 1][f"pc_j{j}"] == f"s{s}"
                and u[index - 1]["actor"] == str(j + 1)
                and x[index][f"outcome_j{j}_s{s}"] == "v73756363657373",
                "site",
            )
        receipt.append(oid)
    need(set(receipt) == {"object_0", "object_1"}, "same endpoint")
    return {
        "point": t + 1,
        "width": len(xs[0][t]),
        "lengths": [len(x) for x in xs],
        "ends": receipt,
        "same_actors": [v["actor"] for v in us[0]] == [v["actor"] for v in us[1]],
    }


def trial(d, wd, meta, expr, race, key, audit):
    match = re.fullmatch(r"AG !\(\((\w+) & EF (\w+)\) & EF (\w+)\)", expr)
    need(match is not None and match[2] != match[3], "formula")
    qs = [expr, f"AG !(({match[1]} & EF {match[3]}) & EF {match[2]})"]
    path = d / (key + ".zip")
    source = wd / ("queries.smv" if race else "all.smv")
    out = {"probe": sha(source)}
    with tempfile.TemporaryDirectory(dir=d) as temp:
        root = Path(temp)
        if audit:
            with zipfile.ZipFile(path) as z:
                for name in z.namelist():
                    need(
                        re.fullmatch(r"[a-z0-9-]+\.(smv|xml|log|cmd|json)", name),
                        "name",
                    )
                    with (root / name).open("xb") as f:
                        f.write(z.read(name))
        else:
            shutil.copyfile(source, root / "all.smv")
        need(sha(root / "all.smv") == out["probe"], "smv")

        def launch(tag, script, partial):
            p = root / (tag + ".cmd")
            cmd = ["NuSMV", "-dynamic", "-int"] if partial else ["NuSMV", "-int"]
            log = root / (tag + ".log")
            rec = root / (tag + ".json")
            if not audit:
                p.write_bytes(script)
                dump(rec, {"cmd": cmd, **named.run_process(cmd, root, log, p, 600)})
            r = read(rec)
            need(
                p.read_bytes() == script and r["cmd"] == cmd and sha(log) == r["log"],
                "record",
            )
            out[tag] = [r["elapsed_ms"], r["rss_bytes"]]
            need(not r["timeout"] and r["exit"] == 0, "execution " + tag)
            body = log.read_text()
            need(
                not re.search(
                    r"\b(error|aborting|undefined|fatal|unknown command)\b",
                    body,
                    re.IGNORECASE,
                ),
                "diagnostic",
            )
            return body

        try:
            a = []
            for name, formula in zip(["seed", "other"], qs, strict=True):
                cmd = ctl(formula).replace(
                    b"quit -x", f"show_traces -d -p 4 -o {name}.xml 1\nquit -x".encode()
                )
                body = launch("ctl-" + name, cmd, True)
                [line] = re.findall(
                    r"-- specification (.+?)\s+is (true|false)\s*$", body, re.MULTILINE
                )
                need(line[0] == formula, "question")
                a.append(line[1] == "false")
            out["verdicts"] = a
            need(a[0] == a[1], "disagreement")
            if a[0]:
                full = []
                for tag in ["seed", "alt"]:
                    if tag == "alt":
                        other = merge(
                            (root / "seed-full.xml").read_bytes(),
                            (root / "other.xml").read_bytes(),
                            meta,
                            race,
                        )
                        p = root / "alt.xml"
                        if not audit:
                            p.write_bytes(other)
                        need(p.read_bytes() == other, "extension")
                    body = launch(tag, completion(tag), False)
                    trace = frames(
                        (root / (tag + "-full.xml")).read_bytes(), meta, True
                    )
                    complete_log(body, len(trace[0]))
                    preserves(
                        frames((root / (tag + ".xml")).read_bytes(), meta, False), trace
                    )
                    full.append(trace)
                out["evidence"] = validate(full, meta, race)
        except (
            KeyError,
            ValueError,
            StopIteration,
            ET.ParseError,
            FileNotFoundError,
        ) as err:
            out["unknown"] = (
                type(err).__name__ if isinstance(err, FileNotFoundError) else repr(err)
            )
        if not audit:
            with zipfile.ZipFile(
                path, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=2
            ) as z:
                for p in root.iterdir():
                    z.write(p, p.name)
    out["archive"] = sha(path)
    return out


def main(a):
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    if not a.audit:
        a.dest.mkdir()
    race = a.group == "race"
    if race:
        expected = read(V / "v190/rows.json")
        cases = {
            k: r["answers"]["ready_shared"]
            for k, r in expected.items()
            if k.endswith("-ready")
        }
        need(len(cases) == 24, "schedule")
    else:
        ref = design(SIZES[a.group])
        info = read(a.base / "metadata.json")
        need(
            read(a.base / "plan.json") == ref
            and info["pin"] == sha(a.base / "plan.json")
            and info["binary"] == sha(a.binary.resolve())
            and info["solver"] == sha(Path(shutil.which("NuSMV"))),
            "registry",
        )
        cases = {k: r["expected"][-1] for k, r in ref.items()}

    def one(k):
        wd = a.base / k
        if race:
            q = "AG !((h_ready & EF h_a) & EF h_b)"
            need(sha(wd / "queries.smv") == expected[k]["model"], "model")
        else:
            names, x = build(wd, a.binary.resolve(), ref[k], True, None)
            q = names[-1]
            old = read(wd / "row.json")
            need(
                x["totality"] == "total" and all(x[n] == old[n] for n in x), "precheck"
            )
        r = trial(a.dest, wd, read(wd / "pair.smv.map.json"), q, race, k, a.audit)
        if not a.audit:
            print(k, r.get("verdicts"), r.get("unknown", "ok"), flush=True)
        return r

    with ThreadPoolExecutor(a.workers) as pool:
        rows = dict(zip(cases, pool.map(one, cases), strict=True))
    record(a.dest / "results.json", rows, a.audit)
    print(
        len(rows),
        "cases",
        sum(r.get("verdicts") != [cases[k]] * 2 for k, r in rows.items()),
        "wrong or missing",
        sum("evidence" in r for r in rows.values()),
        "confirmed",
        Counter(r["unknown"] for r in rows.values() if "unknown" in r),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ["base", "dest", "binary"]:
        p.add_argument(k, type=Path)
    p.add_argument("group", choices=[*SIZES, "race"])
    p.add_argument("--audit", action="store_true")
    p.add_argument("--workers", type=int, default=2)
    main(p.parse_args())
