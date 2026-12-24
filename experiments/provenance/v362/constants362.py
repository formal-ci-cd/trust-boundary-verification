"""Restricted helper elimination for the generated, single-module synthetic controls."""

import re


def need(condition, message):
    if not condition:
        raise ValueError(message)


def atom(value):
    return "v" + value.encode().hex()


HELPERS = {
    "event_literals": tuple(
        map(
            atom,
            (
                "push",
                "pull_request",
                "pull_request_target",
                "workflow_run",
                "workflow_dispatch",
            ),
        )
    ),
    "conclusion_literals": (atom("success"), atom("failure")),
}
BANNER = "-- Rust YAML-to-SMV: finite official shared-state model"
TOKENS = {v for tokens in HELPERS.values() for v in tokens}
SPEC = re.compile(r"CTLSPEC NAME (\w+) := (.+);")


def queries(text):
    pairs = [
        SPEC.fullmatch(s).groups()
        for s in text.splitlines()
        if s.startswith("CTLSPEC ")
    ]
    need(pairs and len(dict(pairs)) == len(pairs), "missing or duplicate specification")
    return dict(pairs)


def transform(text):
    """Fail closed outside the emitted layout. Source typechecking is still required."""
    lines = text.splitlines()
    need(lines and text == "\n".join(lines) + "\n", "line format")
    start = int(lines[0] == BANNER)
    need(lines[start] == "MODULE main", "main")
    prefix = lines[: start + 1]
    tail = lines[start + 1 :]
    old = []
    if tail and tail[0].startswith("CONSTANTS "):
        constants = re.fullmatch(r"CONSTANTS (\w+(?:, \w+)*);", tail.pop(0))
        need(constants, "constant syntax")
        old = constants[1].split(", ")
    need(tail and tail[0] == "FROZENVAR", "fixed declarations")
    found = set()
    kept = []
    body = []
    section = "FROZENVAR"
    for line in tail[1:]:
        if line in ("IVAR", "VAR", "DEFINE", "ASSIGN"):
            section = line
        elif line.startswith(("INIT ", "TRANS ")):
            section = "relations"
        elif line.startswith("CTLSPEC "):
            m = SPEC.fullmatch(line)
            need(m and m[1] not in TOKENS, "property name")
            section = "properties"
        elif section in ("FROZENVAR", "IVAR", "VAR", "DEFINE"):
            match = re.fullmatch(r"  (\w+) :(?P<is_def>=?) (.+);", line)
            need(
                match and bool(match["is_def"]) == (section == "DEFINE"), "declaration"
            )
            name, _, domain = match.groups()
            need(name not in TOKENS, "constant capture")
            if name in HELPERS:
                need(
                    section == "FROZENVAR" and name not in found,
                    "wrong kind or duplicate",
                )
                need(
                    domain == "{" + ", ".join(HELPERS[name]) + "}", "unexpected domain"
                )
                found.add(name)
                continue
            if section == "FROZENVAR":
                kept.append(line)
                continue
        else:
            need(section == "ASSIGN" and line.startswith("  "), "unexpected syntax")
        body.append(line)
    need(
        found == HELPERS.keys() and "VAR" in body and "ASSIGN" in body,
        "missing declarations",
    )
    retained = prefix + (["FROZENVAR", *kept] if kept else []) + body
    need(
        not any(name in "\n".join([*old, *retained]) for name in HELPERS), "helper use"
    )
    constants = "CONSTANTS " + ", ".join(sorted(set(old) | TOKENS)) + ";"
    retained.insert(len(prefix), constants)
    result = "\n".join(retained) + "\n"
    need(queries(result) == queries(text), "changed specifications")
    return result


def switch(negative=False, projected=False):
    """The unsafe projection is hand-written. It must never pass through transform."""
    fixed = (
        []
        if projected
        else [
            "FROZENVAR",
            *(f"  {k} : {{{', '.join(values)}}};" for k, values in HELPERS.items()),
        ]
    )
    if negative:
        initial = "{FALSE, TRUE}"
        update = (
            "{FALSE, TRUE}"
            if projected
            else f"case event_literals = {atom('push')} : !x; TRUE : x; esac"
        )
    else:
        need(not projected, "derive positive with transform")
        initial, update = "FALSE", "!x"
    lines = [
        "MODULE main",
        *fixed,
        "VAR",
        "  x : boolean;",
        "ASSIGN",
        f"  init(x) := {initial};",
        f"  next(x) := {update};",
        "CTLSPEC NAME unchanging := AG !x;",
        "CTLSPEC NAME both_later := AG ((EF x) & (EF !x));",
        "CTLSPEC NAME both_next := AG ((EX x) & (EX !x));",
    ]
    return "\n".join(lines) + "\n"


def controls():
    good = switch()
    changed = transform(good)
    need("FROZENVAR" not in changed and len(TOKENS) == 7, "empty section")
    blocked = {
        "guard": switch(True),
        "init": good.replace("ASSIGN", f"INIT event_literals = {atom('push')}\nASSIGN"),
        "constraint": good.replace(
            "ASSIGN", f"TRANS conclusion_literals = {atom('success')}\nASSIGN"
        ),
        "definition": good.replace(
            "ASSIGN", "DEFINE\n  observed := event_literals;\nASSIGN"
        ),
        "property": good.replace(
            "AG !x", f"AG (conclusion_literals = {atom('failure')})"
        ),
        "collision": good.replace("  x : boolean;", f"  {atom('push')} : boolean;"),
        "wrong_kind": good.replace("FROZENVAR", "VAR"),
        "changed_domain": good.replace(atom("push"), "other"),
        "duplicate": good.replace(
            "FROZENVAR\n", "FROZENVAR\n" + good.splitlines()[2] + "\n"
        ),
        "second_module": good + "MODULE aux\n",
    }
    for name, bad in blocked.items():
        try:
            transform(bad)
        except ValueError:
            continue
        raise ValueError(name)
    return list(blocked)


if __name__ == "__main__":
    print(controls())
