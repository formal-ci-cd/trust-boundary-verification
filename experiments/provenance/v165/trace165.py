"""Match each selected restoration to its own producing and receiving steps."""

import re

from panel import need

HEADER = re.compile(r"^\s*-> (State|Input): (\d+)\.(\d+) <-\s*$")
VALUE = re.compile(r"^\s+([a-zA-Z0-9_]+) = (\S+)\s*$")


def decode(block):
    # NuSMV omits unchanged state and input variables. Carry them separately.
    states = []
    actions = []
    tid = None
    current = None
    for line in block.splitlines():
        h = HEADER.fullmatch(line)
        if h:
            mode, trace, num = h.groups()
            if tid is None:
                tid = trace
            need(tid == trace and int(num) == len(states) + 1, "trace continuity")
            if mode == "Input":
                need(len(actions) + 1 == len(states), "action sequence")
                current = actions
            else:
                need(len(actions) == len(states), "state sequence")
                current = states
            current.append(current[-1].copy() if current else {})
            seen = set()
        elif (v := VALUE.fullmatch(line)) and current is not None:
            name, value = v.groups()
            need(name not in seen, "double assignment")
            current[-1][name] = value
            seen.add(name)
    need(len(states) > 1 and len(states) == len(actions) + 1, "trace length")
    return states, actions


def step(states, actions, index, j, s):
    need(
        index > 0
        and states[index - 1][f"pc_j{j}"] == f"s{s}"
        and actions[index - 1]["actor"] == str(j + 1),
        "step actor",
    )
    need(
        states[index][f"outcome_j{j}_s{s}"] == "v73756363657373", "step not successful"
    )


def witness(block, m, name):
    states, actions = decode(block)
    jobs = m["ir"]["jobs"]
    objects = {o["id"]: o for o in m["objects"]}
    for state in states:
        need(
            state["fork_r0"] == "TRUE"
            and state["event_r0"] == "v70756c6c5f72657175657374"
            and state["event_r1"] == "v776f726b666c6f775f72756e",
            "origin",
        )
    hits = []
    for r in m["object_receipts"]:
        received = r["received"]
        flag = m["run_pair"]["object_restorations"][received]
        seq = [s[flag] for s in states]
        need(
            seq[0] == "FALSE" and all(x in ("TRUE", "FALSE") for x in seq),
            "initial history",
        )
        if "TRUE" not in seq:
            continue
        end = seq.index("TRUE")
        need(set(seq[end:]) == {"TRUE"}, "lost history")
        oid = r["object"]
        obj = objects[oid]
        src = jobs[obj["job"]]
        dst = jobs[r["job"]]
        need(src["run"] == 0 and dst["run"] == 1, "wrong run")
        label = "path_" + dst["id"] + "_" + src["id"]
        if name.startswith("path_") and label != name:
            continue
        if name == "write" and dst["permissions"]["contents"] != "write":
            continue
        # Each fixture has a single write to this object id; choose its latest live interval.
        need(states[0][oid] == "FALSE" and states[end - 1][oid] == "TRUE", "absent")
        start = 1 + max(i for i in range(end) if states[i][oid] == "FALSE")
        need(
            0 < start < end
            and all(s[oid + "_untrusted"] == "TRUE" for s in states[start:end]),
            "lineage",
        )
        need(
            states[end - 1][received] == "FALSE"
            and states[end][received] == "TRUE"
            and states[end][r["untrusted"]] == "TRUE",
            "receipt",
        )
        step(states, actions, start, obj["job"], obj["step"])
        step(states, actions, end, r["job"], r["step"])
        hits.append([label, oid, start + 1, end + 1])
    need(bool(hits), "no matching restoration")
    return hits
