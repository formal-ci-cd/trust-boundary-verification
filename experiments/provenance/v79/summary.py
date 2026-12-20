"""Join same-receiver bounded producer alternatives. Report every blocked and unresolved condition."""

import sys
from collections import Counter, defaultdict
from pathlib import Path
from design import generate, fixture, sha
from experiment import emit, read, digest, require, build, PIN, FIRST


def report(d, b, audit):
    info = read(d / "base/run.json")
    data = read(d / "base/results.json")
    plan = generate()
    require(
        info["binary"] == digest(b)
        and info["plan"] == PIN == digest(d / "matched.json")
        and read(d / "matched.json") == plan,
        "frozen",
    )
    require(
        digest(d / "plan.json") == FIRST and list(data) == list(plan) == info["keys"],
        "base",
    )
    original = read(d / "plan.json")
    original_controls = Counter()
    groups = defaultdict(Counter)
    paired = defaultdict(list)
    models = set()
    terms = 0
    for key, v in data.items():
        x = plan[key]["options"]
        if key in ("case0768", "case1024", "case1280"):
            files = fixture(x, True)
            require(
                original[key]["files"] == {k: sha(v) for k, v in files.items()},
                "old fixture",
            )
            old = build(b, d / "controls" / key, files, audit)
            require(old == "no-object-candidate", "old version")
            original_controls[old] += 1
        expected = plan[key]["expected"]
        require(
            v["status"] == "answered" and not v["mismatch"] and not v["unknown"],
            "case response",
        )
        require(
            all(r["answer"] == v["answers"] for r in v["methods"].values())
            and set(v["methods"]) == {"sat", "backward"},
            "two solvers",
        )
        require(
            {k: q == "reach" for k, q in v["answers"].items()} == expected, "answers"
        )
        require(digest(d / "base" / key / "pair.smv") == v["model"], "SMV")
        models.add(v["model"])
        terms += len(v["answers"])
        current = groups[x["origin"] + "/" + x["medium"]]
        current["total"] += 1
        current.update(t for t, z in v["answers"].items() if z == "reach")
        # Do not vary event, permissions, receiver bytes or scenario inside a group.
        f = plan[key]["files"]
        paired[(f["reader.yml"], f["settings.json"])].append(key)
    counts = defaultdict(Counter)
    for keys in paired.values():
        require(
            len(keys) == 8 and len({plan[k]["files"]["source.yml"] for k in keys}) == 8,
            "eight concrete alternatives",
        )
        x = plan[keys[0]]["options"]
        c = counts[x["origin"] + "/" + x["medium"]]
        c["groups"] += 1
        for name in ("save", "place", "source_fork", "scope"):
            n = sum(data[k]["answers"][name] == "reach" for k in keys)
            c["any_" + name] += bool(n)
            c["all_" + name] += n == len(keys)
            c["both_" + name] += 0 < n < len(keys)
        # Contrast a predeclared reference (material present, save disabled) with enabled storage.
        baseline = [
            k
            for k in keys
            if plan[k]["options"]["create"]
            and not plan[k]["options"]["save"]
            and plan[k]["options"]["label"] == "amber"
        ]
        require(
            len(baseline) == 1
            and data[baseline[0]]["answers"]["place"] == "unreachable",
            "control",
        )
    direct = {}
    for method in ["sat", "bdd", "ctl"]:
        q = d / ("cli-" + method) / "results.json"
        m = read(q)
        require(m.keys() == data.keys(), "CLI cases")
        direct[method] = dict(
            table=digest(q),
            counts=dict(Counter(r["answer"] for r in m.values())),
            status=dict(Counter(r["status"] for r in m.values())),
            max_rss=max(r["rss"] for r in m.values()),
        )
        require(
            all(r["answer"] == data[k]["answers"]["place"] for k, r in m.items()),
            "CLI agreement",
        )
    report = dict(
        compiler=digest(b),
        original=FIRST,
        plan=PIN,
        old_cache_control=original_controls,
        rows=digest(d / "base/results.json"),
        cases=len(data),
        distinct_models=len(models),
        terms_per_method=terms,
        groups=groups,
        fixed_receiver=dict(counts),
        cli=direct,
    )
    emit(d / "summary.json", report)
    print(dict(counts))


if __name__ == "__main__":
    report(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:] == ["--audit"])
