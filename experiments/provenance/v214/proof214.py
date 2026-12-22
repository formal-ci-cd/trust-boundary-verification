"""Try one-step induction, then replay concrete paths through one complete state."""

import re
import resource
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from xml.etree import ElementTree as ET

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v212"), str(V / "v213"), str(V / "v196")]
from measure212 import PIN, build, encode, plan, read, record, require, sha
from paths196 import frames, preserves
from replay196 import complete_log, completion, named
from wider import PIN as LARGE
from wider import larger


def jobs(m):
    array = m["ir"]["jobs"]
    ids = [j["id"] for j in array]
    roles = [ids.index(s) for s in ("author0", "author1", "author2", "receive")]
    [obj] = [v for v in m["objects"] if v["name"] == "bundle"]
    [r] = m["object_receipts"]
    require(
        obj["job"] == roles[0]
        and obj["id"] == r["object"]
        and r["job"] == roles[3]
        and array[roles[3]]["permissions"]["contents"] == "write",
        "sites",
    )
    return (*roles, obj["id"], r)


def candidates(m):
    reader = jobs(m)[3]
    weak = "!pr_object_restored"
    strong = f"({weak} & pc_j{reader} != s0)"
    for i, j in enumerate(m["ir"]["jobs"]):
        if j["run"] == 0:
            strong = f"(({strong} & !had_failure_j{i}) & pc_j{i} != failed)"
    return [weak, strong]


def prompt(terms):
    return (
        "read_model -i queries.smv\ngo_bmc\n"
        + "".join(f'check_invar_bmc -a classic -p "{term}"\n' for term in terms)
        + "quit -x\n"
    ).encode()


def evaluate(log, terms):
    require(
        not re.search(
            r"\b(error|aborting|undefined|fatal|unknown command)\b", log, re.IGNORECASE
        ),
        "diagnostic",
    )
    lines = [
        x.partition("-- ")[2].strip()
        for x in log.splitlines()
        if "-- invariant " in x or "-- cannot prove the invariant " in x
    ]
    ans = []
    for text, term in zip(lines, terms, strict=True):
        if re.fullmatch("invariant " + re.escape(term) + r"\s+is true", text):
            ans.append("proved")
        elif re.fullmatch(
            "cannot prove the invariant "
            + re.escape(term)
            + r"\s+is true or false : the induction fails",
            text,
        ):
            ans.append("inconclusive")
        else:
            raise ValueError(("unmatched result", text))
    return ans


def path(m, hit, prefix):
    target, a, b, reader, _oid, rec = jobs(m)
    senders = [i for i, j in enumerate(m["ir"]["jobs"]) if j["run"] == 0]
    order = [i for i in senders for _ in range(2)] + [target]
    checkpoint = len(order)
    order += (
        ([b, a] if hit else [a, b])
        + [i for i in senders if i not in (a, b, target)]
        + [reader] * (2 if hit else 1)
    )
    tree = ET.Element(
        "counter-example", type="0", id="1", desc="Parallel upload schedule"
    )

    def group(row, tag, number, values):
        g = ET.SubElement(row, tag, id=str(number))
        for k, v in sorted(values.items()):
            ET.SubElement(g, "value", variable=k).text = v

    for i in range(len(order) + 1):
        node = ET.SubElement(tree, "node")
        x = prefix[0][i] if prefix and i <= checkpoint else {"fork_r0": "TRUE"}
        if i == len(order):
            x[f"pc_j{reader}"] = "done" if hit else "skipped"
            x[m["run_pair"]["object_restorations"][rec["received"]]] = (
                "TRUE" if hit else "FALSE"
            )
        group(node, "state", i + 1, x)
        if i < len(order):
            u = (
                prefix[1][i]
                if prefix and i < checkpoint
                else {"actor": str(order[i] + 1), "cancel_job": "0"}
            )
            group(node, "input", i + 2, u)
    ET.SubElement(tree, "loops").text = " "
    return ET.tostring(tree, encoding="utf-8", xml_declaration=True), checkpoint, order


def validate(m, xs, us, t, order, hit, first):
    target, a, b, reader, oid, rec = jobs(m)
    require(
        [int(u["actor"]) - 1 for u in us] == order
        and all(u["cancel_job"] == "0" for u in us),
        "schedule",
    )
    require(
        all(
            x["event_r0"] == "v70756c6c5f72657175657374"
            and x["fork_r0"] == "TRUE"
            and x["event_r1"] == "v776f726b666c6f775f72756e"
            for x in xs
        ),
        "context",
    )
    require(
        xs[t - 1][oid] == "FALSE"
        and xs[t - 1][f"pc_j{target}"] == "s1"
        and order[t - 1] == target
        and xs[t][f"pc_j{target}"] == "done",
        "save",
    )
    require(
        xs[t][f"pc_j{a}"] == xs[t][f"pc_j{b}"] == "s1"
        and xs[t][f"pc_j{reader}"] == "waiting",
        "C",
    )
    require(all(x[oid] == x[oid + "_untrusted"] == "TRUE" for x in xs[t:]), "lifetime")
    require(
        all(
            xs[-1][f"pc_j{i}"] in {"done", "failed", "skipped"}
            for i in range(len(m["ir"]["jobs"]))
        ),
        "terminal",
    )
    if first:
        require(
            xs[: t + 1] == first[0][: t + 1] and us[:t] == first[1][:t],
            "different prefix",
        )
    flag = m["run_pair"]["object_restorations"][rec["received"]]
    require(all(x[flag] == x[rec["received"]] == "FALSE" for x in xs[:-1]), "early")
    if hit:
        require(
            xs[-2][f"pc_j{reader}"] == "s0"
            and order[-1] == reader
            and xs[-1][f"pc_j{reader}"] == "done"
            and xs[-1][flag]
            == xs[-1][rec["received"]]
            == xs[-1][rec["untrusted"]]
            == "TRUE",
            "hit",
        )
        require(xs[-1][f"pc_j{a}"] == "failed", "effective failure")
    else:
        require(
            xs[-1][flag] == xs[-1][rec["received"]] == "FALSE"
            and xs[-1][f"pc_j{reader}"] == "skipped",
            "skip",
        )
    return {
        "checkpoint": t + 1,
        "states": len(xs),
        "width": len(xs[t]),
        "prefix": sha(encode([xs[: t + 1], us[:t]])),
    }


def one(d, b, r, audit, end):
    probes, details = build(d, b, r, audit, end)
    require(len(probes["queries"][1]) == 9, "query count")
    m = read(d / "pair.smv.map.json")
    times = {}

    def launch(tag, cmd):
        f = d / (tag + ".cmd")
        p = d / (tag + ".json")
        log = d / (tag + ".log")
        args = ["NuSMV", "-int"]
        if not audit:
            require(time.time() + 185 < end, "end")
            f.write_bytes(cmd)
            record(p, {"args": args, **named.run_process(args, d, log, f, 180)}, False)
        t = read(p)
        require(
            t["args"] == args
            and f.read_bytes() == cmd
            and sha(log.read_bytes()) == t["log"],
            "call",
        )
        times[tag] = [t["elapsed_ms"], t["rss_bytes"]]
        require(t["exit"] == 0 and not t["timeout"], "solver " + tag)
        return log.read_text()

    out = {
        "model": details["sha"],
        "queries": details["probes"]["queries"],
        "time_rss": times,
    }
    try:
        terms = candidates(m)
        out["induction"] = evaluate(launch("induction", prompt(terms)), terms)
        proof = "proved" in out["induction"]
        first = None
        for hit, tag in [(False, "skip"), (True, "hit")]:
            if hit and proof:
                break
            xml, t, order = path(m, hit, first)
            p = d / (tag + ".xml")
            if not audit:
                p.write_bytes(xml)
            require(p.read_bytes() == xml, "seed")
            body = launch(tag, completion(tag).replace(b"all.smv", b"queries.smv"))
            complete_log(body, len(order) + 1)
            pair = frames((d / (tag + "-full.xml")).read_bytes(), m, True)
            preserves(frames(xml, m, False), pair)
            out[tag] = validate(m, *pair, t, order, hit, first)
            if not hit:
                first = pair
        # Positive only with an actual execution, negative only with induction.
        require("skip" in out and proof != ("hit" in out), "evidence")
        out["answers"] = [True, not proof, not proof, True, not proof, True, not proof]
    except (OSError, ValueError, KeyError, ET.ParseError) as exc:
        out["unknown"] = repr(exc)
    record(d / "proof.json", out, audit)
    return out


def main(d, b, end, audit, pilot):
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    a, c = plan(), larger()
    require(sha(encode(a)) == PIN and sha(encode(c)) == LARGE, "registry")
    ref = {k: v for k, v in (a | c).items() if not pilot or v["args"][0] == 3}
    if not audit:
        d.mkdir()
    record(
        d / "tools.json",
        {
            "binary": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        },
        audit,
    )
    with ThreadPoolExecutor(6) as pool:
        out = dict(
            zip(
                ref,
                pool.map(lambda t: one(d / t[0], b, t[1], audit, end), ref.items()),
                strict=True,
            )
        )
    record(d / "results.json", out, audit)
    print(
        len(out),
        [
            (k, str(row.get("unknown"))[:90])
            for k, row in out.items()
            if row.get("answers") != ref[k]["expected"][:7]
        ][:5],
    )


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]).resolve(),
        int(sys.argv[3]),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
    )
