"""Recount saved fields. The displayed endpoint is observed, never a required branch choice."""

import argparse
import gzip
import json
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
P = "no_delivery_object_0_"
TERMINALS = ("gain", "plain", "missing")


def cli(path):
    fixed = json.loads((V / "v439/panel.json").read_bytes())
    cases = json.loads(path.read_bytes())["rows"]
    assert set(cases) == {f"NZp-000-{guard}-rw-0" for guard in ("AF", "SF")}
    for k, row in cases.items():
        joint = "-AF-" in k
        assert row["model"] == fixed[k]["model"] and row["same_model"]
        assert row["sent"]["reachable"] and row["sent"]["both_from_same_initial"]
        entry = row["sent"]["from_entry"]
        assert all(entry[n] is True for n in TERMINALS)
        assert entry["both_received"] is joint and entry["three"] is joint
        assert row["reachable"][P + "saved_entry_both_received"]
        for name, reached in row["reachable"].items():
            if name.startswith(P):
                assert reached is (name in fixed[k]["positive"])
        reports = row["observations"]
        full, answers, single = [reports[n] for n in ("ordinary", "answers", "single")]
        assert full["questions"] == answers["questions"] == 84
        assert full["witnesses"] == full["false"] == answers["false"]
        assert answers["witnesses"] == 0 and answers["paths"] == {}
        assert single["questions"] == 1 and single["false"] == single["witnesses"] == int(joint)
        assert set(single["paths"]) == ({P + "sent_entry_three"} if joint else set())
        assert set(full["paths"]) == {n for n, hit in row["reachable"].items() if hit}
        for mode, run in reports.items():
            assert run["status"] in ("completed-with-unknown-coverage", "completed-within-finite-model")
            for name, w in run["paths"].items():
                assert w["states"] >= 1
                first = w["first"]
                assert all(t is None or type(t) is int and 0 <= t < w["states"] for t in first.values())
                ends = [n for n in TERMINALS if first[n] is not None]
                assert len(ends) == int(first["end"] is not None)
                print(k, mode, name, w["states"], ends or "no terminal")
    arms = json.loads(gzip.decompress((V / "v437/pilot.json.gz").read_bytes()))["NZp-000-AF-rw-0-0"]
    assert {code: v[3] for code, v in arms.items()} == {"00": "missing", "01": "gain", "10": "plain", "11": "gain"}
    assert len({tuple(v[:2]) for v in arms.values()}) == 1


def ui(path, strict):
    view = json.loads(path.read_bytes())
    rows = view["rows"]
    assert len(rows) == 15
    for status in ("timeout", "empty-initial-domain", "empty-ctl-initial-domain",
                   "non-total-model", "verification-failed"):
        pair = [r for r in rows if r["status"] == status and r["code"] == 1]
        assert {r["value"] for r in pair} == {True, False}
        assert pair[0]["line"] == pair[1]["line"]
    for r in rows:
        if not r["status"].startswith("completed-") or r["code"] or not r["init"]:
            assert not r["verdict"] and not r["traces"]
    positive, = [r for r in rows if r["status"] == "completed-with-unknown-coverage"]
    assert positive["traces"] == 1
    inconsistent, = [r for r in rows if r["status"].startswith("completed-") and not r["ctl"]]
    observed = {"inconsistent_ctl_shows_expression": inconsistent["verdict"],
                "old_expression": view["changed"]["previousExpressionVisible"],
                "old_path": view["changed"]["previousPathVisible"]}
    print(observed)
    if strict:
        assert not any(observed.values()), observed


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", type=Path, default=D / "results.json")
    parser.add_argument("--view", type=Path, default=D / "view.json")
    parser.add_argument("--strict-ui", action="store_true")
    args = parser.parse_args()
    cli(args.results)
    ui(args.view, args.strict_ui)
