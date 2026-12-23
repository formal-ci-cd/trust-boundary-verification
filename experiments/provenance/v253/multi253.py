"""Verify the actual upstream selection independently of receipt names."""

import resource
import shutil
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from choices import encode, plan, require, sample, sha

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v187"))
from evaluate import decode, parse, read, run, step
from panel import dump

PIN = "c40f438336b51d7970fa1b36ab3c31704b89424b1f173d310e28c45bc8cc893b"


def probe(model, m, j):
    require(
        m["primary_property"] == "no_denied_artifact_restored"
        and m["variables"]["upstream_r2"]["kind"] == "FROZENVAR",
        "upstream",
    )
    require(
        [e["code"] for e in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        str([e["code"] for e in m["ir"]["diagnostics"]]),
    )
    binding = m["run_pair"]["denied_artifact_route"]
    require(
        m["run_pair"]["from"] == j
        and m["run_pair"]["to"] == 2
        and len(m["objects"]) == len(m["object_receipts"]) == 2,
        "roles",
    )
    ids = {}
    for o in m["objects"]:
        owner = m["ir"]["jobs"][o["job"]]["run"]
        [rc] = [r for r in m["object_receipts"] if r["object"] == o["id"]]
        require(
            o["name"] == "parcel"
            and rc["job"] == 2
            and rc["step"] == 0
            and owner not in ids,
            "slot",
        )
        ids[owner] = (o, rc)
    require(
        (ids[j][0]["id"], ids[j][1]["received"])
        == (binding["object"], binding["received"]),
        "binding",
    )
    selected = ids[j][1]["received"]
    other = ids[1 - j][1]["received"]
    defs = {
        "selected": f"upstream_r2 = {j}",
        "other": f"upstream_r2 = {1 - j}",
        "any": f"{selected} | {other}",
        "opposite_delivered": other,
        "wrong": "denied_artifact_restored & !m253_selected",
        "cross": f"({selected} & m253_other) | ({other} & m253_selected)",
    }
    props = {
        k: m["properties"]["no_" + name]
        for k, name in {
            "context": "pr_placement_context",
            "saved": "denied_artifact_available",
            "restore": "denied_artifact_restored",
            "write": "denied_artifact_restored_contents_write",
            "no": "denied_outcome_saved_no",
            "d_no": "denied_outcome_sent_no",
            "fork": "denied_outcome_saved_branch",
            "d_fork": "denied_outcome_sent_branch",
        }.items()
    }
    props.update({n: "AG !m253_" + n for n in defs})
    head, sep, rest = model.partition(b"CTLSPEC NAME ")
    require(
        sep and all(l.startswith(sep) for l in (sep + rest).splitlines()), "query order"
    )
    text = (
        "DEFINE\n"
        + "".join(f"  m253_{k} := ({v});\n" for k, v in defs.items())
        + "CTLSPEC FALSE;\n"
        + "".join(f"CTLSPEC {v};\n" for v in props.values())
    )
    return head + text.encode(), props, ids


def inspect(m, ids, selected, blocks, answers):
    observations = {}
    for name, u in [("restore", selected), ("opposite_delivered", 1 - selected)]:
        if not answers[name]:
            continue
        xs, us = decode(blocks[name])
        o, r = ids[u]
        require(all(s["upstream_r2"] == str(u) for s in xs), "selected run")
        first = next(i for i, x in enumerate(xs) if x[o["id"]] == "TRUE")
        receipt = next(i for i, x in enumerate(xs) if x[r["received"]] == "TRUE")
        require(
            0 < first < receipt
            and all(s[o["id"] + "_untrusted"] == "TRUE" for s in xs[first:receipt]),
            "origin",
        )
        require(
            xs[0][f"fork_r{u}"] == "TRUE"
            and xs[0][f"event_r{u}"] == "v70756c6c5f72657175657374",
            "event",
        )
        step(xs, us, first, o["job"], o["step"])
        step(xs, us, receipt, 2, 0)
        slot = int(us[receipt - 1]["choice_j2_s0"])
        require(slot == 1 + m["objects"].index(o), "choice")
        observations[name] = [u, first, receipt, slot]
    return observations


def trial(dest, b, k, r, audit):
    y = sample(*r["args"])
    require({n: sha(v) for n, v in y.items()} == r["sha"], "source")
    j = read(y["settings.json"])["trace_run_pair"][0]
    comp = [
        str(b),
        "compile",
        "source0.yml",
        "source1.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--output",
        "pair.smv",
    ]
    cmd = ["NuSMV", "-ctt", "-dynamic", "probe.smv"]
    path = dest / (k + ".zip")
    if not audit:
        with tempfile.TemporaryDirectory(dir=dest) as tmp:
            wd = Path(tmp)
            for n, v in y.items():
                (wd / n).write_bytes(v)
            c = run(comp, wd, "build")
            require(c["code"] == 0, (wd / "build.log").read_text()[:180])
            body, _, _ = probe(
                (wd / "pair.smv").read_bytes(),
                read((wd / "pair.smv.map.json").read_bytes()),
                j,
            )
            (wd / "probe.smv").write_bytes(body)
            dump(wd / "calls.json", [c, run(cmd, wd, "ctl")])
            with zipfile.ZipFile(
                path, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=2
            ) as z:
                for f in sorted(wd.iterdir()):
                    z.write(f, f.name)
    with zipfile.ZipFile(path) as z:
        require(
            len(z.namelist()) == len(set(z.namelist()))
            and all(z.read(n) == v for n, v in y.items()),
            "files",
        )
        c, a = read(z.read("calls.json"))
        require(c["cmd"] == comp and c["code"] == 0 and a["cmd"] == cmd, "commands")
        m = read(z.read("pair.smv.map.json"))
        body, spec, ids = probe(z.read("pair.smv"), m, j)
        require(body == z.read("probe.smv"), "query")
        raw = z.read("ctl.log")
    out = {"log": sha(raw), "probe": sha(body), "from": j}
    try:
        require(a["code"] == 0, "solver")
        ans, blocks = parse(raw.decode(), {"properties": spec})
        require(ans.pop("cross") is False, "opposite receipt")
        out["observed"] = ans
        out["traces"] = inspect(m, ids, j, blocks, ans)
    except (ValueError, KeyError, StopIteration) as exc:
        out["unknown"] = str(exc)
    return out


def main(dest, b, audit, pilot):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    cases = plan()
    require(sha(encode(cases)) == PIN, "design")
    if not audit:
        dest.mkdir()
    names = list(cases)
    if pilot:
        names = [
            names[i]
            for i in [0, 1, 2, 3, 54, 67, 126, 128, 214, 286, 360, 412, 516, 630]
        ]

    def stamp():
        return {
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
            "binary": sha(b.read_bytes()),
        }

    meta = stamp()
    rows = {}
    with ThreadPoolExecutor(10) as pool:
        for k, row in zip(
            names,
            pool.map(
                lambda key: trial(dest, b.resolve(), key, cases[key], audit), names
            ),
            strict=True,
        ):
            rows[k] = row
            if len(rows) % 100 == 0:
                print(len(rows), flush=True)
    require(
        {p.stem for p in dest.glob("*.zip")} == rows.keys() and stamp() == meta,
        "inventory",
    )
    results = {"meta": meta, "rows": rows, "pin": PIN}
    if not audit:
        dump(dest / "results.json", results)
    require(read((dest / "results.json").read_bytes()) == results, "replay")
    diff = [
        k
        for k, r in rows.items()
        if "unknown" not in r and r["observed"] != cases[k]["expected"]
    ]
    unknown = [(k, r["unknown"]) for k, r in rows.items() if "unknown" in r]
    print(
        len(rows),
        "different",
        len(diff),
        diff[:4],
        "unknown",
        len(unknown),
        unknown[:2],
        flush=True,
    )
    if pilot:
        require(not unknown, "pilot")


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
    )
