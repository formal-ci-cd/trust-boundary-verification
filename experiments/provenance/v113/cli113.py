"""Exercise the public four-window interface using only explicitly pinned synthetic models."""

from pathlib import Path
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import sys, resource, threading, time, argparse, json, re

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v101"))
from stages import check_solver, read, digest, require, emit, NAMES
from joint import named


def one(b, src, d, record, limit, audit):
    m = src / "pair.smv"
    j = m.with_suffix(".smv.map.json")
    require(digest(m) == record["model"] and digest(j) == record["mapping"], "archive")
    cmd = [
        str(b),
        "verify",
        str(m.resolve()),
        "--log",
        "check.log",
        "--safety-only",
        "bdd-stages",
        "--timeout",
        str(limit),
    ]
    raw = d / "answer.json"
    log = d / "check.log"
    if not audit:
        d.mkdir()
        state = named.run_process(cmd, d, raw, None, limit + 25)
        emit(
            d / "record.json",
            dict(
                cmd=cmd,
                binary=digest(b),
                check=digest(log) if log.exists() else None,
                **state,
            ),
        )
    state = read(d / "record.json")
    require(
        digest(raw) == state["log"]
        and state["cmd"] == cmd
        and state["binary"] == digest(b)
        and state["check"] == (digest(log) if log.exists() else None),
        "check",
    )
    result = dict(
        answer=["unknown"] * 4,
        status="no-response",
        log=state["check"],
        ms=state["elapsed_ms"],
    )
    try:
        report, stop = json.JSONDecoder().raw_decode(raw.read_text())
    except ValueError:
        return result
    result["status"] = report["status"]
    if state["exit"] or state["timeout"] or report["exit_code"] != 0:
        require(set(report["pr_stages"].values()) == {"unknown"}, "partial result")
        return result
    require(
        not raw.read_text()[stop:].strip()
        and report["status"] == "completed-safety-only"
        and report["initial_states_nonempty"] is True
        and report["totality_checked"] is False
        and report["mode"] == "bdd-stages",
        "success",
    )
    require(
        set(report["pr_stages"]) == set(NAMES)
        and report["property"] == "no_pr_placement"
        and report["reachability"] == report["pr_stages"]["pr_placement"],
        "primary",
    )
    text = log.read_text().split("--- safety-only commands ---")[0]
    tags = ["INITIAL", "CONTEXT", "SAVED", "TARGET", "WRITE", "DONE"]
    require(re.findall(r"TBV_WINDOW_(\w+)", text) == tags, "boundaries")
    values = []
    for i, n in enumerate(["tbv_initial_probe", *NAMES]):
        window = text.split("TBV_WINDOW_" + tags[i])[1].split(
            "TBV_WINDOW_" + tags[i + 1]
        )[0]
        [v] = re.findall(r"-- invariant !(\w+)\s+is (true|false)\s*$", window, re.M)
        require(v[0] == n, "symbol")
        values.append("reach" if v[1] == "false" else "unreachable")
    require(
        values[0] == "reach"
        and values[1:]
        == [
            {"reachable": "reach", "unreachable": "unreachable"}[report["pr_stages"][n]]
            for n in NAMES
        ],
        "polarity",
    )
    result["answer"] = values[1:]
    return result


def main(a):
    check_solver()
    threading.stack_size(4 << 20)
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    s = a.archive
    b = a.binary.resolve()
    require(digest(b) == a.pin, "executable")
    long = a.section == "long"
    folder = s / "stage102/models" if long else s / "stage101" / a.section
    pin = (
        "57b39d94f7faa55c904fe0662c6fa82b3d27adfad0b9907bd3c423e7af029a84"
        if long
        else read(V / "v101/summary.json")["hashes"][a.section]
    )
    require(digest(folder / "rows.json") == pin, "source")
    previous = read(folder / "rows.json")
    if long:
        require(
            digest(s / "stage102/coi/rows.json")
            == "3b1ce31f21937bcefdeca80a795ff2446662d26174e0f81764d38bb3cc2c3c03",
            "prior",
        )
    expected = read(s / "stage102/coi/rows.json") if long else previous
    keys = sorted(previous, key=lambda k: -(folder / k / "pair.smv").stat().st_size)
    out = a.root / a.section
    if not a.audit:
        out.mkdir()
    data = {}
    with ThreadPoolExecutor(a.workers) as pool:
        work = {
            pool.submit(
                one, b, folder / k, out / k, previous[k], 1200 if long else 120, a.audit
            ): k
            for k in keys
        }
        for i, f in enumerate(as_completed(work), 1):
            k = work[f]
            r = f.result()
            data[k] = dict(
                **r, match=r["answer"] == expected[k]["result" if long else "full"]
            )
            if i % (4 if long else 128) == 0:
                print(
                    time.strftime("%X"),
                    i,
                    Counter(row["match"] for row in data.values()),
                    flush=True,
                )
    emit(out / "rows.json", data)
    print(
        a.section, len(data), Counter((r["match"], r["status"]) for r in data.values())
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "archive", "root"):
        p.add_argument(k, type=Path)
    p.add_argument("section", choices=["base", "jobs", "revision", "long"])
    p.add_argument("--pin", required=True)
    p.add_argument("--workers", type=int, default=12)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
