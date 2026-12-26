"""The IR job index is a symbol, not the rank in a dependency graph."""

from lift489 import require, schedule


def case(n):
    return [
        {
            "id": j,
            "needs": [f"report{int(j[6:]) - 1}"]
            if j.startswith("report") and j != "report1"
            else [],
        }
        for j in ["build", *sorted(f"report{i}" for i in range(1, n)), "inspect"]
    ]


for n in (10, 11, 22, 31, 40, 48, 56, 64, 72):
    jobs = case(n)
    require(
        [jobs[i]["id"] for i in schedule(jobs, n)]
        == [f"report{i}" for i in range(2, n)],
        n,
    )
    for broken in ("build", "report10"):
        jobs[2]["needs"] = (
            [broken] if n > 10 else ["report2" if broken == "report10" else broken]
        )
        try:
            schedule(jobs, n)
        except ValueError:
            pass
        else:
            raise ValueError(broken)
print("order 9, rejected 18")
