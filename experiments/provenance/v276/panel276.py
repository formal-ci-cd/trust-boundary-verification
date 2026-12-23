"""A paired, size-stratified experiment selected after the serial-control comparison."""

import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v273"))
import json

from reference273 import frozen, material, predict, require, sha

PROP = {
    "saved": "denied_artifact_available",
    "restore": "denied_artifact_restored",
    "write": "denied_artifact_restored_contents_write",
    "yes": "denied_outcome_saved_yes",
    "no": "denied_outcome_saved_no",
    "branch": "denied_outcome_saved_branch",
    "sent_no": "denied_outcome_sent_no",
    "sent_branch": "denied_outcome_sent_branch",
}


def inputs(n, chain, kind):
    y = material("RA" + kind, "failure", True)
    for i in range(1, n):
        needs = f"    needs: report{i - 1}\n" if chain and i > 1 else ""
        y["source.yml"] += f"""  report{i}:
{needs}    runs-on: ubuntu-latest
    steps:
      - run: echo note > report.txt
      - uses: actions/upload-artifact@v4
        with:
          name: report-{i}
          path: report.txt
""".encode()
    cfg = json.loads(y["settings.json"])
    cfg.update(
        trace_run_pair=[0, 1],
        trace_pr_placement="outcomes",
        disable_cancel_input=True,
        denied_artifact_route={
            "from_job": "build",
            "from_step": 6,
            "to_job": "inspect",
            "to_step": 0,
            "name": "sample",
        },
    )
    y["settings.json"] = frozen(cfg)
    return y


def design():
    cases = {}
    for n in (1, 4, 10, 16, 22, 28, 31):
        for chain in [False, True] if n > 1 else [False]:
            control = inputs(n, chain, "K")
            for kind in ("K", "R"):
                y = inputs(n, chain, kind)
                require(
                    y["reader.yml"] == control["reader.yml"]
                    and y["settings.json"] == control["settings.json"],
                    "receiver fixed",
                )
                changes = [
                    (l, r)
                    for l, r in zip(
                        control["source.yml"].splitlines(),
                        y["source.yml"].splitlines(),
                        strict=True,
                    )
                    if l != r
                ]
                require(
                    changes
                    == (
                        [
                            (
                                b"        continue-on-error: true",
                                b"        continue-on-error: false",
                            )
                        ]
                        if kind == "R"
                        else []
                    ),
                    "one line",
                )
                e = predict("RA" + kind, "failure", True)[2]
                expected = [e[i] for i in (0, 1, 2, 4, 5, 6, 10, 11, 13)]
                require(
                    expected
                    == [
                        True,
                        True,
                        True,
                        True,
                        True,
                        kind == "R",
                        kind == "K",
                        False,
                        True,
                    ],
                    "theory",
                )
                k = f"{n:02d}-" + ("chain" if chain else "wide") + "-" + kind
                cases[k] = {
                    "args": [n, chain, kind],
                    "hashes": {t: sha(blob) for t, blob in y.items()},
                    "expected": expected,
                }
    require(len(cases) == 26, "registry")
    return cases


if __name__ == "__main__":
    print(sha(frozen(design())))
