"""Audit complete CTL counterexamples from the frozen two-run experiment only."""

from pathlib import Path
from collections import Counter
import re, sys
from experiment import require, digest, read, emit, PIN, V
from design import generate


def atom(x):
    return "v" + x.encode().hex()


def states(text):
    matches = list(
        re.finditer(
            r"^-- specification AG !run_pair_placement\s+is false\s*$", text, re.M
        )
    )
    require(len(matches) == 1, "property window")
    body = (
        text[matches[0].end() :]
        .split("\n-- specification ")[0]
        .split("\n-- invariant ")[0]
    )
    chunks = re.split(r"-> State: ([0-9]+)\.([0-9]+) <-", body)
    require(len(chunks) > 4 and len(set(chunks[1::3])) == 1, "trace id")
    state = {}
    out = []
    for n, (seq, chunk) in enumerate(zip(chunks[2::3], chunks[3::3], strict=True), 1):
        require(int(seq) == n, "state order")
        delta = re.findall(r"^\s+(\w+) = (\S+)\s*$", chunk.split("-> Input:")[0], re.M)
        require(len(dict(delta)) == len(delta), "duplicate assignment")
        state.update(delta)
        out.append(dict(state))
    return out


def inspect(m, text, x):
    s = states(text)
    [p] = m["run_pair"]["placements"]
    [r] = m["member_receipts"]
    [member] = m["members"]
    [obj] = m["objects"]
    require(
        member["object"] == r["object"] == p["receipt"]["object"] == obj["id"], "source"
    )
    require(
        member["relative_path"]
        == r["relative_path"]
        == p["receipt"]["relative_path"]
        == "sample.txt",
        "member",
    )
    name = p["file"]
    events = {
        "generated": member["source_file"],
        "saved": obj["id"],
        "placed": p["placed"],
    }
    first = {}
    for k, sym in events.items():
        require(s[0][sym] == "FALSE", "initial " + k)
        first[k] = next(i for i, row in enumerate(s) if row[sym] == "TRUE")
    i, j, t = [first[k] for k in events]
    require(0 < i < j < t == len(s) - 1, "ordering")
    require(
        s[i - 1]["pc_j0"] == "s0"
        and s[j - 1]["pc_j0"] == "s1"
        and s[t - 1]["pc_j1"] == "s0",
        "instruction",
    )
    require(s[j]["pc_j0"] == "done" and s[t - 1]["pc_j0"] == "done", "upstream")
    require(
        all(row[member["presence"]] == row[obj["id"]] == "TRUE" for row in s[j:t]),
        "same member",
    )
    final = s[t]
    require(
        all(
            final[f] == "TRUE"
            for f in (
                name,
                name + "_shared",
                r["received"],
                p["placed"],
                "run_pair_placement",
                "transfer",
            )
        ),
        "placement",
    )
    require(
        final["event_r1"] == atom("workflow_run")
        and final["event_r0"]
        == atom("push" if x["origin"] == "main" else "pull_request"),
        "events",
    )
    expected_fork = x["origin"] == "fork"
    require((final["fork_r0"] == "TRUE") == expected_fork, "fork flag")
    if expected_fork:
        require(all(row[member["origin"]] == "TRUE" for row in s[j:t]), "source marker")
        require(
            final[name + "_untrusted"] == final[r["untrusted"]] == "TRUE",
            "receipt marker",
        )
        require(
            (final[r["scoped_write"]["contents"]] == "TRUE")
            == (x["permission"] == "write"),
            "scope",
        )
    return dict(
        first=first,
        states=len(s),
        timeline=[
            dict(
                index=n,
                source=row["pc_j0"],
                reader=row["pc_j1"],
                saved=row[obj["id"]] == "TRUE",
                placed=row[p["placed"]] == "TRUE",
                file=row[name] == "TRUE",
                shared=row[name + "_shared"] == "TRUE",
            )
            for n, row in enumerate(s)
        ],
    )


def main(d):
    frozen = read(V / "v79/summary.json")
    require(
        digest(d / "matched.json") == PIN
        and digest(d / "base/results.json") == frozen["rows"]
        and digest(d / "cli-ctl/results.json") == frozen["cli"]["ctl"]["table"],
        "snapshot",
    )
    plan = generate()
    data = read(d / "base/results.json")
    ctl = read(d / "cli-ctl/results.json")
    count = Counter()
    lengths = Counter()
    records = {}
    for k, v in ctl.items():
        require((v["answer"] == "reach") == plan[k]["expected"]["place"], "reference")
        if v["answer"] != "reach":
            continue
        folder = d / "base" / k
        m = folder / "pair.smv.map.json"
        log = d / "cli-ctl" / k / "verify.log"
        require(
            digest(log) == v["log"]
            and digest(m) == data[k]["mapping"]
            and digest(folder / "pair.smv") == data[k]["model"],
            "files",
        )
        x = plan[k]["options"]
        info = inspect(read(m), log.read_text(), x)
        count[x["origin"] + "/" + x["medium"]] += 1
        lengths[str(info["states"])] += 1
        records[k] = dict(log=v["log"], model=data[k]["model"], **info)
    require(len(records) == frozen["cli"]["ctl"]["counts"]["reach"], "cohort")
    emit(d / "witnesses.json", records)
    emit(
        d / "trace-summary.json",
        dict(
            counts=count,
            lengths=lengths,
            example="case0008",
            detail=records["case0008"],
            full=digest(d / "witnesses.json"),
        ),
    )
    print(count, lengths)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
