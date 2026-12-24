"""Compare the actual reception atom and the member at the expected destination."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from prepare302 import V, cases, data, encode

sys.path.insert(0, str(V / "v187"))
from evaluate import digest, dump, need, parse, read, run

PIN = "a6088fb735d7f0f6a33dcdb28a0e91990563feddd61b18a4cd410a50543d8e66"


def one(d, files, b, audit):
    if not audit:
        d.mkdir()
        for n, raw in files.items():
            (d / n).write_bytes(raw)
    need(all((d / n).read_bytes() == v for n, v in files.items()), "files")

    def call(cmd, tag):
        p = d / (tag + ".json")
        if not audit:
            dump(p, run(cmd, d, tag))
        r = read(p.read_bytes())
        need(r["cmd"] == cmd, tag)
        return r["code"]

    cmd = [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--output",
        "pair.smv",
    ]
    if call(cmd, "build") != 0:
        return {"unknown": "compile"}
    m = read((d / "pair.smv.map.json").read_bytes())
    raw = (d / "pair.smv").read_bytes()
    props = {
        t: m["properties"]["no_" + t]
        for t in (
            "pr_object_restored",
            "pr_object_restored_contents_write",
            "pr_artifact_boundary",
        )
    }
    details = [[x["received"], x["destination"]] for x in m.get("member_receipts", [])]
    slots = [k for k, dst in details if dst == "/workspace/inbox/note.txt"]
    row = {
        "model": digest(raw),
        "codes": sorted({x["code"] for x in m["ir"]["diagnostics"]}),
        "members": details,
    }
    if not slots:
        return {**row, "unknown": "missing-member"}
    props["file"] = "AG !member_at_destination"
    core = raw.partition(b"CTLSPEC NAME ")[0]
    need(b"member_at_destination" not in core, "fresh alias")
    probe = (
        core
        + ("\nDEFINE member_at_destination := " + " | ".join(slots) + ";\n").encode()
        + b"CTLSPEC FALSE;\n"
        + b"".join(f"CTLSPEC {q};\n".encode() for q in props.values())
    )
    p = d / "probe.smv"
    if not audit:
        p.write_bytes(probe)
    need(p.read_bytes() == probe, "probe")
    if call(["NuSMV", "-ctt", "-dcx", "-dynamic", p.name], "query") != 0:
        return {**row, "unknown": "execution"}
    raw = (d / "query.log").read_bytes()
    answers, _ = parse(raw.decode(), {"properties": props})
    return {
        **row,
        "probe": digest(probe),
        "log": digest(raw),
        "answers": [answers[n] for n in props],
    }


def recount(record):
    ref = cases()
    need(
        record["pin"] == digest(encode(ref)) == PIN
        and ref.keys() == record["rows"].keys(),
        "cases",
    )
    valid = True
    for tag in ("raw", "names"):
        rows = {k: r for k, r in record["rows"].items() if k.startswith(tag)}
        unknown = [k for k, v in rows.items() if "unknown" in v]
        wrong = [
            k
            for k, v in rows.items()
            if "unknown" not in v
            and (
                v.get("answers") != ref[k]["expected"]
                or not all(type(x) is bool for x in v["answers"])
            )
        ]
        valid = valid and not (unknown or wrong) and len(rows) == 12
        print(
            tag,
            len(rows),
            "unknown",
            unknown,
            "mismatch",
            wrong,
            "positive",
            [
                sum(x)
                for x in zip(
                    *(r["answers"] for r in rows.values() if "answers" in r),
                    strict=True,
                )
            ],
        )
    need(valid, "missing, unknown or unexpected result")


def main(d, b, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    if not audit:
        d.mkdir()
    need(digest(encode(cases())) == PIN, "registry")
    with ThreadPoolExecutor(6) as pool:
        jobs = {k: pool.submit(one, d / k, y, b, audit) for k, y, *_ in data()}
        rows = {k: j.result() for k, j in jobs.items()}
    result = {
        "rows": rows,
        "pin": PIN,
        "binary": digest(b.read_bytes()),
        "solver": digest(Path(shutil.which("NuSMV")).read_bytes()),
    }
    if not audit:
        dump(d / "results.json", result)
    need(read((d / "results.json").read_bytes()) == result, "results")
    recount(result)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        recount(read(Path(__file__).with_name("results.json").read_bytes()))
    else:
        main(Path(sys.argv[1]), Path(sys.argv[2]).resolve(), "--audit" in sys.argv)
