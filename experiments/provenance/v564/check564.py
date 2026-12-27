"""Keep observation, raw model, recorded inputs, unknowns and static diagnostics distinct."""

import sys
from pathlib import Path

from inputs564 import TAGS, D, digest, encode, need, register
from observe531 import read_file
from observe564 import collect
from trial564 import MODES, inputs


def classify(a, key):
    exists, absent = not a[key], not a["no_" + key]
    need(exists or absent, "terminal")
    return "?" if exists and absent else str(int(exists))


def audit():
    obs, real, portable, static = [
        read_file(D / (n + ".json"))
        for n in ("observed", "records", "portable", "static")
    ]
    frozen = register()
    need(
        frozen == read_file(D / "inputs.json")
        and obs["different_repositories"] is True
        and obs["different_owners"] is True
        and obs["one_pull_request"] is True
        and obs["runs"] == 24
        and obs["saved_ids"] == 14,
        "cohort",
    )
    need(
        real["exact"] is True
        and portable["exact"] is False
        and real["compiler"] == portable["compiler"]
        and real["solver"] == portable["solver"],
        "binary",
    )
    for m in (real, portable):
        need(
            set(m["rows"]) == set(MODES)
            and all(set(block) == set(TAGS) for block in m["rows"].values()),
            "all conditions",
        )
    need(
        set(obs["rows"])
        == set(static["records"])
        == set(static["inputs"])
        == set(TAGS),
        "all cases",
    )
    result = [
        "case\tobserved_receipt\tobserved_boundary\tmodel_receipt\tmodel_boundary\tno_metadata_boundary\tfree_delete_boundary\tsender\treceiver\treceived_ids\tcodeql_default\tcodeql_broad\tzizmor"
    ]
    for tag in TAGS:
        row = obs["rows"][tag]
        sender, reader = row["jobs"]["send"], row["jobs"]["collect"]
        r = int(bool(row["downloads"]))
        b = int(
            bool(r and sender["contents"] == "read" and reader["contents"] == "write")
        )
        start = int(reader["status"] != "skipped")
        need(
            row["markers"].keys() == row["downloads"].keys()
            and set(row["downloads"].values()) <= set(row["remaining"]),
            "identities",
        )
        need(
            sender["contents"] == "read"
            and sender["status"]
            == ("failure" if tag in ("failure", "stop") else "success"),
            "sender status",
        )
        need(
            reader["status"]
            == (
                "skipped"
                if tag in ("same", "guard", "stop")
                else "failure"
                if tag == "blank"
                else "success"
            ),
            "reader status",
        )
        need(
            reader.get("contents")
            == ("read" if tag == "read" else "write" if start else None),
            "permission",
        )
        need(
            r
            == int(
                tag
                in {"base", "read", "external", "both", "overwrite", "empty", "failure"}
            )
            and b == int(r and tag != "read"),
            "registered prediction",
        )
        need(row["deleted"] == (["send@1"] if tag == "overwrite" else []), "deletion")
        got = {"note": "send@3" if tag == "overwrite" else "send@1"} if r else {}
        if tag == "failure":
            got["post"] = "send@4"
        need(
            got == row["downloads"]
            and row["markers"]
            == {k: "NOTE-B" if tag == "overwrite" else "NOTE-A" for k in got},
            "generation",
        )
        flags = {}
        for mode in MODES:
            x = real["rows"][mode][tag]
            y = portable["rows"][mode][tag]
            actual = x["answers"]
            need(
                encode(actual) == encode(y["answers"])
                and len(actual) == 13
                and all(type(v) is bool for v in actual.values()),
                "portable",
            )
            req = inputs(tag, mode, "a" * 40, "sample-owner/text", "sample-org/text")
            need(
                {f: digest(v) for f, v in req.items()} == y["inputs"],
                "portable fixtures",
            )
            expected = frozen[tag] if mode == "registered" else row["hosted"]
            need(all(x["inputs"][n] == v for n, v in expected.items()), "fixture")
            need(
                ("expression" in x["diagnostics"]) == (mode == "unknown")
                and x["diagnostics"] == y["diagnostics"],
                "diagnostics",
            )
            need(
                not actual["init"]
                and not actual["terminal"]
                and actual["invalid"]
                and actual["b"] == actual["original"]
                and actual["r"] == actual["original_r"],
                "nonempty and coherent",
            )
            outcome = "".join(classify(actual, k) for k in ["r", "b", "start"])
            observed = f"{r}{b}{start}"
            if mode in ("other_origin", "wrong_commit"):
                need(
                    outcome == "000"
                    and actual["matching"] == bool(start)
                    and actual["other"] == bool(not start),
                    "pin control",
                )
            elif mode == "unknown":
                need(
                    not actual["matching"]
                    and actual["other"] == bool(not start)
                    and outcome
                    == "".join("?" if bit == "1" else "0" for bit in observed),
                    "open guard",
                )
            elif mode == "delete_free" and tag == "overwrite":
                need(
                    outcome == "???" and not actual["matching"] and not actual["other"],
                    "free delete",
                )
            else:
                need(
                    outcome == observed and not actual["matching"] and actual["other"],
                    "joint",
                )
            flags[mode] = outcome
        need(static["inputs"][tag]["hashes"] == frozen[tag], "tool fixture")
        alerts = static["records"][tag]["alerts"]
        need(
            alerts
            == {
                "default": [],
                "broad": [],
                "zizmor": [["zizmor/dangerous-triggers", [["reader.yml", 3, 3]]]],
            },
            "rule identity",
        )
        values = [
            tag,
            r,
            b,
            *flags["observed"][:2],
            flags["unknown"][1],
            flags["delete_free"][1],
            sender["status"],
            reader["status"],
            len(got),
            *[len(alerts[k]) for k in ["default", "broad", "zizmor"]],
        ]
        result.append("\t".join(map(str, values)))
    return ("\n".join(result) + "\n").encode()


if __name__ == "__main__":
    if len(sys.argv) > 1:
        need(
            encode(collect(Path(sys.argv[1]))) == (D / "observed.json").read_bytes(),
            "raw proof",
        )
    t = audit()
    if (D / "comparison.tsv").exists():
        need((D / "comparison.tsv").read_bytes() == t, "score")
    sys.stdout.buffer.write(t)
