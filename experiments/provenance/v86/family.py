"""Two frozen switches for structurally identical, archived teaching fixtures only."""

import sys, re, itertools, argparse
from pathlib import Path
from collections import defaultdict, Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v81"))
from cases81 import design, canonical, sha
from experiment import read, emit, digest, check_solver, solve, require, generate
from receipt77 import named

BITS = list(itertools.product((False, True), repeat=2))
NAMES = ["family_left", "family_right"]
DECL = "".join(f"  {n} : boolean;\n" for n in NAMES)


def literal(b):
    return "TRUE" if b else "FALSE"


def groups(single):
    plan = generate() if single else dict(design())
    fields = ["create", "save"] if single else ["store0", "store1"]
    all_rows = defaultdict(dict)
    for key, item in plan.items():
        x = item["options"]
        files = item["files"]
        label = (
            files["reader.yml"],
            files["settings.json"],
            x["label" if single else "equal"],
        )
        pair = tuple(x[field] for field in fields)
        require(pair not in all_rows[label], "duplicate")
        all_rows[label][pair] = key
    result = {}
    for idx, (label, opts) in enumerate(sorted(all_rows.items())):
        require(opts.keys() == set(BITS), "domain")
        keys = [opts[p] for p in BITS]
        require(len({plan[k]["files"]["source.yml"] for k in keys}) == 4, "same-source")
        ident = f"{'single' if single else 'double'}-{idx:04d}"
        result[ident] = keys
    return result, plan


def merge(texts):
    require(len(texts) == 4 and all("family_" not in s for s in texts), "fresh")
    tokens = [re.split(r"\b(TRUE|FALSE)\b", s) for s in texts]
    require(all(t[::2] == tokens[0][::2] for t in tokens), "not boolean variants")
    pattern = {tuple(literal(bits[i]) for bits in BITS): NAMES[i] for i in range(2)}
    pieces = []
    uses = Counter()
    for i, vals in enumerate(zip(*tokens, strict=True)):
        if len(set(vals)) == 1:
            pieces.append(vals[0])
        else:
            require(i % 2 and vals in pattern, "nonliteral dependency")
            uses[pattern[vals]] += 1
            pieces.append(pattern[vals])
    body = "".join(pieces)
    require(uses.keys() == set(NAMES) and body.count("\nFROZENVAR\n") == 1, "variables")
    merged = body.replace("\nFROZENVAR\n", "\nFROZENVAR\n" + DECL)
    for bits, text in zip(BITS, texts, strict=True):
        projected = merged.replace(DECL, "", 1)
        for field, v in zip(NAMES, bits, strict=True):
            projected = projected.replace(field, literal(v))
        require(projected == text, "nonidentity projection")
    return merged, dict(uses)


def questions():
    q = {"initial": "TRUE", "place": "run_pair_placement"}
    for a, b in BITS:
        tag = str(int(a)) + str(int(b))
        guard = (
            "("
            + " & ".join(
                ("" if bit else "!") + field
                for bit, field in zip((a, b), NAMES, strict=True)
            )
            + ")"
        )
        q["option_" + tag] = guard
        q["hit_" + tag] = f"({guard} & run_pair_placement)"
    return q


def ctl(folder, body, q, audit):
    # Preserve every declaration and constraint. Exchange only the property list.
    text = body.split("\nCTLSPEC ")[0]
    require("CTLSPEC" not in text and "INVARSPEC" not in text, "unexpected spec")
    text += (
        "\nDEFINE\n"
        + "".join(f"  family_q_{k} := {v};\n" for k, v in q.items())
        + "".join(f"CTLSPEC AG !family_q_{k};\n" for k in q)
    )
    model = folder / "ctl.smv"
    log = folder / "ctl.log"
    if not audit:
        model.write_text(text)
        row = named.run_process(
            ["NuSMV", "-dynamic", "-ctt", "ctl.smv"], folder, log, None, 180
        )
        emit(folder / "ctl.json", row)
    r = read(folder / "ctl.json")
    require(model.read_text() == text and digest(log) == r["log"], "CTL files")
    raw = log.read_text(errors="replace")
    ans = {k: "unknown" for k in q}
    if (
        not r["exit"]
        and not r["timeout"]
        and "No deadlock state exists" in raw
        and not re.search(
            r"(?im)\b(error|aborting|undefined|fatal|syntax error)\b", raw
        )
    ):
        lines = re.findall(
            r"^-- specification AG !family_q_(\w+)\s+is (true|false)\s*$", raw, re.M
        )
        require(len(lines) == len(q) and dict(lines).keys() == q.keys(), "CTL records")
        ans = {k: "reach" if value == "false" else "unreachable" for k, value in lines}
        require(ans["initial"] == "reach", "CTL initial")
    return dict(
        answer=ans,
        log=r["log"],
        exit=r["exit"],
        timeout=r["timeout"],
        ms=r["elapsed_ms"],
        rss=r["rss_bytes"],
    )


def main(a):
    check_solver()
    single = a.series == "single"
    groupset, plan = groups(single)
    source = a.source / ("stage79/base" if single else "stage81/grid")
    record = source / ("results.json" if single else "records.json")
    pin = (
        read(V / "v79/summary.json")["rows"]
        if single
        else read(V / "v81/summary.json")["evidence"]["grid/records.json"]
    )
    require(pin == digest(record), "frozen")
    prev = read(record)
    keys = list(groupset)
    if a.small:
        keys = keys[:: max(1, len(keys) // 16)]
    out = a.dest / (a.series + ("-small" if a.small else ""))
    if not a.audit:
        out.mkdir()
    emit(out / "groups.json", {k: groupset[k] for k in keys})

    def trial(key):
        rows = groupset[key]
        texts = []
        for k in rows:
            root = source / k
            model = root / "pair.smv"
            require(
                all(digest(root / n) == v for n, v in plan[k]["files"].items())
                and digest(model) == prev[k]["model"],
                "material",
            )
            texts.append(model.read_text())
        full, counts = merge(texts)
        folder = out / key
        model = folder / "family.smv"
        if not a.audit:
            folder.mkdir()
            model.write_text(full)
        require(model.read_text() == full, "projection")
        q = questions()
        observed = ctl(folder, full, q, a.audit)
        sat = solve(folder / "sat", model, q, "sat", 180, a.audit)
        # Compare to the old verdicts only after solving.
        old = [prev[k]["answers"]["place"] for k in rows]
        require(all(v in ("reach", "unreachable") for v in old), "reference")
        ref = dict(initial="reach", place="reach" if "reach" in old else "unreachable")
        for (l, r), v in zip(BITS, old, strict=True):
            tag = str(int(l)) + str(int(r))
            ref["option_" + tag] = "reach"
            ref["hit_" + tag] = v
        diff = {
            m: [k for k, v in ref.items() if z["answer"][k] != v]
            for m, z in [("ctl", observed), ("sat", sat)]
        }
        return dict(
            model=digest(model),
            projection=counts,
            reference=ref,
            ctl=observed,
            sat=sat,
            difference=diff,
        )

    results = {}
    with ThreadPoolExecutor(a.workers) as pool:
        pending = {pool.submit(trial, k): k for k in keys}
        for n, f in enumerate(as_completed(pending), 1):
            results[pending[f]] = f.result()
            if n % 64 == 0:
                print(n, flush=True)
    emit(out / "rows.json", results)
    print(
        len(results),
        Counter(
            q for r in results.values() for qs in r["difference"].values() for q in qs
        ),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("source", type=Path)
    p.add_argument("dest", type=Path)
    p.add_argument("series", choices=["single", "double"])
    p.add_argument("--small", action="store_true")
    p.add_argument("--workers", type=int, default=14)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
