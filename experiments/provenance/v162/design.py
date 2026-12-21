"""Synthetic one-file state graph, independent of the compiler, not of the authors."""

import itertools
import sys
from collections import deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v156"))
from fixtures156 import digest, dump, inputs, need


def bfs(modes, fixed=False):
    initial = ("abc", "", False)
    seen = {initial}
    q = deque([initial])
    end = set()
    while q:
        pending, owner, failed = q.popleft()
        if not pending and owner:
            end.add(("review" if failed else "report") + "_" + owner)
        for job in pending[:1] if fixed else pending:
            m = modes[ord(job) - 97]
            remaining = pending.replace(job, "")
            outcomes = []
            if m == 0:
                outcomes.append((owner, failed))
            else:
                if not owner or m >= 3:
                    outcomes.append((job, failed))
                if owner:
                    outcomes.append((owner, failed or m in [1, 3]))
            for name, bad in outcomes:
                state = (remaining, name, bad)
                if state not in seen:
                    seen.add(state)
                    q.append(state)
    return sorted(end), len(seen)


def direct(modes):
    # The first active job always saves. Later ones choose keep or replace.
    out = set()
    active = [j for j in range(3) if modes[j]]
    if not active:
        return []
    for order in itertools.permutations(active):
        options = [(False, True) if modes[j] in (3, 4) else (False,) for j in order[1:]]
        for success in itertools.product(*options):
            kept = [order[0]] + [
                j for ok, j in zip(success, order[1:], strict=True) if ok
            ]
            ok = all(
                done or modes[j] in (2, 4)
                for done, j in zip(success, order[1:], strict=True)
            )
            out.add(("report" if ok else "review") + "_" + "abc"[kept[-1]])
    return sorted(out)


def material(modes):
    files = inputs("pull_request", True, "", "")
    src = files["source.yml"].split(b"  send:")[0].decode()
    dst = files["reader.yml"].split(b"  receive:")[0].decode()
    for j, x in zip("abc", modes, strict=True):
        src += f"""  {j}:
    runs-on: ubuntu-latest
    steps:
      - run: echo {j} > card.txt
      - uses: actions/upload-artifact@v4
        if: {str(bool(x)).lower()}
        continue-on-error: {str(x in (2, 4)).lower()}
        with:
          name: card
          path: card.txt
          overwrite: {str(x in (3, 4)).lower()}
"""
    for j, gate, access in [
        ("report", "success", "read"),
        ("review", "failure", "write"),
    ]:
        dst += f"""  {j}:
    runs-on: ubuntu-latest
    if: github.event.workflow_run.conclusion == '{gate}'
    permissions: {{actions: read, contents: {access}}}
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: card
          path: inbox
          github-token: ${{{{ github.token }}}}
          run-id: ${{{{ github.event.workflow_run.id }}}}
"""
    files["source.yml"] = src.encode()
    files["reader.yml"] = dst.encode()
    return files


def plan():
    data = {}
    for v in itertools.product(range(5), repeat=3):
        allpaths, n = bfs(v)
        need(direct(v) == allpaths, v)
        single, _ = bfs(v, True)
        data["".join(map(str, v))] = {
            "expected": allpaths,
            "fixed": single,
            "states": n,
            "files": {k: digest(body) for k, body in material(v).items()},
        }
    return data


if __name__ == "__main__":
    p = Path(sys.argv[1]) / "labels.json"
    dump(p, plan())
    print(digest(p.read_bytes()))
