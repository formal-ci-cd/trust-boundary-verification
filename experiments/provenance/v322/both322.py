"""Compare exposure and restoration on one transition system, under three deletion semantics."""

import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from zipfile import ZipFile

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v301"), str(V / "v312"), str(V / "v320")]
from check301 import dump, measure, need, read, sha
from expect312 import KEYS
from panel320 import ARMS, READERS, WRITERS, data, encode, registry

PIN = "d7a9cb5622eb5fc415bd54ec7f9b2e1653b8127d0654c0aa0c68e550e301dc57"
OBS = ("boundary", "receipt")
PHASES = {"C": "saved", "D": "sent"}
SHARED = {"", "_stuck", "_entry_stuck", "_may_block", "_may_diverge"}
LABELS = [
    (obs, phase, suf)
    for obs in OBS
    for phase in PHASES
    for suf in KEYS
    if obs == "boundary" or suf not in SHARED
]


def deletion_inputs(m, writers):
    jobs = m["ir"]["jobs"]
    need(
        len(jobs) == 4
        and {(j["run"], j["id"]) for j in jobs}
        == {(r, n) for r, names in enumerate((WRITERS, READERS)) for n in names},
        "job identities",
    )
    return {
        f"artifact_delete_j{i}_s1" for i, j in enumerate(jobs) if j["id"] in writers
    }


def probe(arm, writers, m, smv):
    need(
        m["primary_property"] == "no_pr_artifact_boundary"
        and m["disable_cancel_input"]
        and m["require_artifact_selection"]
        and m.get("assume_overwrite_delete", False) == (arm == "success"),
        "config",
    )
    jobs = m["ir"]["jobs"]
    who = deletion_inputs(m, writers)
    owners = {o["id"]: o for o in m["objects"]}
    observed = set()
    for rec in m["object_receipts"]:
        o = owners[rec["object"]]
        need(
            o["name"] == "garden-note"
            and not o["cache"]
            and o["step"] == 1
            and rec["step"] == 0,
            "transfer",
        )
        observed.add((jobs[o["job"]]["id"], jobs[rec["job"]]["id"]))
    need(
        observed == {(i, j) for i in WRITERS for j in READERS}
        and len(m["object_receipts"]) == 4,
        "origins",
    )
    core, sep, tail = smv.partition(b"CTLSPEC NAME ")
    need(sep and all(t.startswith(sep) for t in (sep + tail).splitlines()), "structure")
    need(
        b"r322_" not in core
        and b"boundary_outcome_yes := (boundary_outcome_end & pr_artifact_boundary);"
        in core
        and b"boundary_outcome_no := (boundary_outcome_end & !pr_artifact_boundary);"
        in core,
        "outcomes",
    )
    variables = {
        k
        for k, v in m["variables"].items()
        if k.startswith("artifact_delete_") and v["kind"] == "IVAR"
    }
    need(variables == who, "deletion variables")
    if arm == "preselected" and who:
        head = core.split(b"\nIVAR\n")[0]
        ivar, rest = core.split(b"\nIVAR\n")[1].split(b"\nVAR\n", 1)
        need(b"\nFROZENVAR\n" in head, "frozen")
        for var in sorted(who):
            decl = f"  {var} : boolean;".encode()
            entries = ivar.splitlines()
            need(entries.count(decl) == 1, var)
            entries.remove(decl)
            head += b"\n" + decl
            ivar = b"\n".join(entries)
        need(ivar, "other input")
        core = head + b"\nIVAR\n" + ivar + b"\nVAR\n" + rest
    core += b"\nDEFINE\n  r322_yes := (boundary_outcome_end & pr_object_restored);\n  r322_no := (boundary_outcome_end & !pr_object_restored);\n"
    props = {}
    for obs, phase, suf in LABELS:
        name = f"no_boundary_outcome_{PHASES[phase]}{suf}"
        text = m["properties"][name]
        need(smv.count(f"CTLSPEC NAME {name} := {text};\n".encode()) == 1, name)
        if obs == "receipt":
            text = text.replace("boundary_outcome_yes", "r322_yes").replace(
                "boundary_outcome_no", "r322_no"
            )
        props[obs + phase + suf] = text
    need(len(set(props.values())) == len(LABELS) == 42, "distinct questions")
    return core + b"CTLSPEC FALSE;\n" + b"".join(
        f"CTLSPEC {val};\n".encode() for val in props.values()
    ), props


def vector(ref):
    results = {}
    for obs in OBS:
        for phase in PHASES:
            s = ref[obs][phase]
            y, n, b, t = s["any"]
            ey, en, eb, et = s["entry"]
            expected = dict(
                zip(
                    KEYS,
                    [
                        s["seen"],
                        y or b,
                        n or b,
                        b,
                        t,
                        y,
                        n,
                        ey,
                        en,
                        eb,
                        et,
                        s["trap"],
                        s["stall"],
                    ],
                    strict=True,
                )
            )
            need(s["all_y"] == (s["seen"] and not (n or b or t)), "must")
            for suffix, v in expected.items():
                k = ("boundary" if suffix in SHARED else obs, phase, suffix)
                need(results.setdefault(k, v) == v, "shared")
    return "".join(str(int(results[k])) for k in LABELS)


def sample(d, b, audit, case):
    key, raw, r = case
    writers = {
        WRITERS[i]
        for i, section in enumerate(raw["source.yml"].split(b"      - uses:")[1:])
        if b"overwrite: true" in section
    }
    answers = []
    for arm in ARMS:
        files = raw.copy()
        hashes = r["hashes"].copy()
        if arm == "success":
            cfg = read(files["settings.json"])
            cfg["assume_overwrite_delete"] = True
            files["settings.json"] = encode(cfg)
            hashes["settings.json"] = r["success_config"]
        k = key + "-" + arm
        v = measure(
            k, {"hashes": hashes}, d, b, audit, files, partial(probe, arm, writers)
        )
        with ZipFile(d / (k + ".zip")) as z:
            model = z.read("pair.smv")
            who = deletion_inputs(read(z.read("pair.smv.map.json")), writers)
        if arm == "optional":
            original = model
        elif arm == "success":
            for var in sorted(who):
                rule = f"TRANS {var}\n".encode()
                need(model.count(rule) == 1, k)
                model = model.replace(rule, b"")
            need(model == original, k)
        else:
            need(model == original, k)
        answers.append(v[1:])
    return [key, *answers]


def score(rows, ref):
    need(sorted(x[0] for x in rows) == sorted(ref), "inventory")
    unknown = []
    wrong = []
    sig = set()
    counts = Counter()
    for key, *arms in rows:
        for arm, (bits, h, *_) in zip(ARMS, arms, strict=True):
            sig.add(h)
            if bits is None:
                unknown.append([key, arm])
                continue
            v = vector(ref[key][arm])
            need(len(v) == len(bits) == len(LABELS) and set(bits) <= set("01"), key)
            if bits != v:
                wrong.append([key, arm, bits, v])
            for obs in OBS:
                for phase in PHASES:

                    def hit(suf, o=obs, p=phase, values=bits):
                        return (
                            values[
                                LABELS.index(
                                    ("boundary" if suf in SHARED else o, p, suf)
                                )
                            ]
                            == "1"
                        )

                    prefix = f"{arm}/{obs}/{phase}"
                    for s in (
                        "",
                        "_entry_only_yes",
                        "_only_yes",
                        "_branch",
                        "_may_block",
                        "_may_diverge",
                    ):
                        counts[prefix + s] += hit(s)
                    counts[prefix + "_must"] += hit("") and not (
                        hit("_no") or hit("_stuck")
                    )
    print(
        len(rows),
        "distinct",
        len(sig),
        "unknown",
        len(unknown),
        unknown[:1],
        "mismatch",
        len(wrong),
        wrong[:2],
    )
    return {
        "unknown": unknown,
        "wrong": wrong,
        "counts": dict(counts),
        "distinct": len(sig),
    }


def main(d, b, audit, pilot):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = registry()
    need(sha(encode(ref)) == PIN, "pin")
    if pilot:
        ref = {k: ref[k] for k in sorted(ref)[::45]}
    if not audit:
        d.mkdir()

    def stamp():
        return [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))]

    tools = stamp()
    with ThreadPoolExecutor(9) as pool:
        rows = list(
            pool.map(
                partial(sample, d, b, audit),
                [item for item in data() if item[0] in ref],
            )
        )
    need(
        stamp() == tools and len(list(d.glob("*.zip"))) == len(ARMS) * len(rows),
        "tools",
    )
    result = {"pin": PIN, "tools": tools, "rows": rows, "score": score(rows, ref)}
    if not audit:
        dump(d / "results.json", result)
    need(result == read((d / "results.json").read_bytes()), "archive")
    if pilot:
        need(not result["score"]["wrong"] and not result["score"]["unknown"], "pilot")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        r = read(Path(__file__).with_name("results.json").read_bytes())
        ref = registry()
        need(
            sha(encode(ref)) == r["pin"] == PIN
            and r["score"] == score(r["rows"], ref)
            and not r["score"]["wrong"]
            and not r["score"]["unknown"],
            "results",
        )
    else:
        main(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            "--audit" in sys.argv,
            "--pilot" in sys.argv,
        )
