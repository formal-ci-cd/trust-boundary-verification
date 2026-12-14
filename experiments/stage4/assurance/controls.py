"""Synthetic before/after checks. No workflow, action or user command is executed."""
from itertools import product
from pathlib import Path
import hashlib
import json
import sys

# Public repository. Booleans are, in order, actions-read, contents-write, issues-write, actions-write.
POLICY = {
    "contents: write": (False,True,False,False),
    "contents: write, actions: read": (True,True,False,False),
    "actions: read, issues: write": (True,False,True,False),
    "actions: read": (True,False,False,False),
    "actions: write": (True,False,False,True),
    "id-token: write, actions: read": (True,False,False,False),
}


def grid():
    return product(("review-fork","review-local","pr"),("live","no-file","no-upload"),
                   POLICY,(False,True),(False,True),("root","isolated"),("keep","replace","remove","opaque"))


def expected(case):
    event,producer,policy,grant,additional,layout,operation=case
    read,contents,issues,actions=POLICY[policy]
    transfer=producer=="live" and (read or grant)
    untrusted=transfer and event!="review-local"
    privileged=untrusted and "write" in policy
    row=dict(transfer=transfer,untrusted_transfer=untrusted,privileged_untrusted_download=privileged)
    for role in ("data","module"):
        member=role=="data" or (event=="review-fork" and additional)
        original=member and layout=="root" and (role=="data" or operation in ("keep","opaque"))
        candidate=untrusted and (original or operation=="opaque")
        row.update({role:candidate,role+"_privileged":candidate and privileged,
                    role+"_direct":privileged and original,
                    role+"_contents":candidate and contents,role+"_issues":candidate and issues,
                    role+"_actions":candidate and actions})
    return row


def inputs(case):
    event,producer,policy,grant,additional,layout,operation=case
    pr=event=="pr"
    gen=f"""name: Source
on: {'pull_request' if pr else 'pull_request_review'}
permissions: read-all
jobs:
  a:
    runs-on: ubuntu-latest
    steps:
      - if: {str(producer!='no-file').lower()}
        run: echo sample > report.txt
      - if: {str(producer!='no-upload').lower()}
        uses: actions/upload-artifact@v4
        with: {{name: record, path: report.txt}}
"""
    middle={"keep":"echo ready","replace":"echo replaced > utility.js",
            "remove":"rm -f utility.js","opaque":"python transform.py"}[operation]
    post=f"""on:
  workflow_run:
    workflows: [Source]
    types: [completed]
permissions: write-all
jobs:
  b:
    runs-on: ubuntu-latest
    permissions: {{{policy}}}
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: record
          run-id: ${{{{ github.event.workflow_run.id }}}}
          github-token: ${{{{ github.token }}}}
          path: {'.' if layout=='root' else 'out'}
      - run: {middle}
      - uses: actions/github-script@v9
        with:
          script: |
            const fs = require('fs');
            const tool = require('./utility.js');
            const summary = fs.readFileSync('report.txt', 'utf8');
"""
    assumptions=[]
    if grant:
        assumptions.append(dict(kind="upstream_read",job=1,step=0,name="record"))
    if additional:
        assumptions.append(dict(kind="fork_member",job=0,step=1,name="record",relative="utility.js"))
    scenarios=dict(operation_outcome=True,repository_visibility="public",repository_default_write=False,
                   trace_artifact_origins=True,trace_write_scopes=["contents","issues","actions"],
                   artifact_assumptions=assumptions,
                   runs=[dict(run="run0",event="pull_request" if pr else "pull_request_review",
                              fork=event=="review-fork",activity="opened" if pr else "submitted"),
                         dict(run="run1",workflow_present=True)])
    return {"first.yml":gen,"second.yml":post,"scenario.json":json.dumps(scenarios,sort_keys=True)}


def plan():
    return [dict(index=i,case=case,expected=expected(case),
                 inputs={name:hashlib.sha256(data.encode()).hexdigest() for name,data in inputs(case).items()})
            for i,case in enumerate(grid())]


if __name__=="__main__":
    with Path(sys.argv[1]).open("x") as f:
        json.dump(plan(),f,ensure_ascii=False,sort_keys=True)
