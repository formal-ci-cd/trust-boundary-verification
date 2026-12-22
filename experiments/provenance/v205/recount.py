"""Keep original timeouts distinct from independent runs with different flags."""

from pathlib import Path

from remaining import V, need, read


def verify(rows):
    prior = read(V / "v200/trials.json")["results"]
    factor = read(V / "v201/long.json")["factor"]
    completed = read(V / "v199/long.json")
    keys = [k for k, v in prior.items() if v["status"] == "timeout"]
    need(
        len(keys) == 3
        and {k + "-" + mode for k in keys for mode in ("with", "without")}
        == rows.keys(),
        "censored set",
    )
    for k in keys:
        light = rows[k + "-without"]
        heavy = rows[k + "-with"]
        need(
            light["probe"] == heavy["probe"] == prior[k]["probe"] == factor[k]["probe"],
            "SMV",
        )
        need(
            light["total"]
            and light["status"] == "ok"
            and light["answers"]
            == factor[k]["df"]["answers"]
            == factor[k]["df_coi"]["answers"]
            and len(light["answers"]) == 8,
            "guarded",
        )
        if heavy["status"] == "ok":
            need(
                heavy["total"]
                and heavy["answers"] == light["answers"]
                and set(heavy["evidence"]) == {"object_0", "object_1"},
                "traces",
            )
            need(all(0 < i < j for i, j in heavy["evidence"].values()), "order")
        else:
            need(
                heavy["status"] == "timeout"
                and heavy["ms"] >= 5400000
                and heavy["answers"] is None
                and "evidence" not in heavy,
                "timeout",
            )
            need(
                completed[k]["probe"] == light["probe"]
                and set(completed[k]["evidence"]["ends"]) == {"object_0", "object_1"},
                "other experiment",
            )
        print(
            k,
            round(light["ms"] / 1000, 2),
            heavy["status"],
            round(heavy["ms"] / 1000, 2),
            round(heavy["rss"] / 2**20, 1),
        )


if __name__ == "__main__":
    verify(read(Path(__file__).with_name("results.json")))
