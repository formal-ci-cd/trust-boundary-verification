"""Offline, exact-scope checks. With a run directory also validate all 119 raw answers."""

import sys
from itertools import product
from pathlib import Path

from check556 import D, atom, digest, encode, log_values, need, read_file, spec
from temporal556 import generate

tags = ("zero", "a", "b", "both")


def binding():
    members = []
    receipts = []
    variables = []
    for index, f in enumerate(["a.txt", "b.txt"]):
        item = {"object": "object_0", "relative_path": f}
        members.append({**item, "presence": f"object_0_member_{atom(f)}_present"})
        receipts.append(
            {
                **item,
                "job": 1,
                "step": 0,
                "received": f"member_receipt_{index}",
                "destination": "/workspace/recv/" + f,
            }
        )
        for i, folder in enumerate(["out", "recv"]):
            variables.append(f"file_j{i}_" + atom("/workspace/" + folder + "/" + f))
    return {
        "ir": {
            "jobs": [
                {
                    "id": "build",
                    "steps": [
                        {"operations": [{"kind": k}]}
                        for k in ["Checkout", "Opaque", "Upload"]
                    ],
                },
                {"id": "consume"},
            ]
        },
        "variables": variables,
        "members": members,
        "member_receipts": receipts,
        "objects": [{"id": "object_0"}],
        "object_receipts": [
            {"job": 1, "step": 0, "object": "object_0", "received": "object_receipt_0"}
        ],
    }


def verify(root, raw=False):
    observed = read_file(D / "observed.json")
    src = digest((D / "generation.yml").read_bytes())
    expected = []
    for choice, value in zip("ab", ["ALPHA", "BETA"], strict=True):
        files = [choice + ".txt"]
        expected.append(
            {
                "choice": choice,
                "before": files,
                "zip": files,
                "text": value,
                "matched_id_and_digest": True,
                "both_jobs_success": True,
                "read": {k: "success" if choice == k else "failure" for k in "ab"},
            }
        )
    need(encode(observed) == encode({"yaml": src, "rows": expected}), "observations")
    doc = read_file(root / "results.json")
    before = read_file(root / "before.json")
    if raw:
        for f in ["results.json", "before.json"]:
            actual = read_file(root / f)
            reference = read_file(D / f)
            for name in ["solver", "compiler"]:
                actual.pop(name)
                reference.pop(name)
            need(encode(actual) == encode(reference), f)
        need(digest((root / "pair.smv").read_bytes()) == before["model"], "model")
    need(doc["yaml"] == src and set(doc["rows"]) == {"all", "pushed"}, "cases")
    need(
        doc["compiler"] == before["compiler"] and doc["solver"] == before["solver"],
        "binaries",
    )
    answers = {
        "terminal": True,
        "saved": True,
        "joint": True,
        "no_object": True,
        "lost": False,
        "restricted": True,
        "unexpected": False,
    }
    answers.update(
        {k + "_" + t: True for k, t in product(["sink", "source", "reads"], tags)}
    )
    answers.update({f"pair_{a}_{b}": a == b for a, b in product(tags, repeat=2)})
    complete = "completed-with-unknown-coverage"

    def rawcheck(sub, probes, sha, filename):
        if raw:
            p = root / sub
            need(digest((p / filename).read_bytes()) == sha, filename)
            need(
                encode(
                    log_values(
                        (p / "solver.log").read_text(), (p / "response").read_text()
                    )
                )
                == encode(probes),
                sub,
            )

    for scope, row in doc["rows"].items():
        need(row["smv"] == before["model"] and row["status"] == complete, "model")
        need(
            encode(row["settings"]) == encode(read_file(D / "settings.json"))
            and row["receipt_candidate"] is True,
            "settings",
        )
        need(
            row["definitions"] == spec(binding(), scope)
            and encode(row["positive"]) == encode(answers),
            "end",
        )
        probes = {"AG !observed_" + t: not v for t, v in answers.items()}
        verified = {
            "nonempty": True,
            "ctl_nonempty": True,
            "deadlock_free": True,
            "answers_only": True,
            "exit_code": 0,
            "invariants": probes,
        }
        need(encode(row["verification"]) == encode(verified), "solver")
        rawcheck(scope, probes, row["probe"], "probe.smv")
    state, q = generate(binding())
    need(
        before["definitions"] == state
        and before["queries"] == q
        and before["status"] == complete,
        "temporal",
    )
    positive = {
        "bad_zero",
        "blocked_zero",
        "lost_zero",
        "swap_a",
        "swap_b",
        "unconditioned",
        "other_seen",
        "other_receipt",
        "empty_seen",
        "empty_blocked",
        "filtered_seen",
        "filtered_without",
    }
    positive.update(p + "_" + t for p, t in product(["ok", "exists"], tags))
    need(
        len(answers) == 35
        and len(q) == len(set(q.values())) == 49
        and positive <= set(q),
        "counts",
    )
    need(
        encode(before["reach"]) == encode({k: k in positive for k in q}),
        "temporal answers",
    )
    rawcheck(
        "before-upload",
        {expr: k not in positive for k, expr in q.items()},
        before["probe"],
        "study.smv",
    )
    print(
        "v556: 2 hosted observations, 70 end-state and 49 temporal answers. Unknown coverage retained. Raw solver replay:",
        raw,
    )


if __name__ == "__main__":
    verify(D)
    if len(sys.argv) > 1:
        verify(Path(sys.argv[1]), True)
