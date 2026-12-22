import argparse
import json
import re
import resource
import shutil
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from paths196 import check, frames, need, preserves, target
from scaling189 import build, design, digest, dump, named, read, record, sha

SIZES = {
    "short": [0, 12, 24, 48, 72, 96, 120, 144],
    "long": [168, 192, 216, 240, 252],
    "pilot": [0, 6],
}


def ctl(expr):
    return f"""set cone_of_influence
read_model -i all.smv
go
check_ctlspec -p "{expr}"
show_traces -t
quit -x
""".encode()


def completion(key):
    return f"""read_model -i all.smv
go_bmc
read_trace {key}.xml
execute_partial_traces -e sat 1
execute_traces -e sat 2
show_traces -p 4 -d -o {key}-full.xml 2
quit -x
""".encode()


def complete_log(body, n):
    need(
        re.findall(r"(?m)^([0-9]+) steps performed\.$", body) == [str(n - 1)], "length"
    )
    for text in [
        "Trace is stored at 1 index",
        "Trace was successfully completed.",
        "New complete trace is stored at 2 index.",
        "Trace 2 execution completed successfully.",
    ]:
        need(body.count(text) == 1, "execution " + text)
    need(
        not re.search(
            r"\b(error|failed|aborting|undefined|invalid|fatal)\b", body, re.IGNORECASE
        ),
        "diagnostic",
    )


def process(root, base, b, key, entry, audit, limit, same_actors=False):
    original = base / key
    props, stats = build(original, b, entry, True, None)
    prev = read(original / "row.json")
    need(
        all(prev[k] == v for k, v in stats.items()) and stats["totality"] == "total",
        "model binding",
    )
    m = read(original / "pair.smv.map.json")
    path = root / (key + ".zip")
    if not audit:
        with tempfile.TemporaryDirectory(dir=root) as temp:
            d = Path(temp)
            shutil.copyfile(original / "all.smv", d / "all.smv")

            def launch(name, script):
                p = d / (name + ".cmd")
                p.write_bytes(script)
                cmd = (
                    ["NuSMV", "-dynamic", "-int"]
                    if name == "coi"
                    else ["NuSMV", "-int"]
                )
                status = named.run_process(cmd, d, d / (name + ".log"), p, limit)
                dump(d / (name + ".json"), {"command": cmd, **status})
                return status["exit"] == 0 and not status["timeout"]

            script = ctl(props[-1])
            if same_actors or entry["expected"][-1]:
                script = script.replace(
                    b"quit -x", b"show_traces -d -p 4 -o seed.xml 1\nquit -x"
                )
            try:
                if (
                    launch("coi", script)
                    and (d / "seed.xml").is_file()
                    and launch("seed", completion("seed"))
                    and (d / "seed-full.xml").is_file()
                ):
                    (d / "alt.xml").write_bytes(
                        target(
                            (d / "seed-full.xml").read_bytes(),
                            m,
                            same_actors=same_actors,
                        )
                    )
                    launch("alt", completion("alt"))
            except (StopIteration, ValueError, KeyError) as e:
                (d / "rejection").write_text(repr(e))
            with zipfile.ZipFile(
                path, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=2
            ) as z:
                for f in d.iterdir():
                    z.write(f, f.name)
    out = {"probe": stats["probe"], "archive": sha(path)}
    with zipfile.ZipFile(path) as z:

        def get(k):
            return z.read(k)

        def log(name, cmd, script):
            rec = json.loads(get(name + ".json"))
            need(
                get(name + ".cmd") == script
                and rec["command"] == cmd
                and rec["log"] == digest(get(name + ".log")),
                "audit",
            )
            out[name] = [rec["elapsed_ms"], rec["rss_bytes"]]
            need(not rec["timeout"] and rec["exit"] == 0, "timeout or error")
            return get(name + ".log").decode()

        need(digest(get("all.smv")) == stats["probe"], "probe")
        query = props[-1]
        command = ctl(query)
        if same_actors or entry["expected"][-1]:
            command = command.replace(
                b"quit -x", b"show_traces -d -p 4 -o seed.xml 1\nquit -x"
            )
        try:
            body = log("coi", ["NuSMV", "-dynamic", "-int"], command)
            [answer] = re.findall(
                r"-- specification (.+?)\s+is (true|false)\s*$", body, re.MULTILINE
            )
            need(
                answer[0] == query
                and not re.search(
                    r"\b(error|undefined|aborting|fatal|unknown command)\b",
                    body,
                    re.IGNORECASE,
                ),
                "query",
            )
            out["branch"] = answer[1] == "false"
            if same_actors:
                marker = (
                    "There is 1 trace currently available."
                    if out["branch"]
                    else "There are no traces currently available."
                )
                need(marker in body, "trace availability")
            if out["branch"]:
                for name in ("seed", "alt"):
                    body = log(name, ["NuSMV", "-int"], completion(name))
                    full = frames(get(name + "-full.xml"), m, True)
                    complete_log(body, len(full[0]))
                    preserves(frames(get(name + ".xml"), m, False), full)
                need(
                    get("alt.xml")
                    == target(get("seed-full.xml"), m, same_actors=same_actors),
                    "suffix target",
                )
                out["evidence"] = check(get("seed-full.xml"), get("alt-full.xml"), m)
        except (KeyError, ValueError, StopIteration) as e:
            out["unknown"] = repr(e)
    return out


def main(a):
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    b = a.binary.resolve()
    meta = read(a.base / "metadata.json")
    ref = design(SIZES[a.group])
    need(
        meta["pin"] == sha(a.base / "plan.json") and read(a.base / "plan.json") == ref,
        "population",
    )
    if not a.audit:
        a.dest.mkdir()
    need(
        meta["solver"] == sha(Path(shutil.which("NuSMV"))) and meta["binary"] == sha(b),
        "identity",
    )
    rows = {}
    with ThreadPoolExecutor(a.workers) as pool:
        todo = {
            pool.submit(
                process, a.dest, a.base, b, k, r, a.audit, a.limit, a.same_actors
            ): k
            for k, r in ref.items()
        }
        for f in as_completed(todo):
            k = todo[f]
            rows[k] = f.result()
            if not a.audit:
                print(
                    k, rows[k].get("branch"), rows[k].get("unknown", "ok"), flush=True
                )
    record(a.dest / "results.json", rows, a.audit)
    print(
        len(rows),
        "total",
        sum("evidence" in v for v in rows.values()),
        "confirmed",
        sum(v.get("branch") != ref[k]["expected"][-1] for k, v in rows.items()),
        "disagreements or missing",
        sum("unknown" in v for v in rows.values()),
        "unknown",
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for field in ["base", "dest", "binary"]:
        p.add_argument(field, type=Path)
    p.add_argument("group", choices=list(SIZES))
    p.add_argument("--audit", action="store_true")
    p.add_argument("--same-actors", action="store_true")
    p.add_argument("--limit", type=int, default=600)
    p.add_argument("--workers", type=int, default=2)
    main(p.parse_args())
