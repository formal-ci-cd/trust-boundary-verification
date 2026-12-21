"""Three runners share one immutable set of repaired long models."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import sys, argparse, resource, threading, time, json

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v121"))
from trial121 import cohort, require, read, emit, digest, BINARY, check_solver
from stages import NAMES, extract, solve, verify

MODELS = {
    "four": "b506fa4040fdef8d55bb6e422db83f4d026f7f9465a87e35118875663c3c9108",
    "two": "c53502a78c86c88e79f2c657944aaa91b6212ef82a4ebda55f2e17f69957c639",
}
PINS = {
    "two": "df8449c5b881ae14316e32e63a0d0baca33203e20ee1e1fe871bfb53f650cc48",
    "four": "37d5a53d93c9d630178f37d23f410bbcb538b10ec5e76d6d310f9b7566810296",
}


def inputs(root, group):
    plan = root / (group + ".json")
    folder = root / (group + "-models")
    table = folder / "rows.json"
    require(digest(plan) == PINS[group] and digest(table) == MODELS[group], "pins")
    files, expected = cohort(group)
    models = read(table)
    require(read(plan) == expected and models.keys() == expected.keys(), "membership")
    for key, r in models.items():
        d = folder / key
        require(
            digest(d / "pair.smv") == r["model"]
            and digest(d / "pair.smv.map.json") == r["mapping"]
            and all((d / n).read_bytes() == v for n, v in files[key].items()),
            "archive",
        )
    return expected, folder


def ctl(binary, smv, dest, audit, limit=1200):
    trial = verify(binary, smv, dest, "ctl", limit, audit)
    raw = read(dest / "record.json")
    result = ["unknown"] * 4
    state = trial["status"]
    if trial["answer"] != "unknown":
        result = extract(read(dest / "answer.json"))
        require("unknown" not in result, "incomplete CTL")
    else:
        try:
            text = (dest / "answer.json").read_text()
            doc, end = json.JSONDecoder().raw_decode(text)
            if (
                raw["exit"]
                and not raw["timeout"]
                and doc.get("status") == "timeout"
                and text[end:].strip().endswith("timeout")
            ):
                state = "timeout"
        except ValueError:
            pass
    return dict(
        answer=result, status=state, ms=trial["ms"], rss=trial["rss"], log=trial["log"]
    )


def main(a):
    check_solver()
    threading.stack_size(4 << 20)
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    b = a.binary.resolve()
    require(digest(b) == BINARY, "compiler")
    plan, root = inputs(a.archive, "four")
    out = a.dest / a.method
    if not a.audit:
        out.mkdir()

    def test(k):
        m = root / k / "pair.smv"
        d = out / k
        if a.method == "ctl":
            r = ctl(b, m, d, a.audit)
        else:
            data = solve(
                d,
                m,
                {"initial": "TRUE", **{q: q for q in NAMES}},
                "backward",
                1200,
                a.audit,
            )
            valid = (
                not data["timeout"]
                and data["exit"] == 0
                and data["answer"]["initial"] == "reach"
            )
            ans = [data["answer"][q] for q in NAMES] if valid else ["unknown"] * 4
            r = dict(
                answer=ans,
                status="timeout"
                if data["timeout"]
                else ("unknown" if "unknown" in ans else "completed"),
                ms=data["ms"],
                rss=data["rss"],
                log=data["log"],
            )
        return dict(**r, match=r["answer"] == plan[k]["expected"])

    rows = {}
    with ThreadPoolExecutor(a.workers) as pool:
        tasks = {
            pool.submit(test, k): k
            for k in sorted(plan, key=lambda k: -sum(plan[k]["jobs"]))
        }
        for i, f in enumerate(as_completed(tasks), 1):
            k = tasks[f]
            rows[k] = f.result()
            print(
                time.strftime("%X"),
                i,
                k,
                rows[k]["status"],
                rows[k]["match"],
                flush=True,
            )
    emit(out / "rows.json", rows)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for n in ("binary", "archive", "dest"):
        p.add_argument(n, type=Path)
    p.add_argument("method", choices=("ctl", "coi"))
    p.add_argument("--workers", type=int, default=16)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
