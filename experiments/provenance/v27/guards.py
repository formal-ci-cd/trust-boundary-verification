"""Check the actual read guard before attributing a changed flag to provenance."""

import argparse
import re
from pathlib import Path

from intervene import (
    check,
    execute,
    full,
    identify,
    locate,
    require,
    variables,
    write,
)


def value(expr, env, defs, active=()):
    """Only ground atoms, equality, negation and conjunction. Reject any other syntax."""
    expr = expr.strip()
    if expr.startswith("(") and expr.endswith(")"):
        depth = 0
        for idx, c in enumerate(expr):
            depth += (c == "(") - (c == ")")
            require(depth >= 0, "unbalanced")
            if depth == 0:
                break
        if idx == len(expr) - 1 and depth == 0:
            return value(expr[1:-1], env, defs, active)
    depth = 0
    for i, c in enumerate(expr):
        depth += (c == "(") - (c == ")")
        if not depth and c == "&":
            left = value(expr[:i], env, defs, active)
            right = value(expr[i + 1 :], env, defs, active)
            return left and right
    if expr.startswith("!"):
        return not value(expr[1:], env, defs, active)
    if m := re.fullmatch(r"(actor|pc_j\d+) = (\d+|s\d+)", expr):
        return env[m[1]] == m[2]
    require(re.fullmatch(r"\w+", expr) and expr not in active, "unsupported expression")
    if expr in defs:
        require(expr not in env, "overlap")
        return value(defs[expr], env, defs, (*active, expr))
    atom = expr if expr in ["TRUE", "FALSE"] else env[expr]
    require(atom in ("TRUE", "FALSE"), "not a boolean")
    return atom == "TRUE"


def compare(code, old, new, p):
    name = p["observed"]
    [case] = re.findall(r"(?ms)^  next\(" + name + r"\) := case\n(.*?)^  esac;", code)
    path = p["path"]
    flag = p["shared"]
    match = re.fullmatch(
        r"    \((shell_expr_\d+) & "
        + path
        + " & "
        + flag
        + r"\) : TRUE;\n    TRUE : "
        + name
        + r";\n",
        case,
    )
    require(match, "different update")
    definitions = re.findall(r"(?m)^  (shell_expr_\d+) := (.*?);$", code)
    defs = dict(definitions)
    require(len(defs) == len(definitions), "repeated definition")
    for seq, before in [(old, True), (new, False)]:
        (tag, n, state), (op, m, inputs), (after, k, result) = seq[-3:]
        require(
            (tag, op, after) == ("state", "input", "state")
            and n + 1 == m == k == p["depth"] + 1,
            "final step",
        )
        require(state.keys().isdisjoint(inputs), "state and input overlap")
        env = state | inputs
        require(
            state[name] == "FALSE"
            and value(match[1], env, defs)
            and value(path, env, defs),
            "read missing",
        )
        require(
            value(flag, env, defs) == before == value(name, result, defs),
            "origin mismatch",
        )
    return {
        "read_guard_before": True,
        "read_guard_after": True,
        "shared_before": True,
        "shared_after": False,
    }


def test():
    env = {"actor": "2", "pc_j1": "s1", "ok": "TRUE", "cancel": "FALSE"}
    require(
        value("((actor = 2 & pc_j1 = s1) & test)", env, {"test": "(!(cancel) & ok)"}),
        "positive",
    )
    require(not value("((actor = 2 & pc_j1 = s1) & !ok)", env, {}), "negative")
    for expr in ["ok | cancel", "(ok", "ok = FALSE", "FALSE & bad", "test", "ok &"]:
        try:
            value(expr, env, {"test": "test"})
        except (KeyError, ValueError):
            continue
        raise ValueError("unsafe acceptance")


def main(a):
    test()
    rows = {}
    for flow in ["all", "per-output"]:
        for group in ["direct", "replace"] if a.synthetic else ["large"]:
            root = a.out / group / flow if a.synthetic else None
            opt = argparse.Namespace(
                out=a.out, flow=flow, dest=root if a.synthetic else a.dest, audit=True
            )
            src, old, p = (
                identify(root / "model", root / "first", flow)
                if a.synthetic
                else locate(opt)
            )
            execute(opt, (src, old, p))
            dest = opt.dest / flow
            code = (src / "model.smv").read_text()
            frames = check.parse(
                (dest / "result.log").read_text(errors="replace"), p["depth"], False
            )
            new = list(full(frames, variables(code), p["depth"]))
            row = compare(code, old, new, p)
            # A lost provenance flag with a missing file cannot count as our contrast.
            new[-3][2][p["path"]] = "FALSE"
            try:
                compare(code, old, new, p)
            except ValueError as err:
                require(str(err) == "read missing", "negative control")
            else:
                raise ValueError("unreadable file accepted")
            rows[group + "/" + flow] = row
    write(a.report, rows)
    print("guard pairs", len(rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for arg in ("out", "dest", "report"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--synthetic", action="store_true")
    main(parser.parse_args())
