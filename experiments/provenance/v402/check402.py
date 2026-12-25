"""Synthetic observation controls and checks against the pinned aggregate."""

from usage402 import V, branch, check, classify, observation, read, whole_job


def probe():
    call = {"id": "sample"}
    direct = "steps.sample.outputs.x"
    for expression, expected in (
        (direct, "declared output"),
        ("steps['SAMPLE']['outputs']['x']", "declared output"),
        ("steps.sample.outputs.y", "other output"),
        ("steps.sample.conclusion", "status"),
        ("steps.sample.outcome", "status"),
        ("steps.sample.outputs[matrix.key]", "whole outputs or dynamic key"),
        ("steps[matrix.selector]", "dynamic or collection"),
        ("toJSON(steps)", "dynamic or collection"),
        ("toJSON(steps.sample)", "whole step or dynamic field"),
        ("steps.missing.outputs.x", "unresolved step"),
        ("'\"" + direct + "\"'", "no caller reference seen"),
        ("true", "no caller reference seen"),
    ):
        job = {"steps": [call, {"if": expression}]}
        check(observation(job, 0, {"x"}) == {expected})
        check(
            (whole_job(job) == "no step context")
            == (expected == "no caller reference seen")
        )
    job = {"steps": [call], "outputs": {"o": "${{ steps.sample.outputs.x }}"}}
    check(observation(job, 0, {"x"}) == {"declared output"})
    early = {"steps": [{"if": direct}, call]}
    check(observation(early, 1, {"x"}) == {"no caller reference seen"})
    check(whole_job(early) == "step context")
    check(whole_job({"steps": [{"run": "${{ broken"}]}) == "incomplete")
    check(observation({"steps": [call, call]}, 0, set()) == {"ambiguous label"})
    check(branch("github.ref == 'x'") == "ref direct string equality")
    check(branch("github.ref != 'x'") != "ref direct string equality")
    doc = {
        "runs": {"steps": [call]},
        "outputs": {"a": {"value": "${{ steps.sample.outputs.x }}"}},
    }
    data = classify(doc, [({"steps": [call]}, 0), ({"steps": [{}]}, 0)])
    check(data["output origin"] == {"direct unique step": 1})
    check(
        data["output origins by caller"]
        == {"explicit / direct unique step": 1, "anonymous / direct unique step": 1}
    )


def aggregate():
    old = read(V / "v378/summary.json")["counts"]
    summary = read(V / "v402/summary.json")
    totals = summary["inventory"]
    for reason, calls, guards in (("caller", 2, 6), ("published expression", 4, 47)):
        previous = old["trial/" + reason + "/single"]
        for area, key in (
            ("roots", "roots"),
            ("sites", "sites"),
            ("documents", "distinct bodies"),
        ):
            check(previous[area] == totals[reason + " " + key])
        check(totals[reason + " calls"] == calls)
        section = {
            k.split(" / ", 1)[1]: v
            for k, v in summary.items()
            if k.startswith(reason + " / ")
        }
        check(sum(section["internal conditions"].values()) == guards)
        check(
            sum(section["output origin"].values())
            == totals[reason + " declarations per root"]
        )
        labels = section["caller identity"]
        check(sum(labels.values()) == calls)
        for field, value in (
            ("job expressions", "no step context"),
            ("job text", "no steps marker"),
            ("downstream", "no caller reference seen"),
            ("output declarations by caller", "declares"),
        ):
            check(
                section[field]
                == {label + " / " + value: n for label, n in labels.items()}
            )
    check(
        summary["caller / output origins by caller"]["explicit / direct unique step"]
        == 1
    )
    check(summary["caller / runner only"] == {"supported OS form": 6})
    check(summary["caller / caller operand"] == {"ref direct string equality": 1})


if __name__ == "__main__":
    probe()
    aggregate()
    print("synthetic controls and aggregates ok")
