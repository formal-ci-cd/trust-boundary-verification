"""Fresh, offline controls for a dedicated save vs a post-job save."""
import hashlib
from itertools import product
import json
from pathlib import Path
import sys

MODES = {"main":"push", "pr":"pull_request", "old":"pull_request_target", "current":"pull_request_target"}


def predictions(case):
    source, when, finish, key, layout = case
    enabled = source!="current"
    immediate = when=="immediate"
    writes = enabled and (immediate or finish=="ok")
    chosen = writes and source!="pr" and key in ("exact","prefix")
    return dict(q_active=True, q_saved=writes, q_early=enabled and immediate,
                q_failed=writes and finish=="failure", q_selected=chosen, q_landed=chosen, q_consumed=chosen)


def fixture(case):
    source, when, finish, key, layout = case
    event = MODES[source]
    immediate = when=="immediate"
    publish = f"""name: Write
on: {event}
permissions: read-all
jobs:
  maker:
    runs-on: ubuntu-latest
    steps:
      - run: echo sample > record.txt
      - uses: actions/cache{'/save' if immediate else ''}@v4
        with:
          key: study-a
          path: record.txt
      - run: exit {1 if finish=='failure' else 0}
"""
    extra = """      - run: echo notes > notes.txt
      - uses: actions/upload-artifact@v4
        with:
          name: unrelated
          path: notes.txt
""" if layout=="reverse" else ""
    lookup = "study-a" if key in ("exact","version") else "other"
    prefix = "          restore-keys: study-\n" if key=="prefix" else ""
    consume = f"""name: Read
on: push
permissions: read-all
jobs:
  reader:
    runs-on: ubuntu-latest
    steps:
{extra}      - uses: actions/cache/restore@v4
        with:
          key: {lookup}
          path: record.txt
{prefix}      - run: cat record.txt
"""
    first, second = ((publish,consume) if layout=="normal" else (consume,publish))
    events = [event,"push"] if layout=="normal" else ["push",event]
    runs = []
    for i, e in enumerate(events):
        r = dict(run="run"+str(i),event=e,runner_os="Linux",default_branch="main",workflow_present=True,
                 base_branch="main",head_branch="main" if e=="push" else "topic",fork=e!="push")
        if e!="push":
            r["activity"]="opened"
        runs.append(r)
    scenario = dict(repository_visibility="public",repository_default_write=False,
                    operation_outcome=True,cache_inventory_complete=True,trace_cache_sources=True,
                    share_cache_guards=True,send_write_tokens=False,runs=runs,
                    cache_policy="github-historical-2025" if source=="old" else "github-current-2026-11-14")
    return {"first.yml":first,"second.yml":second,"scenario.json":json.dumps(scenario,sort_keys=True)}


def plan():
    cases = product(MODES,("immediate","post"),("ok","failure"),("exact","prefix","miss","version"),("normal","reverse"))
    return {f"x{i:03}":dict(case=list(case),expected=predictions(case),
              inputs={n:hashlib.sha256(s.encode()).hexdigest() for n,s in fixture(case).items()})
            for i,case in enumerate(cases)}


if __name__=="__main__":
    with Path(sys.argv[1]).open("x") as f:
        json.dump(plan(), f, indent=2)
        f.write("\n")
