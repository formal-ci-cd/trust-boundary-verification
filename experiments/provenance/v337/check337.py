"""Replay v316, v334 and v335 inputs. No invocation of a model checker here."""

import resource
import sys
from pathlib import Path

from bound337 import (
    Mismatch,
    V,
    checked,
    dump,
    load_inputs,
    load_outputs,
    read,
    require,
    sha,
)
from scale316 import PIN, files, frozen, registry

sys.path[:0] = [str(V / "v334"), str(V / "v335")]
import control335
import design334
import probe334

OLD = control335.TOOLS[0]
NEW = probe334.STAMP[0]


def suite():
    original = registry()
    require(sha(frozen(original)) == PIN, "v316")
    fixed = read((V / "v329/checks.json").read_bytes())["pairs"]
    for k, r in original.items():
        yield "v316", k, files(*r["args"]), r["hashes"], fixed[k], None
    ref = design334.registry()
    require(sha(frozen(ref)) == probe334.PIN, "v334")
    prior = read((V / "v334/results.json").read_bytes())["rows"]
    for k, r in ref.items():
        y = design334.generate(r["h"], r["edges"], r["kind"], r["mode"])
        yield (
            "v334",
            k,
            y,
            r["hashes"],
            [prior[k]["model"], prior[k]["map"]],
            {"normal": None, "skip": "helper controls", "cancel": "flags"}[r["mode"]],
        )
    for k in ("success-1", "failure-1", "failure-0"):
        y = control335.files(k.split("-")[0], k.endswith("-1"))
        yield (
            "v335",
            k,
            y,
            {n: sha(t) for n, t in y.items()},
            None,
            ("flags" if k == "failure-0" else None),
        )


def replay(trial, roots, sweep, bins, audit):
    rows = {}
    for group, k, y, hashes, pair, rejection in suite():
        root = roots[group] / k
        require(
            load_inputs(root) == y and {n: sha(v) for n, v in y.items()} == hashes, k
        )
        model = load_outputs(root)
        if pair:
            require(pair == [sha(x) for x in model], "past outputs")
        b, pin = bins[group == "v334"]
        item = group + "-" + k
        row = {"inputs": hashes, "compiled": [sha(x) for x in model], "tool": pin}
        try:
            full, small, stats, _, props = checked(
                trial / item, b, pin, y, hashes, model, audit
            )
        except Mismatch:
            raise
        except ValueError as x:
            if not rejection or str(x) != rejection:
                raise
            row["refused"] = str(x)
        else:
            require(rejection is None, k)
            row.update(
                probes=[sha(full), sha(small)], stats=stats, queries=sha(frozen(props))
            )
            if group == "v316":
                prefix = "pilot" if k.startswith("10-") else "full"
                for tag, blob in [(prefix, full), ("compact", small)]:
                    require((sweep / tag / k / "probe.smv").read_bytes() == blob, item)
            if group == "v335":
                require(
                    (root / "full.smv").read_bytes() == full
                    and (root / "reduced.smv").read_bytes() == small,
                    k,
                )
        rows[item] = row
    return rows


def faults(d, root, b, audit):
    ok = root / "failure-1"
    free = root / "failure-0"
    alt = root / "success-1"
    y = load_inputs(ok)
    sign = {n: sha(t) for n, t in y.items()}
    model, mapping = load_outputs(ok)
    changes = {}

    def test(label, inputs, pair, reason):
        try:
            checked(d / label, b, OLD, inputs, sign, pair, audit)
        except Mismatch as x:
            require(str(x) == reason, label)
            changes[label] = str(x)
        else:
            raise ValueError(label)

    test("stale_settings", y, load_outputs(free), "pair.smv")
    test("wrong_receiver", load_inputs(alt), (model, mapping), "registration")
    test(
        "wrong_sender",
        {**y, "source.yml": files(10, False, "K")["source.yml"]},
        (model, mapping),
        "registration",
    )
    test("wrong_setting", load_inputs(free), (model, mapping), "registration")
    test("wrong_map", y, (model, load_outputs(alt)[1]), "pair.smv.map.json")
    test("wrong_model", y, (load_outputs(alt)[0], mapping), "pair.smv")
    return changes


def check(data):
    expected = {}
    for g, k, y, hashes, pair, reason in suite():
        name = g + "-" + k
        expected[name] = reason
        row = data["rows"][name]
        require(
            row["inputs"] == hashes and row["tool"] == (NEW if g == "v334" else OLD),
            name,
        )
        require(not pair or row["compiled"] == pair, name)
        if reason:
            require(row["refused"] == reason and "probes" not in row, name)
        else:
            require(
                "refused" not in row
                and len(row["probes"]) == 2
                and all(len(z) == 64 for z in row["probes"]),
                name,
            )
    require(expected.keys() == data["rows"].keys() and len(expected) == 53, "rows")
    require(
        data["faults"]
        == {
            "stale_settings": "pair.smv",
            "wrong_receiver": "registration",
            "wrong_sender": "registration",
            "wrong_setting": "registration",
            "wrong_map": "pair.smv.map.json",
            "wrong_model": "pair.smv",
        },
        "faults",
    )
    print(
        "compiled",
        len(expected),
        "ineligible",
        sum(bool(x) for x in expected.values()),
        "refused mixups",
        len(data["faults"]),
    )


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check(read(Path(__file__).with_name("results.json").read_bytes()))
    else:
        resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
        d, old, new, timed, sweep, pc, stale = [
            Path(x).resolve() for x in sys.argv[1:8]
        ]
        audit = "--audit" in sys.argv
        if not audit:
            d.mkdir()
        roots = {"v316": timed, "v334": pc, "v335": stale}
        out = {
            "rows": replay(d, roots, sweep, [(old, OLD), (new, NEW)], audit),
            "faults": faults(d, stale, old, audit),
        }
        if not audit:
            dump(d / "results.json", out)
        require(out == read((d / "results.json").read_bytes()), "records")
        check(out)
