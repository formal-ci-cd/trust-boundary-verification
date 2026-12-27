"""Recover only missing, commit-pinned reusable YAML from the development set."""

import hashlib
import re
import sys
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

from measure541 import check, load_units, pairs, save

MISSING = re.compile(
    r"エラー: \./(\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml): No such file or directory"
)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def url(row, name):
    check(
        re.fullmatch(r"[a-z0-9_.-]+/[a-z0-9_.-]+", row["project"])
        and not set(row["project"].split("/")) & {".", ".."},
        "repo",
    )
    check(
        re.fullmatch("[0-9a-f]{40}", row["revision"])
        and re.fullmatch(r"\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml", name),
        "path",
    )
    return (
        f"https://raw.githubusercontent.com/{row['project']}/{row['revision']}/{name}"
    )


def fetch(address):
    opener = urllib.request.build_opener(NoRedirect)
    with opener.open(address, timeout=20) as r:
        check(r.geturl() == address and r.status == 200, "unexpected response")
        raw = r.read(4 * 1024**2 + 1)
    check(
        0 < len(raw) <= 4 * 1024**2 and b"workflow_call" in raw and b"jobs:" in raw,
        "workflow",
    )
    raw.decode("utf-8")
    return raw


def run(w, old, out, prior=None, trial=None):
    out.mkdir(mode=0o700)
    index = {}
    if prior is not None:
        index = pairs.read(prior / "index.json")
        for files in index.values():
            for h in files.values():
                check(
                    re.fullmatch(r"[0-9a-f]{64}", h) and pairs.sha(prior / h) == h,
                    "prior",
                )
                if not (out / h).exists():
                    (out / h).write_bytes((prior / h).read_bytes())
    statuses = Counter()
    for i, row in enumerate(load_units(w)[:100]):
        arm = old / "structure1" / f"{i:03d}-coedit"
        if prior is not None:
            arm = trial / f"{i:03d}"
        log = (arm / "compile.log").read_text(errors="replace")
        match = MISSING.search(log)
        if not match:
            continue
        name = match[1]
        check(
            name not in row["support"]
            and all(
                pairs.sha(arm / Path(n).name) == h for n, h in row["support"].items()
            ),
            "baseline",
        )
        check(name not in index.get(str(i), {}), "duplicate")
        if prior is not None:
            check(
                str(i) in index
                and all(
                    pairs.sha(arm / Path(n).name) == h for n, h in index[str(i)].items()
                ),
                "previous round",
            )
        try:
            raw = fetch(url(row, name))
        except urllib.error.HTTPError as e:
            statuses[str(e.code)] += 1
            continue
        except urllib.error.URLError:
            statuses["network"] += 1
            continue
        h = hashlib.sha256(raw).hexdigest()
        if not (out / h).exists():
            (out / h).write_bytes(raw)
        check(pairs.sha(out / h) == h, "support hash")
        index.setdefault(str(i), {})[name] = h
        statuses["recovered"] += 1
    check(prior is not None or sum(statuses.values()) == 5, "missing count")
    save(out / "index.json", index)
    save(out / "counts.json", dict(statuses))
    print(statuses)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
