"""Reconcile compilation, transfer bits and the unchanged controls separately."""

from pathlib import Path

from wrappers import PIN, encode, plan, read, require, sha

P = Path(__file__).parent


def check(a, b):
    ref = plan()
    require(
        sha(encode(ref)) == PIN == a["pin"] == b["pin"]
        and a["solver"] == b["solver"]
        and a["binary"] != b["binary"],
        "tools",
    )
    require(ref.keys() == a["rows"].keys() == b["rows"].keys(), "inputs")
    for k, r in ref.items():
        src, dst = a["rows"][k], b["rows"][k]
        require(set(src) == set(dst) == {"direct", "anonymous", "named"}, k)
        require("内部id" in src["named"]["rejected"] and "bits" not in src["named"], k)
        for trial in [src["anonymous"], src["direct"], *dst.values()]:
            require(all(trial[t] == src["direct"][t] for t in ("model", "bits")), k)
            require(len(trial["bits"]) == 13 and set(trial["bits"]) <= {"0", "1"}, k)
        require(
            dst["named"]["bits"][:3]
            == "".join(
                str(int(r["expected"][t])) for t in ("saved", "denied", "privileged")
            ),
            k,
        )
    print(
        len(ref), "named models accepted after fix", 13 * len(ref), "answers identical"
    )


if __name__ == "__main__":
    check(*(read((P / (t + ".json")).read_bytes()) for t in ("before", "after")))
