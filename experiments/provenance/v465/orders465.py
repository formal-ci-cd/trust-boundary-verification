"""Enumerate complete operation shuffles, then group by observed prefixes. No state graph."""

import json
import re
import sys
from collections import defaultdict
from itertools import combinations, product
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v464"))
from inputs464 import PILOT, encode, inputs, key, settings

G, P, M = 1, 2, 4
GUARDS = {"always()": "A", "github.event.workflow_run.conclusion == 'success'": "S",
          "github.event.workflow_run.conclusion == 'failure'": "F"}


def selected():
    for spec in settings():
        if key(*spec) in PILOT or spec[1:] == ("RRR", "1", "0", "0", "SFrw", "u"):
            yield spec


def parse(files):
    cfg = json.loads(files["settings.json"])
    assert cfg["runs"][0]["fork"] and cfg["require_artifact_selection"] and cfg["disable_cancel_input"]
    assert cfg.get("operation_outcome") in (None, True) and cfg["repository_visibility"] == "private"
    source = files["source.yml"].decode()
    jobs = re.split(r"(?m)^  [abc]:\n", source)[1:]
    assert re.findall(r"(?m)^  ([abc]):$", source) == list("abc")
    needs = []
    for job in jobs:
        matched = re.search(r"needs: \[([abc, ]+)\]", job)
        needs.append(set("abc".index(n) for n in matched[1].split(", ")) if matched else set())
        assert "name: report" in job and job.count("uses: actions/upload-artifact@v4") == 1
    # For three acyclic jobs, a transitive dependency can only be two edges away.
    success = [ns | {p for q in ns for p in needs[q]} if cfg["require_successful_ancestors"] else ns
               for ns in needs]
    required = [set() if "if: always()" in job else success[i] for i, job in enumerate(jobs)]
    modes = ["overwrite: true" in job for job in jobs]
    writers = ["contents: write" in job for job in jobs]
    reader = files["reader.yml"].decode()
    guards = [GUARDS[x] for x in re.findall(r"(?m)^    if: (.+)$", reader)]
    rights = re.findall(r"actions: read, contents: (read|write)", reader)
    assert len(guards) == len(rights) == reader.count("name: report") == 2
    return cfg, needs, required, modes, writers, list(zip(guards, rights, strict=True))


def orders(needs, separated):
    # Place the slots of a, then b. The remaining positions belong to c.
    sizes = [2 + s for s in separated]
    positions = tuple(range(sum(sizes)))
    for a in combinations(positions, sizes[0]):
        remaining = [p for p in positions if p not in a]
        for b in combinations(remaining, sizes[1]):
            slots = [a, b, tuple(p for p in remaining if p not in b)]
            if any(slots[k][-1] >= slots[j][0] for j, deps in enumerate(needs) for k in deps):
                continue
            order = [None] * len(positions)
            for j, row in enumerate(slots):
                for p, action in zip(row, "EDC" if separated[j] else "EC", strict=True):
                    order[p] = (j, action)
            yield order


def choices(replace, fixed, deletion):
    # A failed echo prevents the remaining operations of this job.
    if not fixed:
        yield False, False, False
    for erase in ([True] if deletion or not replace else [False, True]):
        for create in ([True] if fixed else [False, True]):
            yield True, erase, create


def histories(cfg, needs, required, replace):
    separated = [r and cfg["split_artifact_overwrite"] for r in replace]
    options = [list(choices(r, cfg.get("operation_outcome", False), cfg["assume_overwrite_delete"]))
               for r in replace]
    prefixes = [defaultdict(set) for _ in range(3)]
    sent = [set() for _ in range(3)]
    count = 0
    for order in orders(needs, separated):
        for local in product(*options):
            count += 1
            status = [None] * 3
            live = None
            log, saves = [], []
            for j, action in order:
                if status[j] is not None:
                    continue
                echo, delete, create = local[j]
                if action == "E":
                    if not all(status[p] == "S" for p in required[j]):
                        status[j] = "skip"
                    elif not echo:
                        status[j] = "F"
                    log.append((j, action, status[j]))
                    continue
                if action == "D":
                    if delete:
                        live = None
                    log.append((j, action, delete))
                    continue
                if replace[j] and not separated[j] and delete:
                    live = None
                ok = live is None and create
                status[j] = "S" if ok else "F"
                if ok:
                    live = j
                log.append((j, action, live, ok))
                if ok:
                    saves.append((j, tuple(log)))
            assert None not in status
            end = (live, "F" if "F" in status else "S")
            for j, prefix in saves:
                prefixes[j][prefix].add(end)
            if live is not None:
                sent[live].add(frozenset([end]))
    assert count
    return [({frozenset(group) for group in prefixes[j].values()}, sent[j]) for j in range(3)]


def forecast(files):
    cfg, needs, required, replace, writers, readers = parse(files)
    checkpoints = histories(cfg, needs, required, replace)
    aggregate = [False, False, False]
    tokens = [cfg["send_write_tokens"]] if "send_write_tokens" in cfg else [False, True]
    output = []
    for j, phases in enumerate(checkpoints):
        shared = []
        for groups in phases:
            exact = [False] * 8
            common = False
            for token in tokens:
                initial = 0
                for ends in groups:
                    mask = 0
                    for live, result in ends:
                        if live != j:
                            mask |= M
                            continue
                        options = []
                        for guard, right in readers:
                            if guard not in ("A", result):
                                options.append([None])
                            else:
                                options.append([right] if cfg.get("operation_outcome") else [right, None])
                        for receipt in product(*options):
                            got = any(receipt)
                            write = "write" in receipt
                            gain = write and not (writers[j] and token)
                            aggregate[0] |= got
                            aggregate[1] |= write
                            aggregate[2] |= gain
                            mask |= G if gain else P if got else M
                    assert mask != 0
                    exact[mask] = True
                    initial |= mask
                common |= bool(initial & G and initial & P)
            output.extend(exact)
            shared.append(common)
        output.extend(shared)
    bits = "".join("1" if x else "0" for x in aggregate + output)
    assert len(bits) == 57
    return bits


def snapshot():
    rows = {key(*spec): forecast(inputs(*spec)) for spec in selected()}
    assert len(rows) == 129 and PILOT <= rows.keys()
    return rows


def check():
    absent = "0" * 18
    # The first save wins, the second collides, and the third is skipped.
    assert forecast(inputs("chainabc", "NNN", "0", "0", "1", "AAwr", "0")) == (
        "111" + "01000000" * 2 + "00" + absent * 2)
    # Two generations are overwritten, only the third survives to the read-only receiver.
    assert forecast(inputs("chainabc", "RRR", "1", "1", "1", "SFrw", "0")) == (
        "100" + ("00001000" + "0" * 10) * 2 + "00100000" * 2 + "00")
    def chain(shape):
        return forecast(inputs(shape + "abc", "NRR", "1", "1", "0", "SFrw", "u"))
    direct, strict, wired = (chain(s) for s in ("middle", "ancestor", "wired"))
    assert strict == wired and direct[-2:] == "11" and strict[-2:] == "00"
    print("5 small chain controls passed")


if __name__ == "__main__":
    if not __debug__:
        raise ValueError("Run without -O")
    if sys.argv[1:] == ["--check"]:
        check()
    elif len(sys.argv) == 1:
        sys.stdout.buffer.write(encode(snapshot()))
    else:
        raise SystemExit("usage: orders465.py [--check]")
