"""Post hoc projection of frozen input fingerprints, predictions, and observed answers."""

import gzip
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v431"))
from check431 import PIN, direct, table
from design431 import encode, histories, sha

DIGEST = {
    "pilot": "b16e02951da850849251d6266553a6e7d8304f4d4843fb4814d13885a29a910a",
    "rest": "3c6577ec2bc6d35ffdd15fbe0d33b0d7c80bc3be4d32a6c5f1f9bc60d288fb3d",
}


def require(condition, context):
    if not condition:
        raise ValueError(context)


def read_panel():
    raw = (D.parent / "v431/expected.json").read_bytes()
    require(sha(raw) == PIN, "registration")
    panel = json.loads(raw)
    observed = {}
    for stage, pin in DIGEST.items():
        raw = (D.parent / "v433" / (stage + ".json.gz")).read_bytes()
        require(sha(raw) == pin, stage)
        doc = json.loads(gzip.decompress(raw))
        keys = {k for k, (_, _, pilot) in panel.items() if pilot == (stage == "pilot")}
        require(doc["pin"] == PIN and doc["rows"].keys() == keys, stage)
        observed.update(doc["rows"])
    require(len(panel) == len(observed) == 4608, "inventory")
    return panel, observed


def decode(key, inputs, row):
    # Build the name order from the experiment contract, not prediction values.
    labels = ["no_pr_artifact_boundary", "no_pr_object_restored",
              "no_pr_object_restored_contents_write"]
    for i in range(len(key.split("-")[0].removesuffix("p"))):
        for phase in ("saved", "sent"):
            base = f"no_delivery_object_{i}_{phase}"
            labels.extend((base, base + "_same_initial"))
            labels.extend(base + "_entry_" + s for s in (
                "gain", "plain", "missing", "both_received", "gain_missing",
                "plain_missing", "three", "stuck",
            ))
    labels.sort()
    require("unknown" not in row and row["diagnostics"] == ["cache-inventory-closed"]
            and row["inputs"] == sha(encode(inputs))
            and row["names"] == sha(encode(labels)) and set(row["bits"]) <= {"0", "1"},
            key)
    return dict(zip(labels, (b == "1" for b in row["bits"]), strict=True))


def project(panel, observed, answers):
    # Establish a positive in one setting AND one position before forgetting either.
    counts = defaultdict(lambda: [set() for _ in range(5)])
    positive = set()
    for k, q in answers.items():
        files = panel[k][0]
        r = observed[k]
        roots = {
            "YAML": (files["source.yml"], files["reader.yml"]),
            "input": r["inputs"], "SMV": r["model"],
            "answers": tuple(q[n] for n in sorted(q)),
        }
        for i in range((len(q) - 3) // 20):
            prefix = f"no_delivery_object_{i}_"
            p = {n.removeprefix(prefix): v for n, v in q.items() if n.startswith(prefix)}
            gp = [True, p["saved_entry_gain"] and p["saved_entry_plain"],
                  p["saved_same_initial"], p["saved_entry_both_received"],
                  p["sent_entry_both_received"]]
            require(len(p) == 20 and p["saved_same_initial"] == p["sent_same_initial"]
                    and gp == sorted(gp, reverse=True), (k, i))
            if gp[-1]:
                positive.add((k, i))
            groups = {**roots, **{t + "+position": (v, i) for t, v in roots.items()},
                      "20 answers": tuple(p[n] for n in sorted(p))}
            for stage, hit in enumerate(gp):
                if hit:
                    for label, group in groups.items():
                        counts[label][stage].add(group)
    return {t: list(map(len, cols)) for t, cols in counts.items()}, positive


def duplicates(panel, observed):
    bins = defaultdict(list)
    for key, row in observed.items():
        bins[row["model"]].append(key)
    counts = Counter()
    require(len({r["probe"] for r in observed.values()}) == len(bins), "probe count")
    for keys in bins.values():
        if len(keys) == 1:
            continue
        a, b = sorted(keys)
        form, bits, guards, rights, token = a.split("-")
        require(form in ("NN", "NZp") and bits[1] == "0" and
                b == f"{form}-{bits[0]}1{bits[2]}-{guards}-{rights}-{token}", keys)
        require(panel[a][1] == panel[b][1] and all(
            observed[a][field] == observed[b][field] for field in ("bits", "names", "probe")
        ), keys)
        counts[form] += 1
    return dict(sorted(counts.items()))


def receivers(answers, positive):
    routes, slots, controls = Counter(), Counter(), Counter()
    filters, paired = Counter(), Counter()
    for k, i in sorted(positive):
        form, bits, gates, rights, token = k.split("-")
        allow, delete, fixed = bits
        require(fixed == "0" and token in "0u" and set(rights) == {"r", "w"}, (k, i))
        slots[rights] += 1
        # Only the restricted initial state can give a gain. Freeze all sender choices.
        endings = defaultdict(set)
        for t, events, live, pair in histories(form, *bits, gates, rights, token):
            if t == "0" and live == i and pair != "--":
                endings[events].add("".join(sorted(pair.replace("-", ""))))
        shared = [s for s in endings.values() if "r" in s and any("w" in v for v in s)]
        require(shared and all(s == {"r", "w", "rw"} for s in shared), (k, i))
        for right in "rw":
            for success in (False, True):
                outcomes = [{"G" if "w" in pair else "P" for pair in s
                             if (right in pair) == success} for s in shared]
                filters[f"{right}={int(success)}"] += any(s == {"G", "P"} for s in outcomes)
        # Independent cross-check from the table of surviving sender outcomes.
        saves = table(form, allow == "1", delete == "0", True)[i]
        enabled = "".join(s for s in "SF" if any(s in options for options in saves)
                          and all(g in (s, "A") for g in gates))
        require(enabled, k)
        routes[gates + "/" + enabled] += 1
        # Global success also changes sender histories. Keep this comparison separate.
        other = f"{form}-{allow}{delete}1-{gates}-{rights}-{token}"
        base = f"no_delivery_object_{i}_sent"
        q = answers[other]
        require(not q[base + "_entry_both_received"] and not q[base + "_entry_missing"], other)
        classes = "".join(c for c, tag in (("G", "gain"), ("P", "plain"))
                          if q[base + "_entry_" + tag])
        require(bool(classes) == q[base], other)
        controls[classes or "no_sent"] += 1
        if classes == "GP":
            paired["same initial" if q[base + "_same_initial"] else "different initial"] += 1
    return {"guards/sender": dict(sorted(routes.items())),
            "job order": dict(sorted(slots.items())),
            "receipt filter preserving GP": dict(sorted(filters.items())),
            "GP with all operations fixed": dict(sorted(paired.items())),
            "all operations fixed": dict(sorted(controls.items()))}


def audit():
    panel, observed = read_panel()
    measured = {k: decode(k, panel[k][0], row) for k, row in observed.items()}
    predicted = {k: direct(k) for k in panel}
    for k, q in predicted.items():
        require(sha(encode(q)) == panel[k][1], ("forecast", k))
    forecast = project(panel, observed, predicted)
    actual = project(panel, observed, measured)
    require(forecast == actual and predicted == measured, "answer mismatch")
    counts, positive = actual
    require(len(positive) == 456 and sum(map(len, measured.values())) == 255744, "total")
    return {"groups": counts, "duplicate pairs": duplicates(panel, observed),
            **receivers(measured, positive)}


if __name__ == "__main__":
    result = json.dumps(audit(), indent=2, sort_keys=True) + "\n"
    if sys.argv[1:] == ["--check"]:
        require(result == (D / "counts.json").read_text(), "published counts")
    print(result, end="")
