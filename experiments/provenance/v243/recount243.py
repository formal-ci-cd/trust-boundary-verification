"""Compare terminal reachability with the predictions for the two frozen guards."""

from pathlib import Path

from hidden243 import V, cases, read, require


def recount():
    prior = read((V / "v225/answers.json").read_bytes())
    fixed = prior | read((V / "v226/observations.json").read_bytes())["changed"]
    records = read(Path(__file__).with_name("results.json").read_bytes())
    ref = {k: e for k, _, e, t in cases() if t == "independent"}
    require(len(ref) == 20 and records.keys() == ref.keys(), "rows")
    diffs = []
    for k, row in records.items():
        for role, version in [("before", prior), ("after", fixed)]:
            r = row[role]
            a = r["answers"]
            require(
                r["model"] == version[k]["model"]
                and a["end"]
                and a["yes"] == a["restore"] == ref[k]["restore"],
                k,
            )
            if k in ["v224-12", "v224-13"]:
                yes = k == "v224-13"
                require(
                    a["f"]
                    and not a["fork"]
                    and a["f_yes"] == yes
                    and a["f_no"] == a["no"] == (not yes or role == "before"),
                    "checkpoint",
                )
                if role == "before":
                    require(
                        a["on"]
                        and a["off"]
                        and a["on_yes"] == yes
                        and a["on_no"] != yes
                        and a["off_no"]
                        and not a["off_yes"],
                        "fixed expression",
                    )
            else:
                require(
                    row["before"]["probe"] == row["after"]["probe"]
                    and row["before"]["answers"] == row["after"]["answers"],
                    "unchanged",
                )
        if row["before"]["answers"]["no"] != row["after"]["answers"]["no"]:
            diffs.append(k)
    return {
        "n": len(records),
        "changed_no": diffs,
        "changed_yes": sum(
            r["before"]["answers"]["yes"] != r["after"]["answers"]["yes"]
            for r in records.values()
        ),
    }


if __name__ == "__main__":
    print(recount())
