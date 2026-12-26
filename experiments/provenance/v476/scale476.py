"""Extend the inert v408 write-side fixtures. Registration uses no compiler or solver."""

import json
import sys
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / n) for n in ("v408", "v457")]
from primary408 import files, frozen
from design457 import encode, inspect, need, predict, sha
from check457 import hand

SIZES = (56, 64, 72)
GROUPS = ("pilot", "rest")
TIMEOUT = 43200


def sample(n, topology, kind):
    y = files(n, topology == "chain", kind)
    cfg = json.loads(y["settings.json"])
    del cfg["denied_artifact_route"], cfg["classify_completions"]
    cfg["trace_pr_placement"] = "boundary"
    y["settings.json"] = frozen(cfg)
    return y


def selected():
    for n in SIZES:
        for topology in ("chain", "wide"):
            group = "pilot" if n == 56 and topology == "chain" else "rest"
            for kind in ("K", "R"):
                k = f"{n}-{topology}-{kind}-write"
                yield k, group, sample(n, topology, kind), {
                    "no_pr_object_restored": True, "no_pr_artifact_boundary": True}


def registration():
    return {k: [group, {n: sha(v) for n, v in y.items()}, want] for k, group, y, want in selected()}


def forecast():
    return {k: predict(k.split("-")[2], "write")[0] for k, *_ in selected()}


def initial_snapshot():
    return {k: predict(k.split("-")[2], "write")[1] for k, *_ in selected()}


def pc_lower_bound(n, topology):
    need(n in SIZES and topology in ("wide", "chain"), "out of series")
    reports = n - 1
    return 10 * (4 ** reports if topology == "wide" else 1 + 3 * reports)


def verify():
    old_raw = (D.parent / "v408/expected.json").read_bytes()
    need(sha(old_raw) == "efe0b0c964aec24e15facdadd14ce3c7d2449baf7b8611a4a9fa938011eed956", "v408")
    old = json.loads(old_raw)
    anchors = {}
    for topology in ("chain", "wide"):
        for kind in ("K", "R"):
            for n in (10, 48):
                k = f"{n}-{topology}-{kind}-write"
                anchor = sample(n, topology, kind)
                need(inspect(k, anchor) == (kind, "write"), k)
                need({f: sha(b) for f, b in anchor.items()} == old[k][1], k)
            anchors[topology, kind] = anchor
    exact, initial, reg = forecast(), initial_snapshot(), registration()
    need(len(reg) == 12 and sum(g == "pilot" for g, _, _ in reg.values()) == 2, "groups")
    for k, group, y, want in selected():
        count, topology, kind, perm = k.split("-")
        n = int(count)
        previous = anchors[topology, kind]
        expected = previous["source.yml"]
        for i in range(48, n):
            line = f"    needs: report{i - 1}\n" if topology == "chain" else ""
            expected += (f"  report{i}:\n{line}    runs-on: ubuntu-latest\n    steps:\n"
                         "      - run: echo note > report.txt\n"
                         "      - uses: actions/upload-artifact@v4\n"
                         f"        with:\n          name: report-{i}\n          path: report.txt\n").encode()
        need(y == {**previous, "source.yml": expected}, (k, "changed input"))
        need(want == old[f"48-{topology}-{kind}-write"][2] and perm == "write", k)
        need(exact[k] == hand(kind, perm) and initial[k] == [{"saved": False, "sent": False}] * 4, k)
        need(group == ("pilot" if n == 56 and topology == "chain" else "rest"), k)
        if kind == "K":
            after = expected.replace(b"continue-on-error: true", b"continue-on-error: false")
            need(after != expected and after == sample(n, topology, "R")["source.yml"], k)
    return {"registration": reg, "exact": exact, "initial": initial}


if __name__ == "__main__":
    sys.stdout.buffer.write(encode(verify()))
