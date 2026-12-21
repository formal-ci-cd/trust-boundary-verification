"""Compare three frozen synthetic semantics using two shadow bits in a single FSM."""

import json
import re
import shutil
import sys
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v165"))
from panel import commands, dump, model, need, read, run, sha
from score import answer_logs
from trace165 import decode, witness

PINS = {
    "171": "e1ecff1132ee07cce4ac03c017e2b8a8e03fa67109eacabe6f5b5b612bf6b3e2",
    "172": "441df0903576ed4860d95f395c637f57084198cba871fe9862cd4bbb9cdf6216",
}
MODES = ["none", "target", "global"]


def registry(src):
    cases = {}
    for version, pin in PINS.items():
        folder = (
            src / ("provenance-v" + version) / ("runs" if version == "171" else "trial")
        )
        data = (folder / "rows.json").read_bytes()
        rows = read(data)["rows"]
        parts = {}
        for k, row in rows.items():
            need(re.fullmatch(r"[a-z0-9-]+", k), "key")
            with zipfile.ZipFile(folder / (k + ".zip")) as z:
                parts[k] = [
                    row["answers"],
                    {
                        n: sha(z.read(n))
                        for n in [
                            "source.yml",
                            "reader.yml",
                            "settings.json",
                            "pair.smv",
                            "pair.smv.map.json",
                            "query.smv",
                        ]
                    },
                ]
        need(
            sha(json.dumps(parts, sort_keys=True).encode()) == pin,
            "input, model and answer pin",
        )
        for k in rows:
            if not k.endswith("-global" if version == "171" else "-global-free"):
                continue
            entries = {}
            for mode in MODES:
                old = k.replace("-global", "-" + mode)
                entries[mode] = (folder / (old + ".zip"), rows[old])
            cases[version + "-" + k] = entries
    need(len(cases) == 151, "panel")
    return cases


def prepared(entries):
    raw = {}
    expected = {}
    for mode, (path, row) in entries.items():
        need(sha(path.read_bytes()) == row["archive"], mode)
        with zipfile.ZipFile(path) as f:
            raw[mode] = f.read("pair.smv").decode()
            expected[mode] = row["answers"]
            if mode == "global":
                m = read(f.read("pair.smv.map.json"))
                selected = f.read("query.smv").decode()
    specs = dict(re.findall(r"(?m)^  req165_(\w+) := (.+);$", selected))
    need(
        specs.pop("initial") == "TRUE"
        and selected == model(raw["global"], {"no_cancel": True}, specs),
        "existing probe",
    )
    flags = sorted(m["upload_presence"], key=lambda v: v["step"])
    need(
        len(flags) == 2 and all(f["assumed"] and f["job"] == 0 for f in flags), "scope"
    )
    empty = [v["input_empty"] for v in flags]
    rules = [f"TRANS actor = 1 -> !{x}" for x in empty]
    lines = raw["global"].splitlines(keepends=True)
    for rule in rules:
        need(lines.count(rule + "\n") == 1, rule)
    for mode, discard in [("none", 2), ("target", 1)]:

        def extra(line, n=discard):
            return any(
                line.rstrip() == rules[i]
                or line.startswith("  " + name + " := ")
                or line == f"CTLSPEC NAME no_{name} := AG !{name};\n"
                for i, name in enumerate(empty[:n])
            )

        need(
            "".join(l for l in lines if not extra(l)) == raw[mode],
            "model outside contract " + mode,
        )
    for mode in MODES:
        need(set(specs) == expected[mode].keys(), "query dimension")
    text, combined = instrument(lines, empty, rules, specs)
    return text, combined, expected, m


def instrument(lines, empty, rules, specs):
    """Attach transition histories after verifying the input template in the caller."""
    free = "".join(l for l in lines if l.rstrip() not in rules)
    need(
        free.count("\nVAR\n") == free.count("\nASSIGN\n") == 1
        and "dropped_" not in free,
        "layout",
    )
    var = ""
    update = ""
    for i, x in enumerate(empty):
        var += f"  dropped_{i} : boolean;\n"
        update += f"  init(dropped_{i}) := FALSE;\n  next(dropped_{i}) := dropped_{i} | (actor = 1 & {x});\n"
    free = free.replace("\nVAR\n", "\nVAR\n" + var).replace(
        "\nASSIGN\n", "\nASSIGN\n" + update
    )
    combined = {}
    for mode, allowed in [
        ("none", "TRUE"),
        ("target", "!dropped_1"),
        ("global", "!(dropped_0 | dropped_1)"),
    ]:
        for key, expr in specs.items():
            combined[mode + "_" + key] = f"(({expr}) & {allowed})"
    combined["via_cut"] = "(pr_object_restored & (dropped_0 | dropped_1))"
    combined["via_target_cut"] = "(pr_object_restored & dropped_1)"
    return model(free, {"no_cancel": True}, combined), combined


def audit_hit(name, block, m):
    matched = witness(block, m, name)
    states, actions = decode(block)
    need(len(matched) == 1 and matched[0][3] == len(states), "restoration event")
    last = states[-1]
    if name.startswith("global_"):
        need(last["dropped_0"] == last["dropped_1"] == "FALSE", "unrestricted receipt")
    if name.startswith("target_"):
        need(last["dropped_1"] == "FALSE", "target cut")
    if name == "via_cut":
        need("TRUE" in [last["dropped_0"], last["dropped_1"]], "bad crossing")
        for i, f in enumerate(sorted(m["upload_presence"], key=lambda v: v["step"])):
            flag = f"dropped_{i}"
            if last[flag] == "TRUE":
                j = next(z for z, v in enumerate(states) if v[flag] == "TRUE")
                need(
                    0 < j < len(states) - 1
                    and actions[j - 1]["actor"] == "1"
                    and states[j - 1]["pc_j0"] == f"s{f['step']}",
                    "wrong transition",
                )
    return matched[0]


def one(k, entries, path, audit):
    text, spec, expected, m = prepared(entries)
    wd = path / k
    script = commands(spec)
    if not audit:
        wd.mkdir()
        (wd / "query.smv").write_text(text)
        (wd / "commands").write_bytes(script)
        dump(
            wd / "exit.json",
            {
                "ctl": run(["NuSMV", "-ctt", "-dynamic", "query.smv"], wd, "ctl"),
                "bdd": run(["NuSMV", "-dynamic", "-int"], wd, "bdd", script),
            },
        )
    need(
        (wd / "query.smv").read_text() == text
        and (wd / "commands").read_bytes() == script,
        "inputs",
    )
    rc = read((wd / "exit.json").read_bytes())
    need(all(rc[key]["code"] == 0 for key in ("ctl", "bdd")), "execution")
    a, blocks = answer_logs(
        (wd / "ctl.log").read_text(), (wd / "bdd.log").read_text(), spec
    )
    errors = [
        mode + "_" + n
        for mode in MODES
        for n, v in expected[mode].items()
        if v != a[mode + "_" + n]
    ]
    evidence = {
        n: audit_hit(n, blocks[n], m)
        for n in ("none_p2", "global_p2", "target_p2", "via_cut")
        if a[n]
    }
    return {
        "queries": len(spec) - 2,
        "errors": errors,
        "answers": a,
        "traces": evidence,
        "hashes": {f.name: sha(f.read_bytes()) for f in wd.iterdir()},
    }


def main(src, d, audit):
    cases = registry(src)
    if not audit:
        d.mkdir()

    def worker(k):
        try:
            return one(k, cases[k], d, audit)
        except (ValueError, KeyError) as exc:
            return {"unknown": str(exc)}

    with ThreadPoolExecutor(4) as pool:
        rows = dict(zip(cases, pool.map(worker, cases), strict=True))
    groups = {}
    unknown = {}
    for k, r in rows.items():
        c = groups.setdefault(k[:3], Counter())
        c["cases"] += 1
        if "unknown" in r:
            unknown[k] = r["unknown"]
            continue
        c["comparisons"] += r["queries"]
        c["mismatch"] += len(r["errors"])
        a = r["answers"]
        for n in ["none_p2", "global_p2", "target_p2", "via_cut", "via_target_cut"]:
            c[n] += a[n]
        c["only_cut"] += a["via_cut"] and not a["global_p2"]
        c["both_paths"] += a["via_cut"] and a["global_p2"]
        c["partition_error"] += a["none_p2"] != (a["via_cut"] or a["global_p2"])
    report = {
        "groups": groups,
        "unknown": unknown,
        "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
    }
    for name, obj in [("rows.json", rows), ("results.json", report)]:
        if not audit:
            dump(d / name, obj)
        need(read((d / name).read_bytes()) == obj, name)
    print(groups, Counter(unknown.values()))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), "--audit" in sys.argv)
