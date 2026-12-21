"""Quick consistency checks on the committed summaries. No model checker or network."""

import hashlib, sys, json
from pathlib import Path
from collections import Counter

V = Path(__file__).resolve().parents[1]


def check(c, what):
    if not c:
        raise ValueError(what)


def load(n, name="summary"):
    return json.loads((V / f"v{n}" / (name + ".json")).read_bytes())


def archive(study):
    r = load(141, "replication")
    check(
        r["passed"]
        and len(r["checks"]) == 19
        and all(r["checks"].values())
        and r["traces_identical"],
        "fresh",
    )
    for n in [117, 134]:
        check(
            hashlib.sha256((V / f"v{n}/summary.json").read_bytes()).hexdigest()
            == r["summaries"][str(n)],
            "recomputed hashes",
        )
    check(study["present"]["primary"]["local_match"] == 7200, "reference")
    check(study["absent"]["primary"]["model_only_placed"] == 8, "approximation")
    check(sum(sum(x["executed"].values()) for x in study.values()) == 11904, "trials")
    for key, x in study.items():
        s = load(135)[key]["counts"]
        check(sum(x["executed"].values()) == s["identical"] == s["models"], "recompile")
    c = load(135)["present"]["counts"]
    check(c["ok"] == c["history_and_binding_checks"] == c["same_four"] == 7200, "proof")
    check(
        c["placed"]
        == c["placed_has_prior"]
        == load(134)["total"]["pr_placement"]["n"]
        == 240,
        "witness",
    )
    check(
        c["write"] == load(134)["total"]["pr_placement_contents_write"]["n"] == 120,
        "scoped",
    )
    check(sum(load(134)["tampering"].values()) == 24, "negative")


def counts(study):
    allrows = load(143)["all"]
    index = load(144)
    rc = load(147)
    check(
        index["replica_identical"] and index["runs"] == allrows["raw_rows"] == 7200,
        "raw",
    )
    check(index["observations"] == allrows["observation"]["n"] == 6688, "distinct")
    check(index["scenarios"] == allrows["scenario"]["n"] == 4960, "scenarios")
    check(index["pairs"] == allrows["pair"]["n"] == 2192, "pairs")
    for n in ["pair", "observation", "scenario"]:
        bins = allrows[n]["sizes"]
        check(
            sum(int(k) * v for k, v in bins.items()) == 7200
            and sum(bins.values()) == allrows[n]["n"],
            "duplicates",
        )
    for i, name in enumerate(["origin", "saved", "placed", "write"]):
        check(
            study["present"]["primary"][name] == allrows["raw_reached"][name],
            "original stage",
        )
        check(
            sum(v for k, v in index["subjects"].items() if k[i] == "1")
            == allrows["observation"][name]["some"],
            "distinct stage",
        )
    for n in ["placed", "write"]:
        check(
            index[n]["mixed"] == allrows["pair"][n]["mixed"]
            and index[n]["all"] + index[n]["mixed"] == allrows["pair"][n]["some"],
            "aggregation",
        )
    v = index["variation"]
    check(
        sum(v.values()) == index["pairs"]
        and v["settings"] + v["settings+target"] == load(145)["single_setting_flip"],
        "contrasts",
    )
    check(
        rc["smv"]
        == allrows["unique_smv"]
        == rc["counts"]["files"]["subjects"]["n"]
        == 6448,
        "same models",
    )
    check(
        rc["model_comparison"] == {"same_model": index["observations"]}, "normalization"
    )


def paths():
    ref = load(130)
    parts = load(132)
    total = Counter()
    for group in ["122", "124", "128"]:
        r = ref[group]["counts"]
        x = parts[group]["counts"]
        check(
            r["warnings"] == x["reference_error"] == r["selector_errors"]
            and not r["extra"]
            and not r["missed"],
            "diagnostic",
        )
        check(x["models"] == x["error_models"] + x["identical_models"], "models")
        check(x["conditions"] == r["conditions"], "cohort")
        total.update(x)
    check(
        total["conditions"] == 2163
        and total["reference_error"] == 54
        and total["changed_pair"] == 6,
        "selectors",
    )
    pre = load(137)
    follow = load(138)
    selection = load(140)["groups"]
    check(
        pre["rows"] == follow["hashes"]["old"]
        and pre["status"]["miss_old_only"]
        == follow["groups"]["old_target"]["initial_differences"]
        == 96,
        "prediction",
    )
    check(
        selection["panel"]["default"]["old_normal"] == 96
        and selection["panel"]["required"]["old_normal"] == 0
        and selection["panel"]["required"]["old"] == 96,
        "nonselection",
    )
    check(selection["all"]["changes"]["pr_placement"] == 0, "robust")


def large():
    data = load(142, "base")
    proof = load(146)["groups"]
    for n, size in [("two", 36), ("four", 96)]:
        r = data[n]
        check(
            r["current"]["complete"] == size
            and r["coi"]["complete"] == size
            and r["coi_vs_current"] == {"paired": size, "mismatch": []},
            "four properties",
        )
        check(
            r["blocked_control"] == {"blocked": size}
            and r["totality"] == {"total": size},
            "totality",
        )
        q = proof[n]
        check(
            q["n"]
            == q["negative_rejected"]
            == q["states"]["verified"]
            == r["current"]["reached"][2],
            "replay",
        )
        check(q["verified_write"] == r["current"]["reached"][3], "write")
    check(
        data["four"]["ctl"]["complete"] == 24
        and data["four"]["ctl"]["states"]["timeout"] == 72,
        "short limit",
    )


def extensions():
    small = load(152)
    cohort = load(143)["all"]["observation"]
    check(not small["failures"], "incomplete replays")
    q = small["counts"]
    check(
        q["all"] == q["equal"] == cohort["n"]
        and q["verified"]
        == q["bad_trace_rejected"]
        == q["positive"]
        == cohort["placed"]["some"],
        "small traces",
    )
    check(
        q["write"] == cohort["write"]["some"]
        and q["opaque"] == cohort["placed"]["only_opaque"]
        and q["writer_opaque"] == cohort["write"]["only_opaque"],
        "small trace groups",
    )
    base, full = load(142, "base"), load(142, "full")
    extra = full["four"].pop("extended")
    check(base == full, "only add the extended panel")
    check(
        extra["initial"]["complete"] == 2
        and extra["end"]["complete"] == 6
        and extra["end"]["states"]["timeout"] == 6,
        "12 cases",
    )
    check(
        extra["vs_current"] == {"paired": 6, "mismatch": []}
        and extra["vs_short"] == {"paired": 2, "mismatch": []},
        "extension overlap",
    )
    check(
        not extra["phase_mismatches"]
        and extra["phase"]["states"] == {"completed": 3, "timeout": 3},
        "interactive",
    )
    nofsm = load(148)
    matched = load(150)
    check(
        nofsm["limit"] == 10800
        and matched["limit"] == 6000
        and len(matched["trials"]) == 24,
        "limits",
    )
    counts = Counter()
    late = set()
    for k, r in nofsm["details"].items():
        old = extra["details"][k + "-phase"]
        check(old["answer"] == r["answer"], "phase vs no-fsm")
        if old["status"] == "timeout":
            check(
                r["status"] == "timeout"
                and old["last"] == "BEGIN139_total"
                and r["last"] == "BEGIN139_primary",
                "timeout locations",
            )
            late.add(k)
        else:
            check(
                r["status"] == "complete" and r["answer"] == r["reference"],
                "paired phase",
            )
        for mode in ("ctl", "backward"):
            for flag in [0, 1]:
                x = matched["trials"][f"{k}-{mode}-{flag}"]
                check(
                    x["model"] == r["model"]
                    and x["ref"] == r["reference"]
                    and x["method"] == mode
                    and int(x["coi"]) == flag,
                    "controlled comparison",
                )
                if x["status"] == "complete":
                    check(
                        x["answer"] == x["ref"] and x["last"] == "END139_primary",
                        "paired verdict",
                    )
                    counts[mode, flag] += 1
                else:
                    check(
                        x["status"] == "timeout"
                        and x["last"] == "BEGIN139_primary"
                        and x["answer"] == "unknown",
                        "unanswered",
                    )
    check(late == {"c002", "c091", "c092"}, "slow cases")
    check(
        counts
        == {("ctl", 0): 3, ("ctl", 1): 6, ("backward", 0): 6, ("backward", 1): 6},
        "matched arms",
    )


if __name__ == "__main__":
    study = load(131)
    archive(study)
    counts(study)
    paths()
    large()
    extensions()
    print(
        "Primary rows, denominators, selector controls, long four-stage checks and replay summaries agree."
    )
    if len(sys.argv) == 2:
        sys.path.insert(0, str(V / "v145"))
        from contrast145 import load as read_archive, profile

        q = profile(*read_archive(Path(sys.argv[1])))
        check(q == load(145), "ZIP and contrasts")
        print("ZIP verified.")
