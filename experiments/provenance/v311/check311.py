"""Treat missing entries as measurement errors, never as zero findings."""

from copy import deepcopy

from compare311 import P, need, read, summarize


def check():
    alerts = read((P / "scanners.json").read_bytes())
    observed = read((P / "observed.json").read_bytes())
    expected = read((P / "summary.json").read_bytes())
    need(summarize(alerts, observed) == expected, "saved observations")
    changed = [r for r in expected["contrasts"] if r["from"][4] != r["to"][4]]
    need(
        [
            len(changed),
            sum(not x["signature_changed"] for x in changed),
            sum(not x["positions_changed"] for x in changed),
        ]
        == [4, 3, 2],
        "policy contrasts",
    )
    for fault in (
        "missing pair",
        "missing suite",
        "non-boolean",
        "diagnostic",
        "tool hash",
    ):
        scan = deepcopy(alerts)
        model = deepcopy(observed)
        row = model["rows"]["11-job-base-read"]
        if fault == "missing pair":
            scan["alerts"].popitem()
        elif fault == "missing suite":
            next(iter(scan["alerts"].values())).pop("default")
        elif fault == "non-boolean":
            row["values"][-1] = 1
        elif fault == "diagnostic":
            row["diagnostics"].append("expression")
        else:
            model["tools"][0] = "changed"
        try:
            summarize(scan, model)
        except ValueError:
            continue
        raise ValueError(fault)
    altered = deepcopy(observed)
    altered["rows"]["11-job-base-read"]["values"][-1] = False
    need(
        summarize(alerts, altered)["unmatched"] == ["11-job-base-read"], "changed value"
    )
    print("5 rejected, 1 mismatch located")


if __name__ == "__main__":
    check()
